import concurrent.futures
import io
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

# Isolate database cleanly before importing db / main
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["KALIKADEVI_DB_PATH"] = str(Path(_TMP_DIR.name) / "ci_test.db")
os.environ.setdefault("KALIKADEVI_ADMIN_PIN", "9980")

import db  # noqa: E402
import infra  # noqa: E402
import main  # noqa: E402
import mailer  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="module")
def client():
    db.init_db()
    db.invalidate_cache()
    with TestClient(main.app) as tc:
        yield tc


def test_health_and_security_headers(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert "db_ms" in data

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert r_home.headers.get("x-frame-options") == "DENY"
    assert r_home.headers.get("x-content-type-options") == "nosniff"
    assert "frame-ancestors 'none'" in r_home.headers.get("content-security-policy", "")


def test_branded_404_html_and_api_json(client):
    r_html = client.get("/nonexistent-gold-page")
    assert r_html.status_code == 404
    assert "Page Not Found" in r_html.text

    client.cookies.set("kj_lang", "kn")
    r_kn = client.get("/nonexistent-gold-page")
    client.cookies.clear()
    assert r_kn.status_code == 404
    assert "ಪುಟ ಕಂಡುಬಂದಿಲ್ಲ" in r_kn.text

    r_api = client.get("/api/nonexistent-endpoint")
    assert r_api.status_code == 404
    assert r_api.json()["detail"]


def test_catalog_and_distinct_images(client):
    r = client.get("/api/products")
    assert r.status_code == 200
    products = r.json()["products"]
    assert len(products) == 12
    image_urls = {p["image_url"] for p in products}
    assert len(image_urls) == 12

    by_slug = {p["slug"]: p for p in products}
    assert by_slug["pure-silver-payal-anklets"]["image_url"] == "/static/images/ornament-payal.jpg"
    assert by_slug["silver-pooja-diya-kalash"]["image_url"] == "/static/images/ornament-pooja.jpg"
    assert by_slug["pure-24k-gold-coin-custom"]["image_url"] == "/static/images/ornament-coin.jpg"

    root = Path(__file__).resolve().parents[1]
    for p in products:
        local_img = root / p["image_url"].lstrip("/")
        assert local_img.exists() and local_img.stat().st_size > 10000


def test_pwa_manifest_and_service_worker(client):
    r_en = client.get("/manifest.webmanifest")
    assert r_en.status_code == 200
    assert "application/manifest+json" in r_en.headers.get("content-type", "")
    assert r_en.json()["name"] == "Kalikadevi Gold"

    client.cookies.set("kj_lang", "kn")
    r_kn = client.get("/manifest.webmanifest")
    client.cookies.clear()
    assert r_kn.status_code == 200
    assert r_kn.json()["name"] == "ಕಾಳಿಕಾದೇವಿ ಚಿನ್ನ"

    r_sw = client.get("/sw.js")
    assert r_sw.status_code == 200
    assert r_sw.headers.get("service-worker-allowed") == "/"
    for priv in ("/admin", "/account", "/login", "/signup", "/api/"):
        assert priv in r_sw.text


def test_auth_order_gate_and_tracking(client):
    client.cookies.clear()
    r_unauth = client.post(
        "/api/orders",
        json={
            "customer_name": "Guest",
            "phone": "9876500001",
            "village_address": "Kokatnur",
            "items": [{"product_id": 1, "quantity": 1}],
        },
        headers={"origin": "http://testserver", "host": "testserver"},
    )
    assert r_unauth.status_code == 401

    r_su = client.post(
        "/signup",
        data={
            "full_name": "CI Buyer",
            "phone": "9876543211",
            "email": "cibuyer@example.com",
            "village_address": "Kokatnur",
            "password": "StrongPass99",
            "confirm_password": "StrongPass99",
            "next": "/account",
        },
        headers={"origin": "http://testserver", "host": "testserver"},
        follow_redirects=False,
    )
    assert r_su.status_code == 303
    assert "kj_user" in r_su.cookies

    r_ord = client.post(
        "/api/orders",
        json={
            "customer_name": "CI Buyer",
            "phone": "9876543211",
            "village_address": "Kokatnur",
            "payment_mode": "pay_at_shop",
            "delivery_mode": "shop_pickup",
            "items": [{"product_id": 1, "quantity": 1}],
        },
        headers={"origin": "http://testserver", "host": "testserver"},
    )
    assert r_ord.status_code == 201
    order_code = r_ord.json()["order"]["order_code"]
    assert order_code.startswith("KJ-")

    # Buyer cookie ONLY must still be rejected from /admin/backup.json
    r_buyer_bak = client.post(
        "/admin/backup.json",
        headers={"origin": "http://testserver", "host": "testserver"},
    )
    assert r_buyer_bak.status_code == 401

    # Track requires exact code or full 10-digit phone (no partial wildcard leaks)
    r_short = client.get("/api/track?q=9")
    assert r_short.status_code == 200
    assert r_short.json()["orders"] == []

    r_exact = client.get(f"/api/track?q={order_code}")
    assert r_exact.status_code == 200
    assert len(r_exact.json()["orders"]) == 1
    client.cookies.clear()


def test_admin_backup_auth_csrf_and_restore_roundtrip(client, tmp_path):
    client.cookies.clear()
    # Unauthenticated /admin login form must not reveal default PIN hints
    r_admin_page = client.get("/admin")
    assert r_admin_page.status_code == 200
    assert "Enter Owner PIN / Password" in r_admin_page.text
    assert "default:" not in r_admin_page.text.lower()
    # Unauthenticated rejected
    r_unauth = client.post(
        "/admin/backup.json",
        headers={"origin": "http://testserver", "host": "testserver"},
    )
    assert r_unauth.status_code == 401
    assert "no-store" in r_unauth.headers.get("cache-control", "")

    # Login as admin
    r_login = client.post(
        "/admin/login",
        data={"pin": main.ADMIN_PIN},
        headers={"origin": "http://testserver", "host": "testserver"},
        follow_redirects=False,
    )
    assert r_login.status_code == 303
    assert "kj_admin" in r_login.cookies

    # GET cannot trigger backup export
    r_get = client.get("/admin/backup.json")
    assert r_get.status_code == 405

    # Cross-site CSRF checks must block with 403
    r_bad_origin = client.post(
        "/admin/backup.json",
        headers={"origin": "https://evil.example", "host": "testserver"},
    )
    assert r_bad_origin.status_code == 403

    r_null_origin = client.post(
        "/admin/backup.json",
        headers={"origin": "null", "host": "testserver"},
    )
    assert r_null_origin.status_code == 403

    r_sec_fetch = client.post(
        "/admin/backup.json",
        headers={"sec-fetch-site": "cross-site", "host": "testserver"},
    )
    assert r_sec_fetch.status_code == 403

    # Valid same-origin admin POST exports clean sanitized backup
    r_bak = client.post(
        "/admin/backup.json",
        headers={"origin": "http://testserver", "host": "testserver", "sec-fetch-site": "same-origin"},
    )
    assert r_bak.status_code == 200
    assert "no-store" in r_bak.headers.get("cache-control", "")
    bak = r_bak.json()
    assert len(bak["products"]) == 12
    assert len(bak["orders"]) >= 1
    raw_text = json.dumps(bak)
    assert "password_hash" not in raw_text
    assert "internal_session_secret" not in raw_text
    client.cookies.clear()

    # Roundtrip: restore exported JSON into a brand-new empty SQLite database
    orig_db_path = db.DB_PATH
    orig_db_ready = db._DB_READY
    restored_db_path = tmp_path / "restored_backup.db"
    try:
        db.DB_PATH = restored_db_path
        db._DB_READY = False
        db.invalidate_cache()
        summary = db.restore_backup_data(bak)
        assert summary["products"] == 12
        assert summary["orders"] == len(bak["orders"])
        assert len(db.list_products()) == 12
        first_order_code = bak["orders"][0]["order_code"]
        assert len(db.track_by_query(first_order_code)["orders"]) == 1
        # Restored buyer exists with non-loginable sentinel hash (password was never exported)
        restored_buyer = db.find_user_by_identifier("9876543211")
        assert restored_buyer is not None
        assert db.authenticate_user("9876543211", "StrongPass99") is None
    finally:
        db.DB_PATH = orig_db_path
        db._DB_READY = orig_db_ready
        db.invalidate_cache()


def test_db_indexes_and_failed_transaction_rollback():
    conn = db.get_conn()
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        idx_names = {r[0] for r in rows}
        assert "idx_orders_phone" in idx_names
        assert "idx_orders_created_at" in idx_names
        assert "idx_custom_repairs_phone" in idx_names
        assert "idx_password_resets_user_id" in idx_names
    finally:
        conn.close()

    # Verify failed transaction in restore/write rolls back without partial persistence
    with pytest.raises(ValueError):
        db.restore_backup_data("not-a-dict")

    conn2 = db.get_conn()
    try:
        conn2.execute(
            "INSERT INTO settings (key, value) VALUES ('__tx_rollback_probe', '1')"
        )
        conn2.rollback()
    finally:
        conn2.close()

    assert db.get_setting("__tx_rollback_probe", "") == ""


def test_pg_pool_exhaustion_failed_tx_and_broken_socket():
    class _FakeRawCursor:
        def __init__(self, parent):
            self.parent = parent

        def execute(self, sql, params=()):
            if self.parent.raise_oserror:
                raise OSError("socket reset")
            if self.parent.raise_sql_err:
                raise RuntimeError("constraint failed")
            return None

        def fetchone(self):
            return (1,)

    class _FakeRawConn:
        def __init__(self):
            self.rollbacks = 0
            self.closed = False
            self.raise_oserror = False
            self.raise_sql_err = False

        def cursor(self):
            return _FakeRawCursor(self)

        def rollback(self):
            self.rollbacks += 1

        def close(self):
            self.closed = True

    while not db._PG_POOL.empty():
        db._PG_POOL.get_nowait()

    created: list[_FakeRawConn] = []

    def _make_fake_conn():
        c = _FakeRawConn()
        created.append(c)
        return c

    with patch.object(db, "IS_POSTGRES", True), patch.object(db, "_open_raw_pg_conn", side_effect=_make_fake_conn):
        # 1. Pool exhaustion: hold 7 connections simultaneously (pool maxsize=6)
        held = [db.get_conn() for _ in range(7)]
        assert len(created) == 7
        for c in held:
            c.close()
        # 6 retained warm with rollback(), 7th overflow cleanly closed
        assert db._PG_POOL.qsize() == 6
        assert created[6].closed is True

        # 2. Failed SQL transaction (non-network) rolls back cleanly before pooling
        w_sql = db.get_conn()
        w_sql._conn.raise_sql_err = True
        with pytest.raises(RuntimeError):
            w_sql.execute("INSERT INTO bad VALUES (?)", (1,))
        w_sql._conn.raise_sql_err = False
        before_rb = w_sql._conn.rollbacks
        w_sql.close()
        assert w_sql._conn.rollbacks == before_rb + 1
        assert w_sql._conn.closed is False

        # 3. Broken socket (OSError) evicts poisoned connection instead of pooling it
        while not db._PG_POOL.empty():
            raw_c, _ = db._PG_POOL.get_nowait()
            raw_c.close()
        w_broken = db.get_conn()
        w_broken._conn.raise_oserror = True
        with pytest.raises(OSError):
            w_broken.execute("SELECT 1")
        w_broken.close()
        assert w_broken._conn.closed is True
        assert db._PG_POOL.qsize() == 0


def test_concurrent_requests_and_order_creation(client):
    client.cookies.clear()
    # Login as CI Buyer
    r_li = client.post(
        "/login",
        data={"identifier": "9876543211", "password": "StrongPass99", "next": "/"},
        headers={"origin": "http://testserver", "host": "testserver"},
        follow_redirects=False,
    )
    assert r_li.status_code == 303
    buyer_cookie = r_li.cookies["kj_user"]
    client.cookies.clear()

    def _submit_order(idx: int):
        res = client.post(
            "/api/orders",
            json={
                "customer_name": f"ConcBuyer {idx}",
                "phone": "9876543211",
                "village_address": "Kokatnur",
                "payment_mode": "pay_at_shop",
                "delivery_mode": "shop_pickup",
                "items": [{"product_id": 1, "quantity": 1}],
            },
            headers={"origin": "http://testserver", "host": "testserver", "cookie": f"kj_user={buyer_cookie}"},
        )
        return res.status_code, (res.json().get("order", {}).get("order_code") if res.status_code == 201 else None)

    def _read_catalog(_idx: int):
        res = client.get("/api/products")
        return res.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        order_futs = [pool.submit(_submit_order, i) for i in range(6)]
        read_futs = [pool.submit(_read_catalog, i) for i in range(6)]
        order_results = [f.result() for f in order_futs]
        read_results = [f.result() for f in read_futs]

    assert all(s == 200 for s in read_results)
    assert all(s in (201, 429) for s, _ in order_results)
    codes = [c for s, c in order_results if s == 201 and c]
    assert len(codes) >= 1
    assert len(codes) == len(set(codes))


def test_external_retry_timeouts_backoff_and_duplicate_protection(client):
    class _FakeResp:
        def __init__(self, status=200, body=b"ok"):
            self.status = status
            self._body = body

        def read(self, n=-1):
            return self._body[:n] if n > 0 else self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    # 1. GET retries with backoff on TimeoutError and recovers cleanly
    sleeps = []
    calls = [0]

    def _flaky_get(req, timeout=8):
        calls[0] += 1
        if calls[0] < 3:
            raise TimeoutError("read timed out")
        return _FakeResp(200, b"recovered")

    with patch("urllib.request.urlopen", side_effect=_flaky_get), patch("time.sleep", side_effect=lambda s: sleeps.append(s)):
        req = urllib.request.Request("https://example.com")
        status, body = infra.http_fetch_with_retry(req, attempts=3, backoff=0.2)
        assert status == 200
        assert body == b"recovered"
        assert calls[0] == 3
        assert sleeps == [0.2, 0.4]

    # 2. 401 never retries
    calls_401 = [0]

    def _auth_err(req, timeout=8):
        calls_401[0] += 1
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"no"))

    with patch("urllib.request.urlopen", side_effect=_auth_err):
        req = urllib.request.Request("https://example.com")
        with pytest.raises(urllib.error.HTTPError):
            infra.http_fetch_with_retry(req, attempts=3, backoff=0.01)
        assert calls_401[0] == 1

    # 3. Non-idempotent POST (no Idempotency-Key) MUST NOT retry on TimeoutError
    post_calls = [0]

    def _timeout_post(req, timeout=8):
        post_calls[0] += 1
        raise TimeoutError("gateway timed out after send")

    with patch("urllib.request.urlopen", side_effect=_timeout_post):
        req_post = urllib.request.Request("https://api.brevo.com/v3/smtp/email", data=b"{}", method="POST")
        with pytest.raises(TimeoutError):
            infra.http_fetch_with_retry(req_post, attempts=3, backoff=0.01)
        assert post_calls[0] == 1

    # 4. Resend POST carries identical Idempotency-Key across retry
    seen_idem_keys = []

    def _flaky_resend(req, timeout=8):
        seen_idem_keys.append(req.get_header("Idempotency-key"))
        if len(seen_idem_keys) == 1:
            raise TimeoutError("transient drop")
        return _FakeResp(200, b'{"id":"email_1"}')

    with (
        patch.object(mailer, "get_email_config", return_value={"provider": "resend", "api_key": "re_test", "from_email": "shop@example.com"}),
        patch("urllib.request.urlopen", side_effect=_flaky_resend),
        patch("time.sleep"),
    ):
        ok, _ = mailer.send_email("buyer@example.com", "Test", "<p>Hi</p>", "Hi", idempotency_key="reset-req-42")
        assert ok is True
        assert seen_idem_keys == ["reset-req-42", "reset-req-42"]

    # 5. Webhook replay with duplicate wamid skips second delivery
    handled = [0]

    def _fake_bot(ph, name, txt):
        handled[0] += 1
        return "reply", None

    wh_payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "contacts": [{"wa_id": "919876543210", "profile": {"name": "Buyer"}}],
                    "messages": [{"id": "wamid.DUP.999", "from": "919876543210", "type": "text", "text": {"body": "1"}}],
                }
            }]
        }]
    }
    with patch("whatsapp.handle_incoming_whatsapp_message", side_effect=_fake_bot):
        r1 = client.post("/api/whatsapp/webhook", json=wh_payload)
        r2 = client.post("/api/whatsapp/webhook", json=wh_payload)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert handled[0] == 1


def test_product_detail_policies_and_seo_routes(client):
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert '"@type": "JewelryStore"' in r_home.text
    assert "Estimate only" in r_home.text
    assert 'id="catalog-search-btn"' in r_home.text

    r_prod = client.get("/product/traditional-karnataka-mangalsutra")
    assert r_prod.status_code == 200
    assert "Traditional Karnataka Mangalsutra" in r_prod.text
    assert "Estimate only" in r_prod.text

    client.cookies.set("kj_lang", "kn")
    r_prod_kn = client.get("/product/traditional-karnataka-mangalsutra")
    r_pol_kn = client.get("/policies")
    client.cookies.clear()
    assert r_prod_kn.status_code == 200
    assert "ಅಂದಾಜು ಬೆಲೆ ಮಾತ್ರ" in r_prod_kn.text
    assert r_pol_kn.status_code == 200
    assert "ಗೌಪ್ಯತಾ ನೀತಿ" in r_pol_kn.text

    r_missing = client.get("/product/non-existent-ornament-xyz")
    assert r_missing.status_code == 404

    r_pol = client.get("/policies")
    assert r_pol.status_code == 200
    assert "Privacy Notice" in r_pol.text

    r_robots = client.get("/robots.txt")
    assert r_robots.status_code == 200
    assert "Disallow: /admin" in r_robots.text
    assert "Sitemap:" in r_robots.text

    r_sitemap = client.get("/sitemap.xml")
    assert r_sitemap.status_code == 200
    assert "application/xml" in r_sitemap.headers.get("content-type", "")
    assert "/product/traditional-karnataka-mangalsutra" in r_sitemap.text


def test_catalog_sort_stock_filter_and_decimal_order_validation(client):
    # Price sorting and stock filtering
    r_asc = client.get("/api/products?sort=price_asc")
    r_desc = client.get("/api/products?sort=price_desc")
    assert r_asc.status_code == 200
    assert r_desc.status_code == 200
    totals_asc = [p["estimated_total"] for p in r_asc.json()["products"]]
    totals_desc = [p["estimated_total"] for p in r_desc.json()["products"]]
    assert totals_asc == sorted(totals_asc)
    assert totals_desc == sorted(totals_desc, reverse=True)

    # Case-insensitive & category search parity
    r_q_lower = client.get("/api/products?q=bridal")
    r_q_upper = client.get("/api/products?q=BRIDAL")
    assert r_q_lower.status_code == 200
    assert r_q_upper.status_code == 200
    lower_ids = [p["id"] for p in r_q_lower.json()["products"]]
    upper_ids = [p["id"] for p in r_q_upper.json()["products"]]
    assert lower_ids == upper_ids
    assert len(lower_ids) >= 2
    r_q_cat = client.get("/api/products?q=EARRINGS")
    assert r_q_cat.status_code == 200
    assert len(r_q_cat.json()["products"]) >= 1

    # Exact Decimal ROUND_HALF_UP calculation
    rates = {"gold_24k_10g": 80000, "gold_22k_10g": 73333, "gold_18k_10g": 60000, "silver_1kg": 95000}
    calc = db.calculate_item_price({"metal": "22K Gold", "weight_grams": 10.125, "making_charge": 1500.5}, rates)
    assert calc["metal_value"] == 74250
    assert calc["making_charge"] == 1501
    assert calc["estimated_total"] == 75751

    # Out-of-stock ornament blocked from checkout & filtered cleanly
    conn = db.get_conn()
    ts = db.now_str()
    try:
        cur = conn.execute(
            """
            INSERT INTO products (
                slug, category, metal, name_en, name_kn, desc_en, desc_kn,
                weight_grams, making_charge, image_url, in_stock, featured,
                stock_status, is_archived, updated_at, created_at
            ) VALUES (?, 'rings', '22K Gold', 'Sold Ring', 'ಮಾರಾಟವಾದ ಉಂಗುರ', 'Out', 'ಇಲ್ಲ',
                      5.0, 500, '/static/images/ornament-ring.jpg', 0, 0, 'out_of_stock', 0, ?, ?)
            """,
            ("sold-ring-ci-test", ts, ts),
        )
        oos_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    db.invalidate_cache()

    try:
        r_oos = client.get("/api/products?stock_status=out_of_stock")
        r_instock = client.get("/api/products?stock_status=in_stock")
        assert any(p["id"] == oos_id for p in r_oos.json()["products"])
        assert all(p["id"] != oos_id for p in r_instock.json()["products"])

        with pytest.raises(ValueError, match="No valid available ornaments"):
            db.create_order(
                customer_name="Test Buyer",
                phone="9876543210",
                village_address="Kokatnur",
                payment_mode="cod",
                delivery_mode="pickup",
                advance_amount=0,
                advance_ref="",
                items=[{"product_id": oos_id, "quantity": 1}],
            )
    finally:
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM products WHERE id = ?", (oos_id,))
            conn.commit()
        finally:
            conn.close()
        db.invalidate_cache()


def test_bullion_rate_plausibility_and_spike_guard(client):
    assert main._are_rates_plausible(90000, 82500, 67500, 100000) is True
    assert main._are_rates_plausible(0, 82500, 67500, 100000) is False
    assert main._are_rates_plausible(70000, 82500, 67500, 100000) is False  # inverted purity 22K > 24K
    prev = {"gold_24k_10g": 90000, "silver_1kg": 100000, "is_manual_override": 0}
    assert main._are_rates_plausible(130000, 119000, 97500, 100000, prev_rates=prev) is False  # +44% outlier spike

    saved_before = db.get_rates()
    db.update_rates(90000, 82500, 67500, 100000, "CI Baseline", is_manual_override=0)

    class _RateResp:
        def __init__(self, body: bytes):
            self._body = body
            self.status = 200

        def read(self, _n: int = -1):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    bad_gold = (
        b"<html><body>24K Gold /g \xe2\x82\xb9 15,000 "
        b"22K Gold /g \xe2\x82\xb9 13,750 "
        b"18K Gold /g \xe2\x82\xb9 11,250</body></html>"
    )
    ok_silver = b"<html><body>1 Kg May 1, 2026 \xe2\x82\xb9 1,00,000 \xe2\x82\xb9 1,00,000 \xe2\x82\xb9 1,00,000</body></html>"

    def _fake_urlopen(req, timeout=8):
        url = req.full_url
        if "goodreturns.in/gold-rates" in url:
            return _RateResp(bad_gold)
        if "goodreturns.in/silver-rates" in url:
            return _RateResp(ok_silver)
        raise urllib.error.URLError("fallback disabled in unit test")

    try:
        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            res = main.fetch_live_market_rates()
        assert res["gold_24k_10g"] == 90000
    finally:
        db.update_rates(
            saved_before["gold_24k_10g"],
            saved_before["gold_22k_10g"],
            saved_before["gold_18k_10g"],
            saved_before["silver_1kg"],
            saved_before["source"],
            is_manual_override=int(saved_before.get("is_manual_override") or 0),
        )


def _login_owner_pin(client, pin="9980", totp_code=""):
    client.cookies.clear()
    return client.post(
        "/admin/login",
        data={"pin": pin, "totp_code": totp_code},
        follow_redirects=False,
    )


def _login_buyer(client, identifier: str, password: str, ip: str = "198.51.100.1"):
    client.cookies.clear()
    return client.post(
        "/login",
        data={"identifier": identifier, "password": password},
        headers={"cf-connecting-ip": ip},
        follow_redirects=False,
    )


def test_admin_product_edit_and_soft_archive(client):
    r_login = _login_owner_pin(client)
    assert r_login.status_code == 303

    r_add = client.post(
        "/admin/products",
        data={
            "category": "bangles",
            "metal": "22K Gold",
            "name_en": "Sprint2 Test Kada",
            "name_kn": "ಟೆಸ್ಟ್ ಕಡಗ",
            "weight_grams": "12.0",
            "making_charge": "2400",
            "image_url": "/static/images/ornament-bangles.jpg",
            "desc_en": "Original desc",
            "desc_kn": "ಮೂಲ ವಿವರ",
            "stock_status": "in_stock",
            "net_weight_grams": "11.5",
            "huid_code": "",
        },
        follow_redirects=False,
    )
    assert r_add.status_code == 303

    prods = [p for p in db.list_products(include_archived=True) if p["name_en"] == "Sprint2 Test Kada"]
    assert len(prods) == 1
    pid = prods[0]["id"]
    slug = prods[0]["slug"]

    try:
        r_edit = client.post(
            f"/admin/products/{pid}/edit",
            data={
                "category": "bangles",
                "metal": "22K Gold",
                "name_en": "Sprint2 Edited Kada",
                "name_kn": "ತಿದ್ದುಪಡಿ ಕಡಗ",
                "weight_grams": "12.5",
                "making_charge": "2900",
                "image_url": "/static/images/ornament-kids.jpg",
                "desc_en": "Updated desc",
                "desc_kn": "ಹೊಸ ವಿವರ",
                "stock_status": "made_to_order",
                "net_weight_grams": "12.0",
                "huid_code": "ab12cd",
            },
            follow_redirects=False,
        )
        assert r_edit.status_code == 303

        edited = db.get_product(pid)
        assert edited["name_en"] == "Sprint2 Edited Kada"
        assert edited["stock_status"] == "made_to_order"
        assert edited["net_weight_grams"] == 12.0
        assert edited["huid_code"] == "AB12CD"

        r_arch = client.post(f"/admin/products/{pid}/archive", data={"archived": "1"}, follow_redirects=False)
        assert r_arch.status_code == 303
        assert all(p["id"] != pid for p in client.get("/api/products").json()["products"])
        assert client.get(f"/product/{slug}").status_code == 404
        assert "Sprint2 Edited Kada" in client.get("/admin?show_archived=1").text

        r_rest = client.post(f"/admin/products/{pid}/archive", data={"archived": "0"}, follow_redirects=False)
        assert r_rest.status_code == 303
        assert any(p["id"] == pid for p in client.get("/api/products").json()["products"])
    finally:
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM products WHERE id = ?", (pid,))
            conn.commit()
        finally:
            conn.close()
        db.invalidate_cache()
        client.cookies.clear()


def test_admin_rate_override_reason_and_history(client):
    saved_before = db.get_rates()
    assert _login_owner_pin(client).status_code == 303
    try:
        r_no_reason = client.post(
            "/admin/rates",
            data={
                "gold_24k_10g": "95000",
                "gold_22k_10g": "87000",
                "gold_18k_10g": "71000",
                "silver_1kg": "105000",
                "source": "Manual Test",
                "override_reason": "",
            },
            follow_redirects=False,
        )
        assert r_no_reason.status_code == 400

        r_ok = client.post(
            "/admin/rates",
            data={
                "gold_24k_10g": "95000",
                "gold_22k_10g": "87000",
                "gold_18k_10g": "71000",
                "silver_1kg": "105000",
                "source": "Kokatnur Shop Rate",
                "override_reason": "Morning festival adjustment",
            },
            follow_redirects=False,
        )
        assert r_ok.status_code == 303
        hist = db.list_rate_history(5)
        assert hist and hist[0]["reason"] == "Morning festival adjustment"
        assert hist[0]["actor"] == "Owner (PIN)"
        audits = db.list_audit_logs(10)
        assert any(a["action"] == "rates_override" for a in audits)
    finally:
        db.update_rates(
            saved_before["gold_24k_10g"],
            saved_before["gold_22k_10g"],
            saved_before["gold_18k_10g"],
            saved_before["silver_1kg"],
            saved_before["source"],
            is_manual_override=int(saved_before.get("is_manual_override") or 0),
        )
        client.cookies.clear()


def test_order_lifecycle_transition_guardrails_and_private_notes(client):
    sample_id = db.list_products()[0]["id"]
    order = db.create_order(
        customer_name="Sprint2 Buyer",
        phone="9876500112",
        village_address="Kokatnur",
        payment_mode="pay_at_shop",
        delivery_mode="shop_pickup",
        advance_amount=0,
        advance_ref="",
        items=[{"product_id": sample_id, "quantity": 1}],
    )
    oid = order["id"]
    ocode = order["order_code"]
    assert _login_owner_pin(client).status_code == 303
    try:
        r_done = client.post(
            f"/admin/orders/{oid}/status",
            data={
                "status": "completed",
                "status_note": "Handed over after weighing",
                "internal_notes": "VIP_SECRET_NOTE_99",
            },
            follow_redirects=False,
        )
        assert r_done.status_code == 303

        # Backward / terminal jumps blocked cleanly
        assert client.post(f"/admin/orders/{oid}/status", data={"status": "pending"}).status_code == 400
        assert client.post(f"/admin/orders/{oid}/status", data={"status": "cancelled"}).status_code == 400

        # Admin filter works and public track never leaks internal_notes
        r_adm = client.get(f"/admin?order_q={ocode}&order_status=completed")
        assert r_adm.status_code == 200
        assert "VIP_SECRET_NOTE_99" in r_adm.text
        r_trk = client.get(f"/api/track?q={ocode}")
        assert r_trk.status_code == 200
        assert "VIP_SECRET_NOTE_99" not in r_trk.text
    finally:
        client.cookies.clear()


def test_admin_staff_roles_permissions_and_totp_2fa(client):
    u, err = db.create_user("Ramesh Staff", "9845001122", "ramesh.staff@example.com", "Sindagi", "StaffPass#2026")
    assert err is None
    assert _login_owner_pin(client).status_code == 303
    try:
        r_role = client.post(
            "/admin/users/role",
            data={"identifier": "9845001122", "role": "staff"},
            follow_redirects=False,
        )
        assert r_role.status_code == 303

        # Staff logs in via account credentials
        client.cookies.clear()
        r_staff_login = client.post(
            "/admin/login",
            data={"identifier": "9845001122", "password": "StaffPass#2026"},
            follow_redirects=False,
        )
        assert r_staff_login.status_code == 303
        assert client.get("/admin").status_code == 200

        # Staff blocked from owner/manager restricted actions (HTTP 403)
        assert client.post("/admin/backup.json").status_code == 403
        assert client.post("/admin/users/role", data={"identifier": "9845001122", "role": "owner"}).status_code == 403
        assert client.post(
            "/admin/rates",
            data={
                "gold_24k_10g": "90000",
                "gold_22k_10g": "82500",
                "gold_18k_10g": "67500",
                "silver_1kg": "95000",
                "source": "Staff Attempt",
                "override_reason": "Trying override",
            },
        ).status_code == 403
        assert client.post(
            "/admin/products",
            data={
                "category": "rings",
                "metal": "22K Gold",
                "name_en": "X",
                "name_kn": "X",
                "weight_grams": "5",
                "making_charge": "500",
                "image_url": "/static/images/ornament-rings.jpg",
                "desc_en": "X",
                "desc_kn": "X",
            },
        ).status_code == 403

        # Owner TOTP 2FA start -> confirm -> verify login enforcement -> disable
        assert _login_owner_pin(client).status_code == 303
        assert client.post("/admin/security/totp", data={"action": "start"}, follow_redirects=False).status_code == 303
        pending_sec = db.get_setting("owner_totp_pending")
        assert len(pending_sec) >= 16
        code_now = db._totp_at(pending_sec, int(time.time()) // 30)
        assert client.post(
            "/admin/security/totp",
            data={"action": "confirm", "totp_code": code_now},
            follow_redirects=False,
        ).status_code == 303

        # PIN without TOTP rejected; PIN + valid TOTP succeeds
        assert _login_owner_pin(client, pin="9980", totp_code="").status_code == 401
        assert _login_owner_pin(client, pin="9980", totp_code=code_now).status_code == 303
    finally:
        if db.get_setting("owner_totp_enabled") == "1":
            sec = db.get_setting("owner_totp_secret")
            code_clean = db._totp_at(sec, int(time.time()) // 30)
            _login_owner_pin(client, pin="9980", totp_code=code_clean)
            client.post("/admin/security/totp", data={"action": "disable", "confirm_pin": "9980"}, follow_redirects=False)
        db.set_setting("owner_totp_pending", "")
        db.set_user_role_by_identifier("9845001122", "buyer")
        client.cookies.clear()


def test_calculator_preview_and_quotation_workflow(client):
    r_prev = client.post(
        "/api/calculator/preview",
        json={
            "metal": "22K Gold",
            "weight_grams": 10.0,
            "wastage_pct": 2.0,
            "making_mode": "per_gram",
            "making_value": 500,
            "include_gst": True,
        },
    )
    assert r_prev.status_code == 200
    est = r_prev.json()["estimate"]
    assert est["estimated_making"] == 5000
    assert (
        est["estimated_metal_value"] + est["estimated_wastage"] + est["estimated_making"] + est["estimated_gst"]
        == est["estimated_total"]
    )

    # Buyer A requests a quotation; Buyer B created for authorization check
    u_a, err_a = db.create_user("Quote Buyer A", "9845112233", "quotea@example.com", "Kokatnur", "QuotePass#1")
    u_b, err_b = db.create_user("Quote Buyer B", "9845112244", "quoteb@example.com", "Sindagi", "QuotePass#2")
    assert err_a is None and err_b is None

    assert _login_buyer(client, "9845112233", "QuotePass#1", ip="198.51.100.11").status_code == 303
    r_q = client.post(
        "/api/quotations",
        json={
            "metal": "22K Gold",
            "weight_grams": 10.0,
            "wastage_pct": 0.0,
            "making_mode": "per_gram",
            "making_value": 500,
            "include_gst": True,
            "notes": "Traditional Vati finish",
        },
    )
    assert r_q.status_code == 201
    q = r_q.json()["quotation"]
    assert q["quote_code"].startswith("KQ-")
    qid = q["id"]

    # Owner submits confirmed shop quote
    assert _login_owner_pin(client).status_code == 303
    r_send = client.post(
        f"/admin/quotations/{qid}/quote",
        data={"shop_quoted_total": "125000", "shop_note": "Confirmed 7-day crafting"},
        follow_redirects=False,
    )
    assert r_send.status_code == 303

    # Buyer B cannot respond to Buyer A's quotation
    assert _login_buyer(client, "9845112244", "QuotePass#2", ip="198.51.100.12").status_code == 303
    assert client.post(f"/account/quotations/{qid}/respond", data={"decision": "approved"}, follow_redirects=False).status_code == 400

    # Buyer A approves shop quote and sees it in /account
    assert _login_buyer(client, "9845112233", "QuotePass#1", ip="198.51.100.13").status_code == 303
    r_acc_resp = client.post(f"/account/quotations/{qid}/respond", data={"decision": "approved"}, follow_redirects=False)
    assert r_acc_resp.status_code == 303
    r_acc = client.get("/account")
    assert r_acc.status_code == 200
    assert q["quote_code"] in r_acc.text
    assert "Approved" in r_acc.text
    client.cookies.clear()


def test_secure_image_upload_exif_strip_and_access_control(client):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 40), (210, 175, 45)).save(buf, "JPEG", exif=b"Exif\x00\x00SECRET_GPS_COORD")
    jpeg_bytes = buf.getvalue()

    # Unauthenticated uploads rejected
    client.cookies.clear()
    assert client.post("/api/uploads", files={"file": ("ref.jpg", jpeg_bytes, "image/jpeg")}, data={"purpose": "reference"}).status_code == 401

    # Login Buyer A (or create if needed)
    db.create_user("Upload Buyer A", "9845223344", "upa@example.com", "Kokatnur", "UpPass#1")
    db.create_user("Upload Buyer B", "9845223355", "upb@example.com", "Sindagi", "UpPass#2")
    assert _login_buyer(client, "9845223344", "UpPass#1", ip="198.51.100.21").status_code == 303

    # SVG / XSS payload rejected
    r_svg = client.post(
        "/api/uploads",
        files={"file": ("evil.svg", b"<svg onload='alert(1)'></svg>", "image/svg+xml")},
        data={"purpose": "reference"},
    )
    assert r_svg.status_code == 400

    # Valid JPEG sanitized to WebP without EXIF, restricted to owner + admin
    r_up = client.post(
        "/api/uploads",
        files={"file": ("design.jpg", jpeg_bytes, "image/jpeg")},
        data={"purpose": "reference"},
    )
    assert r_up.status_code == 201
    up = r_up.json()
    up_url = up["url"]
    up_id = up["public_id"]

    r_own = client.get(up_url)
    assert r_own.status_code == 200
    assert r_own.headers.get("content-type") == "image/webp"
    assert "no-store" in r_own.headers.get("cache-control", "")
    assert b"SECRET_GPS_COORD" not in r_own.content

    # Buyer B blocked from viewing Buyer A photo OR binding it to repair request
    client.cookies.clear()
    assert client.get(up_url).status_code == 403
    assert _login_buyer(client, "9845223355", "UpPass#2", ip="198.51.100.22").status_code == 303
    assert client.get(up_url).status_code == 403
    r_idor = client.post(
        "/api/custom-repairs",
        json={
            "request_type": "custom_design",
            "customer_name": "Attacker",
            "phone": "9845223355",
            "village_address": "Sindagi",
            "ornament_type": "Ring",
            "metal": "22K Gold",
            "description": "Trying IDOR photo",
            "reference_upload_id": up_id,
        },
    )
    assert r_idor.status_code == 400

    # Owner admin can view private customer photo AND upload public product photo
    assert _login_owner_pin(client).status_code == 303
    assert client.get(up_url).status_code == 200
    r_prod_up = client.post(
        "/api/uploads",
        files={"file": ("shop.jpg", jpeg_bytes, "image/jpeg")},
        data={"purpose": "product"},
    )
    assert r_prod_up.status_code == 201
    prod_url = r_prod_up.json()["url"]
    client.cookies.clear()
    assert client.get(prod_url).status_code == 200


def test_wishlist_toggle_and_compare_markup(client):
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert 'id="gold-calculator"' in r_home.text
    assert 'id="compare-bar"' in r_home.text
    assert 'class="card-tool-btn compare-btn"' in r_home.text

    pid = db.list_products()[0]["id"]
    client.cookies.clear()
    assert client.post("/api/wishlist/toggle", json={"product_id": pid}).status_code == 401

    db.create_user("Wish Buyer", "9845334455", "wish@example.com", "Kokatnur", "WishPass#1")
    assert _login_buyer(client, "9845334455", "WishPass#1", ip="198.51.100.31").status_code == 303
    assert 'id="req-ref-file"' in client.get("/").text

    r_w1 = client.post("/api/wishlist/toggle", json={"product_id": pid})
    assert r_w1.status_code == 200
    assert r_w1.json()["saved"] is True
    assert any(p["id"] == pid and p["in_wishlist"] is True for p in client.get("/api/products").json()["products"])
    assert "My Saved Wishlist (1)" in client.get("/account").text

    r_w2 = client.post("/api/wishlist/toggle", json={"product_id": pid})
    assert r_w2.status_code == 200
    assert r_w2.json()["saved"] is False
    client.cookies.clear()


def test_pwa_app_shell_mode_and_manifest_shortcuts(client):
    r_web = client.get("/")
    assert r_web.status_code == 200
    assert '<body class="dark-mode"' in r_web.text
    assert 'class="app-bottom-nav"' in r_web.text

    r_pwa = client.get("/?source=pwa")
    assert r_pwa.status_code == 200
    assert '<body class="dark-mode is-pwa-app"' in r_pwa.text
    assert 'data-app-tab="shop"' in r_pwa.text
    assert 'data-app-views="shop,calc"' in r_pwa.text
    assert 'data-app-views="repair"' in r_pwa.text
    assert 'id="app-cart-badge"' in r_pwa.text
    assert 'id="app-more-sheet"' in r_pwa.text

    r_app_preview = client.get("/?app=1")
    assert r_app_preview.status_code == 200
    assert "is-pwa-app" in r_app_preview.text

    r_man = client.get("/manifest.webmanifest")
    assert r_man.status_code == 200
    m = r_man.json()
    assert m["display"] == "standalone"
    assert len(m.get("shortcuts", [])) >= 4
    assert any("app_tab=calc" in s["url"] for s in m["shortcuts"])
