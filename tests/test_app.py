import io
import json
import os
import tempfile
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
    # Unauthenticated order / repair must return 401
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

    # Sign up fresh test buyer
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

    # Place authenticated order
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

    # Track requires exact code or full 10-digit phone (no partial wildcard leaks)
    r_short = client.get("/api/track?q=9")
    assert r_short.status_code == 200
    assert r_short.json()["orders"] == []

    r_exact = client.get(f"/api/track?q={order_code}")
    assert r_exact.status_code == 200
    assert len(r_exact.json()["orders"]) == 1
    client.cookies.clear()


def test_admin_backup_and_cache_headers(client):
    r_unauth = client.get("/admin/backup.json")
    assert r_unauth.status_code == 401
    assert "no-store" in r_unauth.headers.get("cache-control", "")

    r_login = client.post(
        "/admin/login",
        data={"pin": main.ADMIN_PIN},
        headers={"origin": "http://testserver", "host": "testserver"},
        follow_redirects=False,
    )
    assert r_login.status_code == 303
    assert "kj_admin" in r_login.cookies

    r_bak = client.get("/admin/backup.json")
    assert r_bak.status_code == 200
    assert "no-store" in r_bak.headers.get("cache-control", "")
    bak = r_bak.json()
    assert len(bak["products"]) == 12
    raw_text = json.dumps(bak)
    assert "password_hash" not in raw_text
    assert "internal_session_secret" not in raw_text


def test_db_indexes_created():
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


def test_http_retry_helper():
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

    calls = [0]

    def _flaky_urlopen(req, timeout=8):
        calls[0] += 1
        if calls[0] == 1:
            raise urllib.error.URLError("transient drop")
        return _FakeResp(200, b"recovered")

    with patch("urllib.request.urlopen", side_effect=_flaky_urlopen):
        req = urllib.request.Request("https://example.com")
        status, body = infra.http_fetch_with_retry(req, attempts=2, backoff=0.01)
        assert status == 200
        assert body == b"recovered"
        assert calls[0] == 2

    # 401 must NOT retry
    calls_401 = [0]

    def _auth_err(req, timeout=8):
        calls_401[0] += 1
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"no"))

    with patch("urllib.request.urlopen", side_effect=_auth_err):
        req = urllib.request.Request("https://example.com")
        with pytest.raises(urllib.error.HTTPError):
            infra.http_fetch_with_retry(req, attempts=3, backoff=0.01)
        assert calls_401[0] == 1


def test_pg_pool_wrapper_reuse_and_rollback():
    class _FakeRawCursor:
        def execute(self, sql, params=()):
            return None

        def fetchone(self):
            return (1,)

    class _FakeRawConn:
        def __init__(self):
            self.rollbacks = 0
            self.closed = False

        def cursor(self):
            return _FakeRawCursor()

        def rollback(self):
            self.rollbacks += 1

        def close(self):
            self.closed = True

    while not db._PG_POOL.empty():
        db._PG_POOL.get_nowait()

    raw = _FakeRawConn()
    wrapped = db.PgConnWrapper(raw, pooled=True)
    wrapped.close()
    # Second close must be a safe no-op
    wrapped.close()
    assert raw.rollbacks == 1
    assert not raw.closed
    assert db._PG_POOL.qsize() == 1

    # Draining pool cleans up properly
    db._PG_POOL.get_nowait()
