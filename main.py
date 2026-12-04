import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, Cookie, FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

import db
import whatsapp
from translations import CATEGORIES, TRANSLATIONS

BASE_DIR = Path(__file__).resolve().parent
ADMIN_PIN = os.environ.get("KALIKADEVI_ADMIN_PIN", "9980")
SESSION_SECRET = os.environ.get("KALIKADEVI_SESSION_SECRET") or hashlib.sha256(
    (ADMIN_PIN + ":" + str(BASE_DIR)).encode()
).hexdigest()
ALLOWED_STATUSES = {"pending", "confirmed", "crafting", "ready", "completed", "cancelled"}
_RATE_LOCK = threading.Lock()
_LOGIN_FAILS: dict[str, list[float]] = {}
_PUBLIC_HITS: dict[str, list[float]] = {}
_LAST_RATE_REFRESH = 0.0


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "unknown")


def _check_rate_limit(bucket: dict[str, list[float]], key: str, limit: int, window_sec: int) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        hits = [t for t in bucket.get(key, []) if (now - t) < window_sec]
        if len(hits) >= limit:
            bucket[key] = hits
            return False
        hits.append(now)
        bucket[key] = hits
        return True


def _sign_admin_session() -> str:
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    payload = f"{ts}.{nonce}"
    sig = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _is_valid_admin_session(cookie_val: Optional[str]) -> bool:
    if not cookie_val:
        return False
    parts = cookie_val.split(".")
    if len(parts) != 3:
        return False
    ts_str, nonce, sig = parts
    if not ts_str.isdigit():
        return False
    age = time.time() - int(ts_str)
    if age < -60 or age > 60 * 60 * 12:
        return False
    expected = hmac.new(SESSION_SECRET.encode(), f"{ts_str}.{nonce}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def _verify_same_origin(request: Request) -> None:
    """Reject cross-site form/fetch POSTs to admin endpoints."""
    host = request.headers.get("host", "").lower()
    origin = request.headers.get("origin", "")
    referer = request.headers.get("referer", "")
    if origin:
        parsed = urllib.parse.urlparse(origin)
        if parsed.netloc.lower() != host:
            raise HTTPException(status_code=403, detail="Cross-site request blocked")
    elif referer:
        parsed = urllib.parse.urlparse(referer)
        if parsed.netloc.lower() != host:
            raise HTTPException(status_code=403, detail="Cross-site request blocked")


def _is_https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"

def format_inr(value: float) -> str:
    """Format a number using Indian digit grouping (e.g. 1,28,240)."""
    n = round(float(value or 0))
    s = str(abs(n))
    if len(s) <= 3:
        res = s
    else:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        res = ",".join(reversed(groups)) + "," + last3
    return f"-{res}" if n < 0 else res


_hide_docs = db.IS_POSTGRES or os.environ.get("DISABLE_DOCS") == "1"
app = FastAPI(
    title="Kalikadevi Jewelers",
    docs_url=None if _hide_docs else "/docs",
    redoc_url=None if _hide_docs else "/redoc",
    openapi_url=None if _hide_docs else "/openapi.json",
)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.on_event("startup")
def _startup_warm():
    def _warm():
        try:
            db.init_db()
            r = db.get_rates()
            db.list_products(rates=r)
            db.get_all_settings()
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True).start()


@app.middleware("http")
async def add_security_and_cache_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=604800")
    return response


app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["inr"] = format_inr


def get_lang(lang_cookie: Optional[str]) -> str:
    return "kn" if lang_cookie == "kn" else "en"


def fetch_live_market_rates() -> dict:
    """
    Fetch live Karnataka retail bullion rates (24K, 22K, 18K Gold + Silver)
    from GoodReturns Karnataka, falling back to international XAU/XAG + USD/INR
    spot with Indian landed bullion parity if unavailable.
    """
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        g_html = urllib.request.urlopen(
            urllib.request.Request("https://www.goodreturns.in/gold-rates/bangalore.html", headers=headers),
            timeout=6,
        ).read().decode("utf-8", errors="ignore")
        g_body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", g_html[g_html.find("<body"):]))
        m24 = re.search(r"24K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)
        m22 = re.search(r"22K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)
        m18 = re.search(r"18K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)

        s_html = urllib.request.urlopen(
            urllib.request.Request("https://www.goodreturns.in/silver-rates/bangalore.html", headers=headers),
            timeout=6,
        ).read().decode("utf-8", errors="ignore")
        s_body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s_html[s_html.find("<body"):]))
        ms = re.search(
            r"1 Kg\s+[A-Za-z]+\s+\d+,\s+\d+\s+(?:&#x20b9;|₹)\s*[0-9,]+\s+(?:&#x20b9;|₹)\s*[0-9,]+\s+(?:&#x20b9;|₹)\s*([0-9,]+)",
            s_body,
        )

        if m24 and m22 and m18 and ms:
            gold_24k_10g = int(m24.group(1).replace(",", "")) * 10
            gold_22k_10g = int(m22.group(1).replace(",", "")) * 10
            gold_18k_10g = int(m18.group(1).replace(",", "")) * 10
            silver_1kg = int(ms.group(1).replace(",", ""))
            return db.update_rates(
                gold_24k_10g=gold_24k_10g,
                gold_22k_10g=gold_22k_10g,
                gold_18k_10g=gold_18k_10g,
                silver_1kg=silver_1kg,
                source="Karnataka Live Bullion (Excl. 3% GST)",
                is_manual_override=0,
            )
    except Exception:
        pass

    try:
        req_au = urllib.request.Request("https://api.gold-api.com/price/XAU", headers={"User-Agent": "Mozilla/5.0"})
        req_ag = urllib.request.Request("https://api.gold-api.com/price/XAG", headers={"User-Agent": "Mozilla/5.0"})
        req_fx = urllib.request.Request("https://open.er-api.com/v6/latest/USD", headers={"User-Agent": "Mozilla/5.0"})

        with urllib.request.urlopen(req_au, timeout=5) as r1:
            xau_usd_oz = float(json.loads(r1.read().decode())["price"])
        with urllib.request.urlopen(req_ag, timeout=5) as r2:
            xag_usd_oz = float(json.loads(r2.read().decode())["price"])
        with urllib.request.urlopen(req_fx, timeout=5) as r3:
            usd_inr = float(json.loads(r3.read().decode())["rates"]["INR"])

        gold_24k_10g = round((xau_usd_oz / 31.1034768) * usd_inr * 10 * 1.144 / 10) * 10
        gold_22k_10g = round(gold_24k_10g * 0.9166 / 10) * 10
        gold_18k_10g = round(gold_24k_10g * 0.750 / 10) * 10
        silver_1kg = round((xag_usd_oz / 31.1034768) * usd_inr * 1000 * 1.26 / 50) * 50

        return db.update_rates(
            gold_24k_10g=gold_24k_10g,
            gold_22k_10g=gold_22k_10g,
            gold_18k_10g=gold_18k_10g,
            silver_1kg=silver_1kg,
            source="Live Bullion Spot Parity (INR)",
            is_manual_override=0,
        )
    except Exception:
        return db.get_rates()


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1, le=50)


class OrderCreateIn(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=10, max_length=20)
    village_address: str = Field(..., min_length=2, max_length=250)
    payment_mode: str = "pay_at_shop"
    delivery_mode: str = "shop_pickup"
    advance_amount: float = Field(default=0, ge=0, le=10000000)
    advance_ref: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=400)
    items: list[OrderItemIn] = Field(..., min_length=1, max_length=30)


class CustomRepairIn(BaseModel):
    request_type: str = "repair"
    customer_name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=10, max_length=20)
    village_address: str = Field(..., min_length=2, max_length=250)
    ornament_type: str = Field(..., min_length=1, max_length=120)
    metal: str = Field(default="22K Gold", max_length=50)
    approx_weight: str = Field(default="", max_length=40)
    payment_mode: str = "pay_at_shop"
    description: str = Field(..., min_length=2, max_length=600)


@app.get("/set-lang/{lang}")
def set_language(request: Request, lang: str, next: str = "/"):
    chosen = "kn" if lang == "kn" else "en"
    safe_next = next if (next.startswith("/") and not next.startswith("//") and "\\" not in next and "://" not in next) else "/"
    resp = RedirectResponse(url=safe_next, status_code=302)
    resp.set_cookie("kj_lang", chosen, max_age=60 * 60 * 24 * 365, samesite="lax", secure=_is_https(request))
    return resp


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def home_page(request: Request, kj_lang: Optional[str] = Cookie(default=None)):
    lang = get_lang(kj_lang)
    rates = db.get_rates()
    products = db.list_products(rates=rates)
    sp = whatsapp.seller_phone()
    for p in products:
        p["wa_order_url"] = whatsapp.build_direct_product_order_url(p, lang, seller_ph=sp)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "rates": rates,
            "products": products,
            "seller_wa_chat": whatsapp.build_wa_link(
                sp,
                "ನಮಸ್ಕಾರ ಉಮೇಶ್ ಪತ್ತಾರ್, ನನಗೆ ಆಭರಣ ಆರ್ಡರ್ ಮಾಡಬೇಕು" if lang == "kn" else "Namaste Umesh Pattar, I want to order jewellery on WhatsApp",
            ),
            "active_page": "home",
        },
    )


@app.get("/track", response_class=HTMLResponse)
def track_page(request: Request, kj_lang: Optional[str] = Cookie(default=None)):
    lang = get_lang(kj_lang)
    return templates.TemplateResponse(
        request,
        "track.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "active_page": "track",
        },
    )


def _dispatch_whatsapp(ref_code: str, role: str, phone: str, text: str) -> None:
    if whatsapp.is_cloud_api_configured():
        ok, detail = whatsapp.send_cloud_whatsapp(phone, text)
        db.log_whatsapp(ref_code, role, phone, "cloud_api", "sent" if ok else "failed", detail)
    else:
        db.log_whatsapp(ref_code, role, phone, "1_tap_link", "ready", "Click-to-WhatsApp link generated")


@app.get("/admin", response_class=HTMLResponse)
def admin_page(
    request: Request,
    kj_lang: Optional[str] = Cookie(default=None),
    kj_admin: Optional[str] = Cookie(default=None),
):
    lang = get_lang(kj_lang)
    authed = _is_valid_admin_session(kj_admin)
    orders = []
    repairs = []
    wa_logs = []
    if authed:
        conn = db.get_conn()
        orders = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()]
        for o in orders:
            o["items"] = json.loads(o["items_json"])
            msg = whatsapp.format_status_update_message(o["order_code"], o["customer_name"], o["status"], lang)
            o["wa_buyer_url"] = whatsapp.build_wa_link(o["phone"], msg)
        repairs = [dict(r) for r in conn.execute("SELECT * FROM custom_repairs ORDER BY id DESC").fetchall()]
        for r in repairs:
            msg = whatsapp.format_status_update_message(r["request_code"], r["customer_name"], r["status"], lang)
            r["wa_buyer_url"] = whatsapp.build_wa_link(r["phone"], msg)
        conn.close()
        wa_logs = db.list_whatsapp_logs(25)
    wa_cfg = whatsapp.get_wa_config()
    safe_wa_cfg = {
        "has_token": bool(wa_cfg["token"]),
        "phone_id": wa_cfg["phone_id"],
        "verify_token": wa_cfg["verify_token"],
        "seller_phone": wa_cfg["seller_phone"],
    }
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "rates": db.get_rates(),
            "authed": authed,
            "error": None,
            "orders": orders,
            "repairs": repairs,
            "wa_configured": whatsapp.is_cloud_api_configured(),
            "wa_cfg": safe_wa_cfg,
            "wa_logs": wa_logs,
            "active_page": "admin",
        },
    )


@app.post("/admin/login")
def admin_login(
    request: Request,
    pin: str = Form(...),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = get_lang(kj_lang)
    ip = _client_ip(request)
    if not _check_rate_limit(_LOGIN_FAILS, ip, limit=10, window_sec=600):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in 10 minutes.")
    if not hmac.compare_digest(pin.strip(), ADMIN_PIN):
        return templates.TemplateResponse(
            request,
            "admin.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "rates": db.get_rates(),
                "authed": False,
                "error": "Invalid Owner PIN",
                "orders": [],
                "repairs": [],
                "active_page": "admin",
            },
            status_code=401,
        )
    with _RATE_LOCK:
        _LOGIN_FAILS.pop(ip, None)
    resp = RedirectResponse(url="/admin", status_code=303)
    resp.set_cookie(
        "kj_admin",
        _sign_admin_session(),
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        max_age=60 * 60 * 12,
    )
    return resp


@app.get("/admin/logout")
def admin_logout():
    resp = RedirectResponse(url="/admin", status_code=302)
    resp.delete_cookie("kj_admin")
    return resp


@app.post("/admin/rates")
def admin_save_rates(
    request: Request,
    gold_24k_10g: float = Form(...),
    gold_22k_10g: float = Form(...),
    gold_18k_10g: float = Form(...),
    silver_1kg: float = Form(...),
    source: str = Form(...),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if min(gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg) <= 0:
        raise HTTPException(status_code=400, detail="Rates must be positive numbers")
    db.update_rates(gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, source.strip()[:120], 1)
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/products")
def admin_add_product(
    request: Request,
    category: str = Form(...),
    metal: str = Form(...),
    name_en: str = Form(...),
    name_kn: str = Form(...),
    weight_grams: float = Form(...),
    making_charge: float = Form(...),
    image_url: str = Form(...),
    desc_en: str = Form(...),
    desc_kn: str = Form(...),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if weight_grams <= 0 or making_charge < 0 or not image_url.startswith("/static/images/"):
        raise HTTPException(status_code=400, detail="Invalid ornament fields")
    slug = f"{category}-{re.sub(r'[^a-z0-9-]+', '', name_en.lower().replace(' ', '-'))}-{int(time.time())}"
    conn = db.get_conn()
    conn.execute(
        """
        INSERT INTO products (
            slug, category, metal, name_en, name_kn, desc_en, desc_kn,
            weight_grams, making_charge, image_url, in_stock, featured, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
        """,
        (slug, category[:40], metal[:40], name_en.strip()[:120], name_kn.strip()[:120], desc_en.strip()[:400], desc_kn.strip()[:400], weight_grams, making_charge, image_url, db.now_str()),
    )
    conn.commit()
    conn.close()
    db.invalidate_cache()
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/orders/{order_id}/status")
def admin_update_order_status(
    request: Request,
    order_id: int,
    background_tasks: BackgroundTasks = None,
    status: str = Form(...),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    conn = db.get_conn()
    conn.execute("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?", (status, db.now_str(), order_id))
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    conn.commit()
    conn.close()
    if row and whatsapp.is_cloud_api_configured():
        msg = whatsapp.format_status_update_message(row["order_code"], row["customer_name"], status, "en")
        if background_tasks:
            background_tasks.add_task(_dispatch_whatsapp, row["order_code"], "buyer_status", row["phone"], msg)
        else:
            _dispatch_whatsapp(row["order_code"], "buyer_status", row["phone"], msg)
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/admin/repairs/{req_id}/status")
def admin_update_repair_status(
    request: Request,
    req_id: int,
    background_tasks: BackgroundTasks = None,
    status: str = Form(...),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    conn = db.get_conn()
    conn.execute("UPDATE custom_repairs SET status = ? WHERE id = ?", (status, req_id))
    row = conn.execute("SELECT * FROM custom_repairs WHERE id = ?", (req_id,)).fetchone()
    conn.commit()
    conn.close()
    if row and whatsapp.is_cloud_api_configured():
        msg = whatsapp.format_status_update_message(row["request_code"], row["customer_name"], status, "en")
        if background_tasks:
            background_tasks.add_task(_dispatch_whatsapp, row["request_code"], "buyer_status", row["phone"], msg)
        else:
            _dispatch_whatsapp(row["request_code"], "buyer_status", row["phone"], msg)
    return RedirectResponse(url="/admin", status_code=303)


@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    return {"status": "ok", "database": "postgresql" if db.IS_POSTGRES else "sqlite"}


# --- JSON REST APIs ---
@app.get("/api/rates")
def api_rates():
    return {"rates": db.get_rates()}


@app.post("/api/rates/refresh")
def api_rates_refresh(kj_admin: Optional[str] = Cookie(default=None)):
    global _LAST_RATE_REFRESH
    now = time.monotonic()
    if not _is_valid_admin_session(kj_admin) and (now - _LAST_RATE_REFRESH) < 60:
        return {"rates": db.get_rates()}
    _LAST_RATE_REFRESH = now
    rates = fetch_live_market_rates()
    return {"rates": rates}


@app.post("/admin/whatsapp-settings")
def admin_save_wa_settings(
    request: Request,
    whatsapp_token: str = Form(""),
    whatsapp_phone_id: str = Form(""),
    whatsapp_verify_token: str = Form("kalikadevi9980"),
    whatsapp_seller_phone: str = Form("919980084378"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if whatsapp_token.strip():
        db.set_setting("whatsapp_token", whatsapp_token.strip())
    db.set_setting("whatsapp_phone_id", whatsapp_phone_id.strip())
    db.set_setting("whatsapp_verify_token", whatsapp_verify_token.strip() or "kalikadevi9980")
    db.set_setting("whatsapp_seller_phone", whatsapp_seller_phone.strip() or "919980084378")
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/api/admin/whatsapp-simulate")
def admin_simulate_wa_chat(
    request: Request,
    phone: str = Form("9876543210"),
    message: str = Form("hi"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    reply, seller_notice = whatsapp.handle_incoming_whatsapp_message(phone, "Buyer", message)
    return {"reply": reply, "seller_notice": seller_notice}


@app.post("/api/admin/whatsapp-test")
def admin_test_wa_cloud(
    request: Request,
    to_phone: str = Form("919980084378"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    if not _is_valid_admin_session(kj_admin):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, detail = whatsapp.send_cloud_whatsapp(
        to_phone,
        "Namaste Umesh Pattar 🙏 Kalikadevi Jewelers WhatsApp Cloud API test successful!",
    )
    db.log_whatsapp("WA-TEST", "test", to_phone, "cloud_api", "sent" if ok else "failed", detail)
    return {"ok": ok, "detail": detail}


@app.get("/api/whatsapp/webhook")
def whatsapp_webhook_verify(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
):
    cfg = whatsapp.get_wa_config()
    if hub_mode == "subscribe" and hmac.compare_digest(hub_verify_token, cfg["verify_token"]):
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/api/whatsapp/webhook")
async def whatsapp_webhook_receive(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    app_secret = os.environ.get("WHATSAPP_APP_SECRET", "").strip()
    if app_secret:
        sig_hdr = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_hdr, expected):
            raise HTTPException(status_code=403, detail="Invalid webhook signature")
    body = json.loads(raw_body.decode("utf-8"))
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            val = change.get("value", {})
            contacts = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in val.get("contacts", [])}
            for msg in val.get("messages", []):
                if msg.get("type") == "text":
                    from_ph = msg.get("from", "")
                    text_body = msg.get("text", {}).get("body", "")
                    sender_name = contacts.get(from_ph, "")
                    reply, seller_notice = whatsapp.handle_incoming_whatsapp_message(from_ph, sender_name, text_body)
                    background_tasks.add_task(_dispatch_whatsapp, "WA-BOT", "buyer_chat", from_ph, reply)
                    if seller_notice:
                        background_tasks.add_task(_dispatch_whatsapp, "WA-ORDER", "seller", whatsapp.seller_phone(), seller_notice)
    return {"status": "ok"}


@app.get("/api/products")
def api_products(category: str = "all", metal: str = "all", q: str = "", lang: str = "en"):
    prods = db.list_products(category=category, metal=metal, query=q)
    sp = whatsapp.seller_phone()
    for p in prods:
        p["wa_order_url"] = whatsapp.build_direct_product_order_url(p, "kn" if lang == "kn" else "en", seller_ph=sp)
    return {"products": prods}


@app.post("/api/orders")
def api_create_order(payload: OrderCreateIn, request: Request = None, background_tasks: BackgroundTasks = None):
    if request and not _check_rate_limit(_PUBLIC_HITS, "order:" + _client_ip(request), limit=12, window_sec=300):
        raise HTTPException(status_code=429, detail="Too many orders submitted. Please wait a few minutes.")
    if len(re.sub(r"\D", "", payload.phone)) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid 10-digit mobile number.")
    if not payload.customer_name.strip() or not payload.village_address.strip():
        raise HTTPException(status_code=400, detail="Name, phone number, and village address are required.")
    if payload.payment_mode not in ("pay_at_shop", "advance_booking"):
        raise HTTPException(status_code=400, detail="Invalid payment mode.")
    if payload.delivery_mode not in ("shop_pickup", "local_delivery"):
        raise HTTPException(status_code=400, detail="Invalid delivery mode.")
    try:
        order = db.create_order(
            customer_name=payload.customer_name,
            phone=payload.phone,
            village_address=payload.village_address,
            payment_mode=payload.payment_mode,
            delivery_mode=payload.delivery_mode,
            advance_amount=payload.advance_amount,
            advance_ref=payload.advance_ref,
            items=[i.model_dump() for i in payload.items],
            notes=payload.notes,
        )
        buyer_msg, seller_msg = whatsapp.format_order_messages(order)
        seller_wa_url = whatsapp.build_wa_link(whatsapp.seller_phone(), seller_msg)
        buyer_wa_url = whatsapp.build_wa_link(order["phone"], buyer_msg)

        if background_tasks:
            background_tasks.add_task(_dispatch_whatsapp, order["order_code"], "buyer", order["phone"], buyer_msg)
            background_tasks.add_task(_dispatch_whatsapp, order["order_code"], "seller", whatsapp.seller_phone(), seller_msg)
        else:
            _dispatch_whatsapp(order["order_code"], "buyer", order["phone"], buyer_msg)
            _dispatch_whatsapp(order["order_code"], "seller", whatsapp.seller_phone(), seller_msg)

        return JSONResponse(
            status_code=201,
            content={
                "order": order,
                "whatsapp": {
                    "auto_enabled": whatsapp.is_cloud_api_configured(),
                    "seller_wa_url": seller_wa_url,
                    "buyer_wa_url": buyer_wa_url,
                    "buyer_message": buyer_msg,
                },
            },
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/custom-repairs")
def api_create_custom_repair(payload: CustomRepairIn, request: Request = None, background_tasks: BackgroundTasks = None):
    if request and not _check_rate_limit(_PUBLIC_HITS, "repair:" + _client_ip(request), limit=12, window_sec=300):
        raise HTTPException(status_code=429, detail="Too many requests submitted. Please wait a few minutes.")
    if len(re.sub(r"\D", "", payload.phone)) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid 10-digit mobile number.")
    if payload.request_type not in ("repair", "custom_design"):
        raise HTTPException(status_code=400, detail="Invalid request type.")
    if not payload.customer_name.strip():
        raise HTTPException(status_code=400, detail="Name and phone number are required.")
    req_row = db.create_custom_repair(
        request_type=payload.request_type,
        customer_name=payload.customer_name,
        phone=payload.phone,
        village_address=payload.village_address,
        ornament_type=payload.ornament_type,
        metal=payload.metal,
        approx_weight=payload.approx_weight,
        payment_mode=payload.payment_mode,
        description=payload.description,
    )
    buyer_msg, seller_msg = whatsapp.format_repair_messages(req_row)
    seller_wa_url = whatsapp.build_wa_link(whatsapp.seller_phone(), seller_msg)
    buyer_wa_url = whatsapp.build_wa_link(req_row["phone"], buyer_msg)

    if background_tasks:
        background_tasks.add_task(_dispatch_whatsapp, req_row["request_code"], "buyer", req_row["phone"], buyer_msg)
        background_tasks.add_task(_dispatch_whatsapp, req_row["request_code"], "seller", whatsapp.seller_phone(), seller_msg)
    else:
        _dispatch_whatsapp(req_row["request_code"], "buyer", req_row["phone"], buyer_msg)
        _dispatch_whatsapp(req_row["request_code"], "seller", whatsapp.seller_phone(), seller_msg)

    return JSONResponse(
        status_code=201,
        content={
            "request": req_row,
            "whatsapp": {
                "auto_enabled": whatsapp.is_cloud_api_configured(),
                "seller_wa_url": seller_wa_url,
                "buyer_wa_url": buyer_wa_url,
                "buyer_message": buyer_msg,
            },
        },
    )


@app.get("/api/track")
def api_track(q: str = ""):
    if not q.strip():
        return {"orders": [], "repairs": []}
    return db.track_by_query(q)
