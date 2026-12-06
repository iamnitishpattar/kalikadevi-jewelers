import base64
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

from fastapi import BackgroundTasks, Body, Cookie, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

import db
import infra
import media_utils
import whatsapp
from translations import CATEGORIES, TRANSLATIONS

import mailer
BASE_DIR = Path(__file__).resolve().parent
_LOG = infra.get_logger("kalikadevi.app")
ADMIN_PIN = os.environ.get("KALIKADEVI_ADMIN_PIN", "9980")
if db.IS_POSTGRES and not os.environ.get("KALIKADEVI_ADMIN_PIN"):
    _LOG.warning("Using default fallback ADMIN_PIN in PostgreSQL mode; set KALIKADEVI_ADMIN_PIN env var.")
_ENV_SESSION_SECRET = os.environ.get("KALIKADEVI_SESSION_SECRET", "").strip()
_RUNTIME_SESSION_SECRET = ""
_SECRET_LOCK = threading.Lock()


def _get_session_secret() -> str:
    global _RUNTIME_SESSION_SECRET
    if _ENV_SESSION_SECRET:
        return _ENV_SESSION_SECRET
    if _RUNTIME_SESSION_SECRET:
        return _RUNTIME_SESSION_SECRET
    with _SECRET_LOCK:
        if not _RUNTIME_SESSION_SECRET:
            _RUNTIME_SESSION_SECRET = db.get_or_create_session_secret()
        return _RUNTIME_SESSION_SECRET


ALLOWED_STATUSES = {"pending", "confirmed", "crafting", "ready", "completed", "cancelled"}
_RATE_LOCK = threading.Lock()
_LOGIN_FAILS: dict[str, list[float]] = {}
_PUBLIC_HITS: dict[str, list[float]] = {}
_LAST_RATE_REFRESH = 0.0


def _client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip[:64]
    tc_ip = request.headers.get("true-client-ip", "").strip()
    if tc_ip:
        return tc_ip[:64]
    xff = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if xff:
        # Rightmost entry is appended by the trusted edge proxy (prevents client-side XFF prepend spoofing)
        return xff[-1][:64]
    return (request.client.host if request.client else "unknown")[:64]


def _check_rate_limit(bucket: dict[str, list[float]], key: str, limit: int, window_sec: int) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        # Prevent unbounded memory growth / OOM crash under IP-rotation floods
        if len(bucket) > 1500:
            stale = [k for k, ts_list in bucket.items() if not ts_list or (now - ts_list[-1]) > 900]
            for k in stale:
                del bucket[k]
        hits = [t for t in bucket.get(key, []) if (now - t) < window_sec]
        if len(hits) >= limit:
            bucket[key] = hits
            return False
        hits.append(now)
        bucket[key] = hits
        return True


def _sign_admin_session(actor: str = "Owner (PIN)", role: str = "owner") -> str:
    clean_role = role if role in db.ADMIN_ROLES else "owner"
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    actor_b64 = base64.urlsafe_b64encode((actor or "owner")[:64].encode("utf-8")).decode("ascii").rstrip("=")
    payload = f"{ts}.{nonce}.{clean_role}.{actor_b64}"
    sig = hmac.new(_get_session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _parse_admin_session(cookie_val: Optional[str]) -> Optional[dict]:
    if not cookie_val or len(cookie_val) > 512:
        return None
    parts = cookie_val.split(".")
    if len(parts) == 3:
        ts_str, nonce, sig = parts
        if not ts_str.isdigit():
            return None
        age = time.time() - int(ts_str)
        if age < -60 or age > 60 * 60 * 12:
            return None
        expected = hmac.new(_get_session_secret().encode(), f"{ts_str}.{nonce}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        return {"actor": "Owner (PIN)", "role": "owner"}
    if len(parts) == 5:
        ts_str, nonce, role, actor_b64, sig = parts
        if not ts_str.isdigit() or role not in db.ADMIN_ROLES:
            return None
        age = time.time() - int(ts_str)
        if age < -60 or age > 60 * 60 * 12:
            return None
        payload = f"{ts_str}.{nonce}.{role}.{actor_b64}"
        expected = hmac.new(_get_session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            pad = "=" * ((-len(actor_b64)) % 4)
            actor = base64.urlsafe_b64decode(actor_b64 + pad).decode("utf-8")
        except Exception:
            actor = role
        return {"actor": actor or role, "role": role}
    return None


def _is_valid_admin_session(cookie_val: Optional[str]) -> bool:
    return _parse_admin_session(cookie_val) is not None


def _require_admin(kj_admin: Optional[str], allowed_roles: Optional[set[str]] = None) -> dict:
    sess = _parse_admin_session(kj_admin)
    if not sess:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if allowed_roles and sess["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail="Insufficient permission for this action")
    return sess


def _verify_same_origin(request: Request) -> None:
    """Reject cross-site form/fetch POSTs to state-changing endpoints."""
    sec_fetch = request.headers.get("sec-fetch-site", "").lower().strip()
    if sec_fetch in ("cross-site", "same-site"):
        raise HTTPException(status_code=403, detail="Cross-site request blocked")
    host = request.headers.get("host", "").lower().strip()
    if not host:
        raise HTTPException(status_code=403, detail="Missing host header")
    origin = request.headers.get("origin", "").strip()
    referer = request.headers.get("referer", "").strip()
    if origin:
        if origin.lower() == "null":
            raise HTTPException(status_code=403, detail="Cross-site request blocked")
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
            _LOG.info("Startup warm completed", extra={"extra_data": {"db": "postgresql" if db.IS_POSTGRES else "sqlite"}})
        except Exception as exc:
            _LOG.warning("Startup warm deferred/failed", extra={"extra_data": {"err": str(exc)[:160]}})
    threading.Thread(target=_warm, daemon=True).start()


class SecurityAndSessionMiddleware:
    """Pure ASGI middleware (zero BaseHTTPMiddleware stream overhead / memory leaks)."""

    def __init__(self, app_asgi):
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        t0 = time.monotonic()
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        state = scope.setdefault("state", {})
        if path.startswith("/static/") or path in ("/health", "/sw.js", "/manifest.webmanifest"):
            state["user"] = None
        else:
            req = Request(scope)
            state["user"] = _get_current_user(req)

        proto = ""
        for k_b, v_b in scope.get("headers", []):
            if k_b.lower() == b"x-forwarded-proto":
                proto = v_b.decode("latin1").split(",")[0].strip().lower()
                break
        is_https = proto == "https" or scope.get("scheme") == "https"
        status_holder = [200]

        async def send_wrapped(message):
            if message.get("type") == "http.response.start":
                status_holder[0] = int(message.get("status", 200))
                hdrs = list(message.get("headers", []))
                existing = {k.lower() for k, _ in hdrs}
                defaults = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"geolocation=(), microphone=(), camera=()"),
                    (b"content-security-policy", b"frame-ancestors 'none'; object-src 'none'; base-uri 'self'"),
                ]
                if is_https:
                    defaults.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                if path.startswith("/static/"):
                    defaults.append((b"cache-control", b"public, max-age=604800"))
                elif (
                    path in ("/admin", "/account", "/login", "/signup", "/forgot-password", "/reset-password", "/logout")
                    or path.startswith("/admin/")
                    or path.startswith("/account/")
                    or path.startswith("/api/")
                ):
                    defaults.append((b"cache-control", b"no-store, private"))
                    defaults.append((b"pragma", b"no-cache"))
                for k, v in defaults:
                    if k not in existing:
                        hdrs.append((k, v))
                message = {**message, "headers": hdrs}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapped)
        finally:
            status_code = status_holder[0]
            if (not path.startswith("/static/") and path != "/health") or status_code >= 400:
                ms = round((time.monotonic() - t0) * 1000, 1)
                _LOG.info(
                    "http_request",
                    extra={"extra_data": {"method": method, "path": path, "status": status_code, "ms": ms}},
                )


app.add_middleware(SecurityAndSessionMiddleware)


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and not request.url.path.startswith("/api/") and not request.url.path.startswith("/static/"):
        lang = get_lang(request.cookies.get("kj_lang"))
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "status_code": 404,
                "active_page": "",
            },
            status_code=404,
        )
    return JSONResponse(
        {"detail": exc.detail},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(Exception)
async def _safe_unhandled_exception(request: Request, exc: Exception):
    _LOG.exception("Unhandled server exception", extra={"extra_data": {"path": request.url.path}})
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Temporary server error. Please try again."}, status_code=500)
    return HTMLResponse(
        "<h2>Temporary Error</h2><p>Something went wrong. Please go back and try again.</p><p><a href='/'>Return Home</a></p>",
        status_code=500,
    )


app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["inr"] = format_inr


def is_pwa_mode(request: Request) -> bool:
    q = request.query_params
    if q.get("app") == "0":
        return False
    return q.get("source") == "pwa" or q.get("app") == "1"


templates.env.globals["is_pwa_mode"] = is_pwa_mode


def get_lang(lang_cookie: Optional[str]) -> str:
    return "kn" if lang_cookie == "kn" else "en"


def _are_rates_plausible(
    gold_24k_10g: float,
    gold_22k_10g: float,
    gold_18k_10g: float,
    silver_1kg: float,
    prev_rates: dict | None = None,
) -> bool:
    """Reject malformed, negative, inverted-purity, or >25% outlier bullion readings."""
    try:
        g24, g22, g18, ag = float(gold_24k_10g), float(gold_22k_10g), float(gold_18k_10g), float(silver_1kg)
    except (TypeError, ValueError):
        return False
    if not (30_000 <= g24 <= 500_000 and 20_000 <= ag <= 600_000):
        return False
    if not (0 < g18 < g22 < g24):
        return False
    if prev_rates and not prev_rates.get("is_manual_override"):
        prev_24 = float(prev_rates.get("gold_24k_10g") or 0)
        prev_ag = float(prev_rates.get("silver_1kg") or 0)
        if prev_24 > 0 and abs(g24 - prev_24) / prev_24 > 0.25:
            return False
        if prev_ag > 0 and abs(ag - prev_ag) / prev_ag > 0.25:
            return False
    return True


def fetch_live_market_rates() -> dict:
    """
    Fetch live Karnataka retail bullion rates (24K, 22K, 18K Gold + Silver)
    from GoodReturns Karnataka, falling back to international XAU/XAG + USD/INR
    spot with Indian landed bullion parity if unavailable.
    """
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    prev_rates = db.get_rates()
    try:
        _, g_bytes = infra.http_fetch_with_retry(
            urllib.request.Request("https://www.goodreturns.in/gold-rates/bangalore.html", headers=headers),
            timeout=6,
            attempts=2,
            max_bytes=512_000,
        )
        g_html = g_bytes.decode("utf-8", errors="ignore")
        g_body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", g_html[g_html.find("<body"):]))
        m24 = re.search(r"24K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)
        m22 = re.search(r"22K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)
        m18 = re.search(r"18K\s*(?:&nbsp;)?\s*Gold\s*(?:&nbsp;)?\s*/g\s*(?:&#x20b9;|₹)\s*([0-9,]+)", g_body)

        _, s_bytes = infra.http_fetch_with_retry(
            urllib.request.Request("https://www.goodreturns.in/silver-rates/bangalore.html", headers=headers),
            timeout=6,
            attempts=2,
            max_bytes=512_000,
        )
        s_html = s_bytes.decode("utf-8", errors="ignore")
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
            if not _are_rates_plausible(gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, prev_rates):
                _LOG.warning("Rejected implausible GoodReturns bullion reading", extra={"extra_data": {"g24": gold_24k_10g, "ag": silver_1kg}})
            else:
                return db.update_rates(
                    gold_24k_10g=gold_24k_10g,
                    gold_22k_10g=gold_22k_10g,
                    gold_18k_10g=gold_18k_10g,
                    silver_1kg=silver_1kg,
                    source="Karnataka Live Bullion (Excl. 3% GST)",
                    is_manual_override=0,
                    actor="system",
                    reason="Automated live market bullion feed",
                )
    except Exception as exc:
        _LOG.warning("GoodReturns rate fetch fallback", extra={"extra_data": {"err": str(exc)[:120]}})

    try:
        req_au = urllib.request.Request("https://api.gold-api.com/price/XAU", headers={"User-Agent": "Mozilla/5.0"})
        req_ag = urllib.request.Request("https://api.gold-api.com/price/XAG", headers={"User-Agent": "Mozilla/5.0"})
        req_fx = urllib.request.Request("https://open.er-api.com/v6/latest/USD", headers={"User-Agent": "Mozilla/5.0"})

        _, b1 = infra.http_fetch_with_retry(req_au, timeout=5, attempts=2)
        xau_usd_oz = float(json.loads(b1.decode())["price"])
        _, b2 = infra.http_fetch_with_retry(req_ag, timeout=5, attempts=2)
        xag_usd_oz = float(json.loads(b2.decode())["price"])
        _, b3 = infra.http_fetch_with_retry(req_fx, timeout=5, attempts=2)
        usd_inr = float(json.loads(b3.decode())["rates"]["INR"])

        gold_24k_10g = round((xau_usd_oz / 31.1034768) * usd_inr * 10 * 1.144 / 10) * 10
        gold_22k_10g = round(gold_24k_10g * 0.9166 / 10) * 10
        gold_18k_10g = round(gold_24k_10g * 0.750 / 10) * 10
        silver_1kg = round((xag_usd_oz / 31.1034768) * usd_inr * 1000 * 1.26 / 50) * 50
        if not _are_rates_plausible(gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, prev_rates):
            _LOG.warning("Rejected implausible spot bullion reading", extra={"extra_data": {"g24": gold_24k_10g, "ag": silver_1kg}})
            return prev_rates

        return db.update_rates(
            gold_24k_10g=gold_24k_10g,
            gold_22k_10g=gold_22k_10g,
            gold_18k_10g=gold_18k_10g,
            silver_1kg=silver_1kg,
            source="Live Bullion Spot Parity (INR)",
            is_manual_override=0,
            actor="system",
            reason="Automated live spot parity fallback",
        )
    except Exception as exc:
        _LOG.warning("Spot bullion fallback failed, keeping cached rates", extra={"extra_data": {"err": str(exc)[:120]}})
        return prev_rates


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
    reference_upload_id: str = Field(default="", max_length=64)


class CalculatorPreviewIn(BaseModel):
    metal: str = Field(default="22K Gold", max_length=40)
    weight_grams: float = Field(..., gt=0, le=5000)
    wastage_pct: float = Field(default=0.0, ge=0, le=50)
    making_mode: str = Field(default="per_gram", max_length=20)
    making_value: float = Field(default=0.0, ge=0, le=500000)
    include_gst: bool = True


class QuotationCreateIn(CalculatorPreviewIn):
    notes: str = Field(default="", max_length=500)
    reference_upload_id: str = Field(default="", max_length=64)


class WishlistToggleIn(BaseModel):
    product_id: int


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
    current_user = getattr(request.state, "user", None)
    is_logged_in = bool(current_user)
    wishlist_ids = db.list_wishlist_product_ids(int(current_user["id"])) if current_user else []
    sp = whatsapp.seller_phone()
    for p in products:
        p["wa_order_url"] = (
            whatsapp.build_direct_product_order_url(p, lang, seller_ph=sp)
            if is_logged_in
            else "/login?next=/#order-catalog"
        )
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "rates": rates,
            "products": products,
            "wishlist_ids": wishlist_ids,
            "seller_wa_chat": whatsapp.build_wa_link(
                sp,
                "ನಮಸ್ಕಾರ ಉಮೇಶ್ ಪತ್ತಾರ್, ನನಗೆ ಆಭರಣ ಆರ್ಡರ್ ಮಾಡಬೇಕು" if lang == "kn" else "Namaste Umesh Pattar, I want to order jewellery on WhatsApp",
            ),
            "active_page": "home",
        },
    )


@app.get("/product/{slug}", response_class=HTMLResponse)
def product_detail_page(request: Request, slug: str, kj_lang: Optional[str] = Cookie(default=None)):
    lang = get_lang(kj_lang)
    rates = db.get_rates()
    product = db.get_product_by_slug(slug, rates=rates)
    if not product:
        raise HTTPException(status_code=404, detail="Ornament not found")
    current_user = getattr(request.state, "user", None)
    is_logged_in = bool(current_user)
    wishlist_ids = db.list_wishlist_product_ids(int(current_user["id"])) if current_user else []
    sp = whatsapp.seller_phone()
    product["wa_order_url"] = (
        whatsapp.build_direct_product_order_url(product, lang, seller_ph=sp)
        if is_logged_in
        else f"/login?next=/product/{urllib.parse.quote(slug)}"
    )
    name = product["name_kn"] if lang == "kn" else product["name_en"]
    desc = product["desc_kn"] if lang == "kn" else product["desc_en"]
    return templates.TemplateResponse(
        request,
        "product.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "rates": rates,
            "product": product,
            "wishlist_ids": wishlist_ids,
            "page_title": f"{name} | {TRANSLATIONS[lang]['brand']}",
            "page_description": desc,
            "og_image": f"https://kalikadevigold.dpdns.org{product['image_url']}",
            "canonical_url": f"https://kalikadevigold.dpdns.org/product/{urllib.parse.quote(product['slug'])}",
            "active_page": "product",
        },
    )


@app.get("/policies", response_class=HTMLResponse)
def policies_page(request: Request, kj_lang: Optional[str] = Cookie(default=None)):
    lang = get_lang(kj_lang)
    return templates.TemplateResponse(
        request,
        "policies.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "canonical_url": "https://kalikadevigold.dpdns.org/policies",
            "active_page": "policies",
        },
    )


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /account\n"
        "Disallow: /login\n"
        "Disallow: /signup\n"
        "Disallow: /forgot-password\n"
        "Disallow: /reset-password\n"
        "Disallow: /api/\n"
        "Sitemap: https://kalikadevigold.dpdns.org/sitemap.xml\n"
    )


@app.get("/sitemap.xml")
def sitemap_xml():
    import html as _html

    base = "https://kalikadevigold.dpdns.org"
    urls = [f"{base}/", f"{base}/policies", f"{base}/track"]
    for p in db.list_products():
        urls.append(f"{base}/product/{urllib.parse.quote(p['slug'])}")
    entries = "".join(f"<url><loc>{_html.escape(u)}</loc></url>" for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    return Response(content=xml, media_type="application/xml; charset=utf-8")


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
    if ref_code != "WA-TEST":
        dedupe_key = f"wa_send:{ref_code}:{role}:{whatsapp.normalize_indian_phone(phone)}:{hashlib.sha256(text.encode()).hexdigest()[:12]}"
        if not infra.claim_idempotency_key(dedupe_key, ttl_sec=60.0):
            _LOG.info("Skipped duplicate WhatsApp dispatch", extra={"extra_data": {"ref": ref_code, "role": role}})
            return
    if whatsapp.is_cloud_api_configured():
        ok, detail = whatsapp.send_cloud_whatsapp(phone, text)
        db.log_whatsapp(ref_code, role, phone, "cloud_api", "sent" if ok else "failed", detail)
    else:
        db.log_whatsapp(ref_code, role, phone, "1_tap_link", "ready", "Click-to-WhatsApp link generated")


@app.get("/admin", response_class=HTMLResponse)
def admin_page(
    request: Request,
    order_q: str = "",
    order_status: str = "all",
    repair_q: str = "",
    repair_status: str = "all",
    quote_q: str = "",
    quote_status: str = "all",
    show_archived: str = "0",
    msg: str = "",
    err: str = "",
    kj_lang: Optional[str] = Cookie(default=None),
    kj_admin: Optional[str] = Cookie(default=None),
):
    lang = get_lang(kj_lang)
    admin_sess = _parse_admin_session(kj_admin)
    authed = admin_sess is not None
    orders = []
    repairs = []
    quotations = []
    products = []
    wa_logs = []
    email_logs = []
    registered_users = []
    rate_history = []
    audit_logs = []
    status_history = []
    owner_totp_enabled = db.get_setting("owner_totp_enabled") == "1"
    pending_totp_secret = ""
    pending_totp_uri = ""
    if authed:
        orders = db.list_admin_orders(q=order_q, status=order_status)
        for o in orders:
            o["items"] = json.loads(o["items_json"])
            o_msg = whatsapp.format_status_update_message(o["order_code"], o["customer_name"], o["status"], lang)
            o["wa_buyer_url"] = whatsapp.build_wa_link(o["phone"], o_msg)
        repairs = db.list_admin_repairs(q=repair_q, status=repair_status)
        for r in repairs:
            r_msg = whatsapp.format_status_update_message(r["request_code"], r["customer_name"], r["status"], lang)
            r["wa_buyer_url"] = whatsapp.build_wa_link(r["phone"], r_msg)
        quotations = db.list_admin_quotations(q=quote_q, status=quote_status)
        products = db.list_products(include_archived=True)
        if show_archived != "1":
            products = [p for p in products if not p.get("is_archived")]
        wa_logs = db.list_whatsapp_logs(25)
        email_logs = db.list_email_logs(20)
        registered_users = db.list_users_admin(40)
        rate_history = db.list_rate_history(20)
        audit_logs = db.list_audit_logs(40)
        status_history = db.list_status_history(60)
        if admin_sess["role"] == "owner" and not owner_totp_enabled:
            pending_totp_secret = db.get_setting("owner_totp_pending", "")
            if pending_totp_secret:
                pending_totp_uri = (
                    f"otpauth://totp/KalikadeviGold:Owner?secret={pending_totp_secret}&issuer=KalikadeviGold"
                )
    wa_cfg = whatsapp.get_wa_config()
    safe_wa_cfg = {
        "has_token": bool(wa_cfg["token"]),
        "phone_id": wa_cfg["phone_id"],
        "verify_token": wa_cfg["verify_token"],
        "seller_phone": wa_cfg["seller_phone"],
    }
    raw_email_cfg = mailer.get_email_config()
    raw_ekey = raw_email_cfg.get("api_key", "")
    safe_email_cfg = {
        "provider": raw_email_cfg.get("provider", "brevo"),
        "from_email": raw_email_cfg.get("from_email", ""),
        "api_key_masked": ("••••••••" + raw_ekey[-4:]) if len(raw_ekey) > 6 else ("••••••" if raw_ekey else ""),
    }

    flash_msgs = {
        "rates_updated": "Gold & silver rates saved and logged to Rate History.",
        "product_added": "New ornament added to catalogue.",
        "product_updated": "Ornament details saved.",
        "product_archived": "Ornament archive state updated.",
        "status_updated": "Order / repair status updated.",
        "role_updated": "Staff role permissions updated.",
        "totp_pending": "Authenticator key generated — enter a 6-digit code below to activate 2FA.",
        "totp_enabled": "Owner 2FA Authenticator enabled.",
        "totp_disabled": "Owner 2FA disabled.",
        "quote_sent": "Confirmed shop quote sent to buyer account.",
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
            "admin_session": admin_sess or {"actor": "", "role": ""},
            "error": err or None,
            "flash_msg": flash_msgs.get(msg),
            "orders": orders,
            "repairs": repairs,
            "quotations": quotations,
            "products": products,
            "order_q": order_q,
            "order_status": order_status,
            "repair_q": repair_q,
            "repair_status": repair_status,
            "quote_q": quote_q,
            "quote_status": quote_status,
            "show_archived": show_archived,
            "allowed_transitions": db.ALLOWED_TRANSITIONS,
            "rate_history": rate_history,
            "audit_logs": audit_logs,
            "status_history": status_history,
            "owner_totp_enabled": owner_totp_enabled,
            "pending_totp_secret": pending_totp_secret,
            "pending_totp_uri": pending_totp_uri,
            "wa_configured": whatsapp.is_cloud_api_configured(),
            "wa_cfg": safe_wa_cfg,
            "wa_logs": wa_logs,
            "email_configured": mailer.is_email_configured(),
            "email_cfg": safe_email_cfg,
            "email_logs": email_logs,
            "registered_users": registered_users,
            "active_page": "admin",
        },
    )


def _render_admin_login_error(request: Request, lang: str, err_msg: str):
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "rates": db.get_rates(),
            "authed": False,
            "admin_session": {"actor": "", "role": ""},
            "error": err_msg,
            "owner_totp_enabled": db.get_setting("owner_totp_enabled") == "1",
            "orders": [],
            "repairs": [],
            "products": [],
            "active_page": "admin",
        },
        status_code=401,
    )


@app.post("/admin/login")
def admin_login(
    request: Request,
    pin: str = Form(""),
    identifier: str = Form(""),
    password: str = Form(""),
    totp_code: str = Form(""),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = get_lang(kj_lang)
    ip = _client_ip(request)
    if not _check_rate_limit(_LOGIN_FAILS, ip, limit=5, window_sec=600):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in 10 minutes.")

    clean_id = (identifier or "").strip()
    actor = ""
    role = ""
    if clean_id:
        user = db.authenticate_user(clean_id, password)
        if not user or user.get("role") not in db.ADMIN_ROLES:
            _LOG.warning("Invalid staff admin login", extra={"extra_data": {"ip": ip, "id": clean_id[:40]}})
            db.log_audit(clean_id[:60], "unknown", "admin_login_failed", "staff_auth", ip_address=ip)
            return _render_admin_login_error(request, lang, "Invalid staff credentials or missing admin role")
        totp_on, totp_sec = db.get_user_totp_secret(int(user["id"]))
        if totp_on and not db.verify_totp(totp_sec, totp_code):
            db.log_audit(user["phone"], user["role"], "admin_totp_failed", "staff_auth", ip_address=ip)
            return _render_admin_login_error(request, lang, "Invalid 6-digit Authenticator code")
        actor = f"{user['full_name']} ({user['phone']})"
        role = user["role"]
    else:
        if not pin.strip() or not hmac.compare_digest(pin.strip(), ADMIN_PIN):
            _LOG.warning("Invalid admin PIN attempt", extra={"extra_data": {"ip": ip}})
            db.log_audit("pin_attempt", "unknown", "admin_login_failed", "owner_pin", ip_address=ip)
            return _render_admin_login_error(request, lang, "Invalid Owner PIN")
        if db.get_setting("owner_totp_enabled") == "1":
            owner_sec = db.get_setting("owner_totp_secret", "")
            if not db.verify_totp(owner_sec, totp_code):
                db.log_audit("Owner (PIN)", "owner", "admin_totp_failed", "owner_pin", ip_address=ip)
                return _render_admin_login_error(request, lang, "Enter valid 6-digit Authenticator 2FA code")
        actor = "Owner (PIN)"
        role = "owner"

    with _RATE_LOCK:
        _LOGIN_FAILS.pop(ip, None)
    db.log_audit(actor, role, "admin_login", "session", ip_address=ip)
    resp = RedirectResponse(url="/admin", status_code=303)
    resp.set_cookie(
        "kj_admin",
        _sign_admin_session(actor=actor, role=role),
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


@app.post("/admin/backup.json")
def admin_download_backup(request: Request, kj_admin: Optional[str] = Cookie(default=None)):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner"})
    backup = db.export_backup_data()
    db.log_audit(sess["actor"], sess["role"], "backup_export", "kalikadevi-backup", ip_address=_client_ip(request))
    _LOG.info("Admin JSON backup exported")
    filename = f"kalikadevi-backup-{time.strftime('%Y%m%d')}.json"
    return Response(
        content=json.dumps(backup, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/admin/rates")
def admin_save_rates(
    request: Request,
    gold_24k_10g: float = Form(...),
    gold_22k_10g: float = Form(...),
    gold_18k_10g: float = Form(...),
    silver_1kg: float = Form(...),
    source: str = Form(...),
    override_reason: str = Form(""),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner"})
    clean_reason = (override_reason or "").strip()
    if len(clean_reason) < 3:
        raise HTTPException(status_code=400, detail="Rate override reason must be at least 3 characters")
    if min(gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg) <= 0:
        raise HTTPException(status_code=400, detail="Rates must be positive numbers")
    db.update_rates(
        gold_24k_10g,
        gold_22k_10g,
        gold_18k_10g,
        silver_1kg,
        source.strip()[:120],
        1,
        actor=sess["actor"],
        reason=clean_reason[:240],
    )
    db.log_audit(
        sess["actor"],
        sess["role"],
        "rates_override",
        "rates",
        meta={"g24": gold_24k_10g, "g22": gold_22k_10g, "silver": silver_1kg, "reason": clean_reason[:120]},
        ip_address=_client_ip(request),
    )
    return RedirectResponse(url="/admin?msg=rates_updated", status_code=303)


def _validate_product_fields(
    category: str,
    metal: str,
    name_en: str,
    name_kn: str,
    weight_grams: float,
    making_charge: float,
    image_url: str,
    desc_en: str,
    desc_kn: str,
    stock_status: str,
    net_weight_grams: str,
    huid_code: str,
) -> dict:
    clean_stock = stock_status.strip() if stock_status.strip() in db.ALLOWED_STOCK_STATUSES else "in_stock"
    net_wt = None
    if (net_weight_grams or "").strip():
        try:
            parsed_net = float(net_weight_grams.strip())
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid net weight")
        if parsed_net <= 0 or parsed_net > weight_grams:
            raise HTTPException(status_code=400, detail="Net weight must be > 0 and <= gross weight")
        net_wt = parsed_net
    if weight_grams <= 0 or making_charge < 0 or not (
        image_url.startswith("/static/images/") or image_url.startswith("/api/uploads/")
    ):
        raise HTTPException(status_code=400, detail="Invalid ornament fields")
    return {
        "category": category.strip()[:40],
        "metal": metal.strip()[:40],
        "name_en": name_en.strip()[:120],
        "name_kn": name_kn.strip()[:120],
        "desc_en": desc_en.strip()[:400],
        "desc_kn": desc_kn.strip()[:400],
        "weight_grams": weight_grams,
        "making_charge": making_charge,
        "image_url": image_url.strip()[:200],
        "stock_status": clean_stock,
        "in_stock": 0 if clean_stock == "out_of_stock" else 1,
        "net_weight_grams": net_wt,
        "huid_code": (huid_code or "").strip().upper()[:20],
    }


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
    stock_status: str = Form("in_stock"),
    net_weight_grams: str = Form(""),
    huid_code: str = Form(""),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner", "manager"})
    fields = _validate_product_fields(
        category, metal, name_en, name_kn, weight_grams, making_charge,
        image_url, desc_en, desc_kn, stock_status, net_weight_grams, huid_code,
    )
    slug = f"{fields['category']}-{re.sub(r'[^a-z0-9-]+', '', fields['name_en'].lower().replace(' ', '-'))}-{int(time.time())}"
    now_ts = db.now_str()
    conn = db.get_conn()
    try:
        conn.execute(
            """
            INSERT INTO products (
                slug, category, metal, name_en, name_kn, desc_en, desc_kn,
                weight_grams, making_charge, image_url, in_stock, featured,
                stock_status, net_weight_grams, huid_code, is_archived, updated_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 0, ?, ?)
            """,
            (
                slug,
                fields["category"],
                fields["metal"],
                fields["name_en"],
                fields["name_kn"],
                fields["desc_en"],
                fields["desc_kn"],
                fields["weight_grams"],
                fields["making_charge"],
                fields["image_url"],
                fields["in_stock"],
                fields["stock_status"],
                fields["net_weight_grams"],
                fields["huid_code"],
                now_ts,
                now_ts,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    db.invalidate_cache()
    db.log_audit(sess["actor"], sess["role"], "product_add", slug, meta={"stock": fields["stock_status"]}, ip_address=_client_ip(request))
    return RedirectResponse(url="/admin?msg=product_added#catalog-manager", status_code=303)


@app.post("/admin/products/{product_id}/edit")
def admin_edit_product(
    request: Request,
    product_id: int,
    category: str = Form(...),
    metal: str = Form(...),
    name_en: str = Form(...),
    name_kn: str = Form(...),
    weight_grams: float = Form(...),
    making_charge: float = Form(...),
    image_url: str = Form(...),
    desc_en: str = Form(...),
    desc_kn: str = Form(...),
    stock_status: str = Form("in_stock"),
    net_weight_grams: str = Form(""),
    huid_code: str = Form(""),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner", "manager"})
    fields = _validate_product_fields(
        category, metal, name_en, name_kn, weight_grams, making_charge,
        image_url, desc_en, desc_kn, stock_status, net_weight_grams, huid_code,
    )
    updated = db.update_product(
        product_id,
        category=fields["category"],
        metal=fields["metal"],
        name_en=fields["name_en"],
        name_kn=fields["name_kn"],
        desc_en=fields["desc_en"],
        desc_kn=fields["desc_kn"],
        weight_grams=fields["weight_grams"],
        making_charge=fields["making_charge"],
        image_url=fields["image_url"],
        stock_status=fields["stock_status"],
        net_weight_grams=fields["net_weight_grams"],
        huid_code=fields["huid_code"],
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Ornament not found")
    db.log_audit(
        sess["actor"],
        sess["role"],
        "product_edit",
        updated["slug"],
        meta={"stock": fields["stock_status"], "wt": fields["weight_grams"]},
        ip_address=_client_ip(request),
    )
    return RedirectResponse(url="/admin?msg=product_updated#catalog-manager", status_code=303)


@app.post("/admin/products/{product_id}/archive")
def admin_archive_product(
    request: Request,
    product_id: int,
    archived: int = Form(1),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner", "manager"})
    updated = db.set_product_archived(product_id, bool(archived))
    if not updated:
        raise HTTPException(status_code=404, detail="Ornament not found")
    action = "product_archive" if archived else "product_restore"
    db.log_audit(sess["actor"], sess["role"], action, updated["slug"], ip_address=_client_ip(request))
    return RedirectResponse(url="/admin?msg=product_archived#catalog-manager", status_code=303)


def _handle_lifecycle_status_update(
    request: Request,
    record_id: int,
    status: str,
    status_note: str,
    internal_notes: Optional[str],
    kj_admin: Optional[str],
    background_tasks: BackgroundTasks,
    *,
    kind: str,
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner", "manager", "staff"})
    if status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    updater = db.update_order_status_guarded if kind == "order" else db.update_repair_status_guarded
    code_key = "order_code" if kind == "order" else "request_code"
    ok, row, err = updater(
        record_id,
        status,
        actor=sess["actor"],
        note=status_note,
        internal_notes=internal_notes,
    )
    if not ok:
        raise HTTPException(status_code=404 if err == "Record not found" else 400, detail=err)
    code = row[code_key]
    db.log_audit(
        sess["actor"],
        sess["role"],
        f"{kind}_status_update",
        code,
        meta={"status": status, "note": (status_note or "")[:80]},
        ip_address=_client_ip(request),
    )
    if row.get("_status_changed") and whatsapp.is_cloud_api_configured():
        msg = whatsapp.format_status_update_message(code, row["customer_name"], status, "en")
        if background_tasks:
            background_tasks.add_task(_dispatch_whatsapp, code, "buyer_status", row["phone"], msg)
        else:
            _dispatch_whatsapp(code, "buyer_status", row["phone"], msg)
    return RedirectResponse(url="/admin?msg=status_updated", status_code=303)


@app.post("/admin/orders/{order_id}/status")
def admin_update_order_status(
    request: Request,
    order_id: int,
    background_tasks: BackgroundTasks = None,
    status: str = Form(...),
    status_note: str = Form(""),
    internal_notes: Optional[str] = Form(None),
    kj_admin: Optional[str] = Cookie(default=None),
):
    return _handle_lifecycle_status_update(
        request, order_id, status, status_note, internal_notes, kj_admin, background_tasks, kind="order"
    )


@app.post("/admin/repairs/{req_id}/status")
def admin_update_repair_status(
    request: Request,
    req_id: int,
    background_tasks: BackgroundTasks = None,
    status: str = Form(...),
    status_note: str = Form(""),
    internal_notes: Optional[str] = Form(None),
    kj_admin: Optional[str] = Cookie(default=None),
):
    return _handle_lifecycle_status_update(
        request, req_id, status, status_note, internal_notes, kj_admin, background_tasks, kind="repair"
    )


@app.post("/admin/users/role")
def admin_set_user_role(
    request: Request,
    identifier: str = Form(...),
    role: str = Form(...),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner"})
    ok, user, err = db.set_user_role_by_identifier(identifier, role)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    db.log_audit(
        sess["actor"],
        sess["role"],
        "user_role_update",
        user["phone"],
        meta={"role": user["role"]},
        ip_address=_client_ip(request),
    )
    return RedirectResponse(url="/admin?msg=role_updated#staff-security-box", status_code=303)


@app.post("/admin/security/totp")
def admin_manage_totp(
    request: Request,
    action: str = Form(...),
    totp_code: str = Form(""),
    confirm_pin: str = Form(""),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner"})
    ip = _client_ip(request)
    if action == "start":
        sec = db.generate_totp_secret()
        db.set_setting("owner_totp_pending", sec)
        db.log_audit(sess["actor"], sess["role"], "totp_setup_started", "owner_2fa", ip_address=ip)
        return RedirectResponse(url="/admin?msg=totp_pending#staff-security-box", status_code=303)
    if action == "confirm":
        pending = db.get_setting("owner_totp_pending", "")
        if not pending or not db.verify_totp(pending, totp_code):
            raise HTTPException(status_code=400, detail="Invalid 6-digit Authenticator code")
        db.set_setting("owner_totp_secret", pending)
        db.set_setting("owner_totp_enabled", "1")
        db.set_setting("owner_totp_pending", "")
        db.log_audit(sess["actor"], sess["role"], "totp_enabled", "owner_2fa", ip_address=ip)
        return RedirectResponse(url="/admin?msg=totp_enabled#staff-security-box", status_code=303)
    if action == "disable":
        if not hmac.compare_digest(confirm_pin.strip(), ADMIN_PIN):
            raise HTTPException(status_code=403, detail="Current Owner PIN required to disable 2FA")
        db.set_setting("owner_totp_enabled", "0")
        db.set_setting("owner_totp_secret", "")
        db.set_setting("owner_totp_pending", "")
        db.log_audit(sess["actor"], sess["role"], "totp_disabled", "owner_2fa", ip_address=ip)
        return RedirectResponse(url="/admin?msg=totp_disabled#staff-security-box", status_code=303)
    raise HTTPException(status_code=400, detail="Invalid 2FA action")


@app.get("/manifest.webmanifest")
def pwa_manifest(request: Request):
    is_kn = request.cookies.get("kj_lang", "en") == "kn"
    name = "ಕಾಳಿಕಾದೇವಿ ಚಿನ್ನ" if is_kn else "Kalikadevi Gold"
    desc = (
        "ಕೊಕಟನೂರಿನ ನಂಬಿಕಸ್ತ 24K/22K ಚಿನ್ನ, ಬೆಳ್ಳಿ, ಕಸ್ಟಮ್ ಆಭರಣ ಮತ್ತು ದುರಸ್ತಿ ಸೇವೆ"
        if is_kn
        else "Kokatnur's trusted 24K/22K gold, silver, custom ornaments & jewellery repair by Umesh Pattar"
    )
    manifest = {
        "id": "/?source=pwa",
        "name": name,
        "short_name": name,
        "description": desc,
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "portrait",
        "background_color": "#121212",
        "theme_color": "#121212",
        "lang": "kn-IN" if is_kn else "en-IN",
        "categories": ["shopping", "lifestyle"],
        "shortcuts": [
            {
                "name": "ಚಿನ್ನ ಬೆಲೆ ಕ್ಯಾಲ್ಕುಲೇಟರ್" if is_kn else "Gold Calculator",
                "short_name": "ಕ್ಯಾಲ್ಕುಲೇಟರ್" if is_kn else "Calculator",
                "url": "/?source=pwa&app_tab=calc",
                "icons": [{"src": "/static/images/app-icon-192.png", "sizes": "192x192", "type": "image/png"}],
            },
            {
                "name": "ಕಸ್ಟಮ್ / ರಿಪೇರಿ ಬುಕ್" if is_kn else "Custom & Repair",
                "short_name": "ಕಸ್ಟಮ್" if is_kn else "Repair",
                "url": "/?source=pwa&app_tab=repair",
                "icons": [{"src": "/static/images/app-icon-192.png", "sizes": "192x192", "type": "image/png"}],
            },
            {
                "name": "ಆರ್ಡರ್ ಟ್ರ್ಯಾಕ್" if is_kn else "Track Order",
                "short_name": "ಟ್ರ್ಯಾಕ್" if is_kn else "Track",
                "url": "/track?source=pwa",
                "icons": [{"src": "/static/images/app-icon-192.png", "sizes": "192x192", "type": "image/png"}],
            },
            {
                "name": "ನನ್ನ ಇಷ್ಟಪಟ್ಟಿ" if is_kn else "My Wishlist",
                "short_name": "ಇಷ್ಟಪಟ್ಟಿ" if is_kn else "Wishlist",
                "url": "/account?source=pwa#my-wishlist",
                "icons": [{"src": "/static/images/app-icon-192.png", "sizes": "192x192", "type": "image/png"}],
            },
        ],
        "icons": [
            {
                "src": "/static/images/app-icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/images/app-icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/images/app-icon-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    return Response(
        content=json.dumps(manifest, ensure_ascii=False),
        media_type="application/manifest+json; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Vary": "Cookie"},
    )


@app.get("/sw.js")
def pwa_service_worker():
    return FileResponse(
        path=BASE_DIR / "static" / "sw.js",
        media_type="application/javascript; charset=utf-8",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache",
        },
    )


@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    t0 = time.monotonic()
    engine = "postgresql" if db.IS_POSTGRES else "sqlite"
    try:
        conn = db.get_conn()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return {
            "status": "ok",
            "database": engine,
            "db_ms": round((time.monotonic() - t0) * 1000, 1),
        }
    except Exception as exc:
        _LOG.error("Health check DB failure", extra={"extra_data": {"err": str(exc)[:160]}})
        return JSONResponse({"status": "degraded", "database": engine}, status_code=503)


# --- JSON REST APIs ---
@app.get("/api/rates")
def api_rates():
    return {"rates": db.get_rates()}


@app.post("/api/rates/refresh")
def api_rates_refresh(request: Request, kj_admin: Optional[str] = Cookie(default=None)):
    _verify_same_origin(request)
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
    _require_admin(kj_admin, {"owner"})
    if whatsapp_token.strip():
        db.set_setting("whatsapp_token", whatsapp_token.strip()[:400])
    db.set_setting("whatsapp_phone_id", whatsapp_phone_id.strip()[:40])
    db.set_setting("whatsapp_verify_token", (whatsapp_verify_token.strip() or "kalikadevi9980")[:80])
    db.set_setting("whatsapp_seller_phone", (whatsapp_seller_phone.strip() or "919980084378")[:30])
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/api/admin/whatsapp-simulate")
def admin_simulate_wa_chat(
    request: Request,
    phone: str = Form("9876543210"),
    message: str = Form("hi"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    _require_admin(kj_admin, {"owner", "manager", "staff"})
    reply, seller_notice = whatsapp.handle_incoming_whatsapp_message(phone, "Buyer", message)
    return {"reply": reply, "seller_notice": seller_notice}


@app.post("/api/admin/whatsapp-test")
def admin_test_wa_cloud(
    request: Request,
    to_phone: str = Form("919980084378"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    _require_admin(kj_admin, {"owner"})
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
    if not _check_rate_limit(_PUBLIC_HITS, "wa_wh:" + _client_ip(request), limit=60, window_sec=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded")
    raw_body = await request.body()
    if len(raw_body) > 256_000:
        raise HTTPException(status_code=413, detail="Payload too large")
    app_secret = os.environ.get("WHATSAPP_APP_SECRET", "").strip()
    if app_secret:
        sig_hdr = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_hdr, expected):
            raise HTTPException(status_code=403, detail="Invalid webhook signature")
    try:
        body = json.loads(raw_body.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("JSON root must be an object")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid webhook JSON payload")
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            val = change.get("value", {})
            contacts = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in val.get("contacts", [])}
            for msg in val.get("messages", []):
                if msg.get("type") == "text":
                    wamid = str(msg.get("id", "")).strip()[:120]
                    if wamid and not infra.claim_idempotency_key(f"wa_wh:{wamid}", ttl_sec=600.0):
                        _LOG.info("Duplicate WhatsApp webhook skipped", extra={"extra_data": {"wamid": wamid}})
                        continue
                    from_ph = str(msg.get("from", ""))[:30]
                    text_body = str(msg.get("text", {}).get("body", ""))[:1000]
                    sender_name = str(contacts.get(from_ph, ""))[:80]
                    try:
                        reply, seller_notice = whatsapp.handle_incoming_whatsapp_message(from_ph, sender_name, text_body)
                        background_tasks.add_task(_dispatch_whatsapp, "WA-BOT", "buyer_chat", from_ph, reply)
                        if seller_notice:
                            background_tasks.add_task(_dispatch_whatsapp, "WA-ORDER", "seller", whatsapp.seller_phone(), seller_notice)
                    except Exception:
                        pass
    return {"status": "ok"}


@app.get("/api/products")
def api_products(
    request: Request,
    category: str = "all",
    metal: str = "all",
    q: str = "",
    stock_status: str = "all",
    sort: str = "featured",
    lang: str = "en",
):
    clean_sort = sort if sort in ("featured", "price_asc", "price_desc", "newest") else "featured"
    prods = db.list_products(
        category=(category or "all")[:40],
        metal=(metal or "all")[:40],
        query=(q or "")[:100],
        stock_status=(stock_status or "all")[:30],
        sort=clean_sort,
    )
    is_logged_in = bool(getattr(request.state, "user", None))
    current_user = getattr(request.state, "user", None)
    wish_ids = set(db.list_wishlist_product_ids(int(current_user["id"]))) if current_user else set()
    sp = whatsapp.seller_phone()
    for p in prods:
        p["in_wishlist"] = p["id"] in wish_ids
        p["wa_order_url"] = (
            whatsapp.build_direct_product_order_url(p, "kn" if lang == "kn" else "en", seller_ph=sp)
            if is_logged_in
            else f"/login?next=/product/{urllib.parse.quote(p['slug'])}"
        )
    return {"products": prods, "is_logged_in": is_logged_in, "wishlist_ids": list(wish_ids)}


@app.post("/api/orders")
def api_create_order(payload: OrderCreateIn, request: Request, background_tasks: BackgroundTasks = None):
    _verify_same_origin(request)
    current_user = getattr(request.state, "user", None)
    if not current_user:
        raise HTTPException(status_code=401, detail="Please login or create a free account before placing an order.")
    if not _check_rate_limit(_PUBLIC_HITS, "order:" + _client_ip(request), limit=8, window_sec=300):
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


def _validate_reference_upload(upload_id: str, user_id: int) -> str:
    clean_id = (upload_id or "").strip()[:64]
    if not clean_id:
        return ""
    up = db.get_upload(clean_id)
    if not up or up.get("owner_user_id") != user_id:
        raise HTTPException(status_code=400, detail="Invalid or unauthorized reference photo")
    return clean_id


@app.post("/api/uploads")
async def api_upload_image(
    request: Request,
    file: UploadFile = File(...),
    purpose: str = Form("reference"),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    clean_purpose = "product" if purpose == "product" else "reference"
    owner_user_id = None
    if clean_purpose == "product":
        sess = _require_admin(kj_admin, {"owner", "manager"})
        rate_key = f"up_adm:{sess['actor']}"
    else:
        current_user = getattr(request.state, "user", None)
        if not current_user and not _is_valid_admin_session(kj_admin):
            raise HTTPException(status_code=401, detail="Please login before uploading reference photos.")
        owner_user_id = int(current_user["id"]) if current_user else None
        rate_key = f"up_usr:{owner_user_id or _client_ip(request)}"

    if not _check_rate_limit(_PUBLIC_HITS, rate_key, limit=20, window_sec=3600):
        raise HTTPException(status_code=429, detail="Upload limit reached. Try again later.")

    raw = await file.read(media_utils.MAX_UPLOAD_BYTES + 1)
    try:
        clean_bytes, mime_type, width, height = media_utils.sanitize_and_reencode_image(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    saved = db.save_upload(clean_purpose, owner_user_id, mime_type, clean_bytes)
    saved.update({"width": width, "height": height})
    return JSONResponse(status_code=201, content=saved)


@app.get("/api/uploads/{public_id}")
def api_get_upload(public_id: str, request: Request, kj_admin: Optional[str] = Cookie(default=None)):
    up = db.get_upload(public_id)
    if not up:
        raise HTTPException(status_code=404, detail="Image not found")
    if up["purpose"] != "product":
        is_admin = _is_valid_admin_session(kj_admin)
        current_user = getattr(request.state, "user", None)
        is_owner = bool(current_user and up.get("owner_user_id") and int(current_user["id"]) == int(up["owner_user_id"]))
        if not (is_admin or is_owner):
            raise HTTPException(status_code=403, detail="Private reference image access restricted")
        cache_hdr = "private, no-store"
    else:
        cache_hdr = "public, max-age=86400"
    raw = base64.b64decode(up["data_b64"])
    return Response(
        content=raw,
        media_type=up["mime_type"],
        headers={"Cache-Control": cache_hdr, "X-Content-Type-Options": "nosniff"},
    )


@app.post("/api/calculator/preview")
def api_calculator_preview(payload: CalculatorPreviewIn):
    try:
        calc = db.calculate_quote_estimate(
            payload.metal,
            payload.weight_grams,
            wastage_pct=payload.wastage_pct,
            making_mode=payload.making_mode,
            making_value=payload.making_value,
            include_gst=payload.include_gst,
        )
        return {"estimate": calc, "disclaimer": TRANSLATIONS["en"]["estimate_disclaimer"]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/quotations")
def api_create_quotation(payload: QuotationCreateIn, request: Request):
    _verify_same_origin(request)
    current_user = getattr(request.state, "user", None)
    if not current_user:
        raise HTTPException(status_code=401, detail="Please login or create a free account before requesting a shop quote.")
    if not _check_rate_limit(_PUBLIC_HITS, "quote:" + str(current_user["id"]), limit=10, window_sec=300):
        raise HTTPException(status_code=429, detail="Too many quotation requests. Please wait a few minutes.")
    ref_upload_id = _validate_reference_upload(payload.reference_upload_id, int(current_user["id"]))
    try:
        quote = db.create_quotation(
            user_id=int(current_user["id"]),
            customer_name=current_user["full_name"],
            phone=current_user["phone"],
            metal=payload.metal,
            weight_grams=payload.weight_grams,
            wastage_pct=payload.wastage_pct,
            making_mode=payload.making_mode,
            making_value=payload.making_value,
            include_gst=payload.include_gst,
            notes=payload.notes,
            reference_upload_id=ref_upload_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    wa_txt = (
        f"Namaste Umesh Pattar, Shop Quote Request {quote['quote_code']} "
        f"({quote['metal']}, {quote['weight_grams']}g) Est: ₹{round(quote['estimated_total']):,}"
    )
    return JSONResponse(
        status_code=201,
        content={
            "quotation": quote,
            "seller_wa_url": whatsapp.build_wa_link(whatsapp.seller_phone(), wa_txt),
        },
    )


@app.post("/admin/quotations/{quote_id}/quote")
def admin_send_quote(
    request: Request,
    quote_id: int,
    shop_quoted_total: float = Form(...),
    shop_note: str = Form(""),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    sess = _require_admin(kj_admin, {"owner", "manager", "staff"})
    ok, quote, err = db.admin_submit_quote(quote_id, shop_quoted_total, shop_note, sess["actor"])
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    db.log_audit(
        sess["actor"],
        sess["role"],
        "quotation_quoted",
        quote["quote_code"],
        meta={"shop_quoted_total": shop_quoted_total},
        ip_address=_client_ip(request),
    )
    return RedirectResponse(url="/admin?msg=quote_sent#quotations-box", status_code=303)


@app.post("/account/quotations/{quote_id}/respond")
def account_respond_quotation(
    request: Request,
    quote_id: int,
    decision: str = Form(...),
):
    _verify_same_origin(request)
    user = getattr(request.state, "user", None)
    if not user:
        return RedirectResponse(url="/login?next=/account", status_code=303)
    ok, _, err = db.buyer_respond_quote(quote_id, int(user["id"]), decision)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    return RedirectResponse(url="/account?msg=quote_updated#my-quotations", status_code=303)


@app.get("/api/wishlist")
def api_get_wishlist(request: Request):
    user = getattr(request.state, "user", None)
    if not user:
        return {"product_ids": [], "products": []}
    return {
        "product_ids": db.list_wishlist_product_ids(int(user["id"])),
        "products": db.list_wishlist_products(int(user["id"])),
    }


@app.post("/api/wishlist/toggle")
def api_toggle_wishlist(payload: WishlistToggleIn, request: Request):
    _verify_same_origin(request)
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Please login to save ornaments to your wishlist.")
    prod = db.get_product(payload.product_id)
    if not prod or prod.get("is_archived"):
        raise HTTPException(status_code=404, detail="Ornament not found")
    saved, ids = db.toggle_wishlist(int(user["id"]), int(payload.product_id))
    return {"saved": saved, "product_ids": ids}


@app.post("/api/custom-repairs")
def api_create_custom_repair(payload: CustomRepairIn, request: Request, background_tasks: BackgroundTasks = None):
    _verify_same_origin(request)
    current_user = getattr(request.state, "user", None)
    if not current_user:
        raise HTTPException(status_code=401, detail="Please login or create a free account before booking a repair or custom design.")
    if not _check_rate_limit(_PUBLIC_HITS, "repair:" + _client_ip(request), limit=8, window_sec=300):
        raise HTTPException(status_code=429, detail="Too many requests submitted. Please wait a few minutes.")
    if len(re.sub(r"\D", "", payload.phone)) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid 10-digit mobile number.")
    if payload.request_type not in ("repair", "custom_design"):
        raise HTTPException(status_code=400, detail="Invalid request type.")
    if not payload.customer_name.strip():
        raise HTTPException(status_code=400, detail="Name and phone number are required.")
    ref_upload_id = _validate_reference_upload(payload.reference_upload_id, int(current_user["id"]))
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
        reference_upload_id=ref_upload_id,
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
def api_track(request: Request, q: str = ""):
    if not _check_rate_limit(_PUBLIC_HITS, "track:" + _client_ip(request), limit=30, window_sec=60):
        raise HTTPException(status_code=429, detail="Too many lookups. Please wait a minute.")
    clean = (q or "").strip()[:60]
    if not clean:
        return {"orders": [], "repairs": []}
    return db.track_by_query(clean)


# ==============================================================================
# Customer Auth (Signup / Mobile-or-Email Login / Password Reset Link / Account)
# ==============================================================================
def _sign_user_session(user_id: int, pw_tag: Optional[str] = None) -> str:
    if pw_tag is None:
        _, pw_tag = db.get_user_session_record(int(user_id))
    payload = f"u:{int(user_id)}:{int(time.time())}:{pw_tag}"
    sig = hmac.new(_get_session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_user_session(token: Optional[str]) -> tuple[Optional[int], str]:
    if not token or "." not in token or len(token) > 256:
        return None, ""
    try:
        payload, sig = token.rsplit(".", 1)
        expected = hmac.new(_get_session_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None, ""
        parts = payload.split(":")
        if len(parts) != 4 or parts[0] != "u":
            return None, ""
        uid_s, ts_s, pw_tag = parts[1], parts[2], parts[3]
        if int(time.time()) - int(ts_s) > 2592000:  # 30 days
            return None, ""
        return int(uid_s), pw_tag
    except Exception:
        return None, ""


def _get_current_user(request: Request) -> Optional[dict]:
    uid, tok_pw_tag = _verify_user_session(request.cookies.get("kj_user"))
    if not uid or not tok_pw_tag:
        return None
    try:
        user, db_pw_tag = db.get_user_session_record(uid)
        if not user or not db_pw_tag or not hmac.compare_digest(tok_pw_tag, db_pw_tag):
            return None
        return user
    except Exception:
        return None


def _safe_next_url(raw: str, default: str = "/account") -> str:
    val = (raw or "").strip()
    if val.startswith("/") and not val.startswith("//") and not val.startswith("/\\"):
        return val
    return default


_ALLOWED_PUBLIC_HOSTS = {
    "kalikadevigold.dpdns.org",
    "www.kalikadevigold.dpdns.org",
    "kalikadevi-jewelers.onrender.com",
    "127.0.0.1:8000",
    "localhost:8000",
    "testserver",
}


def _external_base_url(request: Request) -> str:
    env_url = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if env_url.startswith("https://") or env_url.startswith("http://"):
        return env_url
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip().lower()
    if proto not in ("http", "https"):
        proto = "https"
    raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
    if raw_host in _ALLOWED_PUBLIC_HOSTS:
        return f"{proto}://{raw_host}"
    return "https://kalikadevigold.dpdns.org"


def _auth_msg(code: str, lang: str) -> str:
    en_map = {
        "invalid_name": "Please enter your full name (at least 2 characters).",
        "invalid_phone": "Please enter a valid 10-digit Indian mobile number.",
        "invalid_email": "Please enter a valid email address (or leave it blank).",
        "weak_password": "Password must be at least 6 characters long.",
        "too_long_password": "Password must be 128 characters or fewer.",
        "password_mismatch": "Passwords do not match. Please check both fields.",
        "phone_exists": "This mobile number already has an account. Please login instead.",
        "email_exists": "This email is already linked to another account. Please login instead.",
        "account_exists": "An account with these details already exists.",
        "invalid_credentials": "Incorrect mobile/email or password. Please try again.",
        "rate_limited": "Too many attempts. Please wait 2 minutes and try again.",
        "invalid_or_expired_token": "This password reset link is invalid or has expired (30 min limit). Request a new one below.",
        "password_updated": "Your password has been updated! You can now login with your new password.",
        "account_created": "Account created successfully! Welcome to Kalikadevi Jewelers.",
        "profile_updated": "Profile saved successfully.",
        "otp_sent": "A 6-digit verification OTP has been sent to your email. Check Spam/Promotions if not in Inbox.",
        "otp_verified": "Your email address is now verified!",
        "otp_invalid": "Invalid or expired 6-digit OTP. Please request a fresh OTP.",
        "quote_updated": "Your quotation response has been saved.",
        "email_unconfigured": "Online password recovery is temporarily unavailable. Please call +91 99800 84378 for assistance.",
        "server_error": "Something went wrong. Please try again in a moment.",
    }
    kn_map = {
        "invalid_name": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ನಮೂದಿಸಿ (ಕನಿಷ್ಠ 2 ಅಕ್ಷರ).",
        "invalid_phone": "ದಯವಿಟ್ಟು ಮಾನ್ಯವಾದ 10-ಅಂಕಿಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ನಮೂದಿಸಿ.",
        "invalid_email": "ದಯವಿಟ್ಟು ಮಾನ್ಯವಾದ ಇಮೇಲ್ ವಿಳಾಸ ನಮೂದಿಸಿ (ಅಥವಾ ಖಾಲಿ ಬಿಡಿ).",
        "weak_password": "ಪಾಸ್‌ವರ್ಡ್ ಕನಿಷ್ಠ 6 ಅಕ್ಷರಗಳಷ್ಟು ಉದ್ದವಿರಬೇಕು.",
        "too_long_password": "ಪಾಸ್‌ವರ್ಡ್ 128 ಅಕ್ಷರಗಳ ಒಳಗಿರಬೇಕು.",
        "password_mismatch": "ಎರಡೂ ಪಾಸ್‌ವರ್ಡ್‌ಗಳು ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ.",
        "phone_exists": "ಈ ಮೊಬೈಲ್ ಸಂಖ್ಯೆ ಈಗಾಗಲೇ ನೋಂದಾಯಿತವಾಗಿದೆ. ದಯವಿಟ್ಟು ಲಾಗಿನ್ ಆಗಿ.",
        "email_exists": "ಈ ಇಮೇಲ್ ಈಗಾಗಲೇ ಮತ್ತೊಂದು ಖಾತೆಗೆ ಲಿಂಕ್ ಆಗಿದೆ. ದಯವಿಟ್ಟು ಲಾಗಿನ್ ಆಗಿ.",
        "account_exists": "ಈ ವಿವರಗಳೊಂದಿಗೆ ಖಾತೆ ಈಗಾಗಲೇ ಇದೆ.",
        "invalid_credentials": "ತಪ್ಪು ಮೊಬೈಲ್/ಇಮೇಲ್ ಅಥವಾ ಪಾಸ್‌ವರ್ಡ್. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
        "rate_limited": "ಹಲವು ಪ್ರಯತ್ನಗಳಾಗಿವೆ. ದಯವಿಟ್ಟು 2 ನಿಮಿಷ ಕಾಯಿರಿ.",
        "invalid_or_expired_token": "ಈ ಪಾಸ್‌ವರ್ಡ್ ರಿಸೆಟ್ ಲಿಂಕ್ ಅಮಾನ್ಯವಾಗಿದೆ ಅಥವಾ ಅವಧಿ ಮುಗಿದಿದೆ (30 ನಿಮಿಷ). ಹೊಸ ಲಿಂಕ್ ಪಡೆಯಿರಿ.",
        "password_updated": "ನಿಮ್ಮ ಪಾಸ್‌ವರ್ಡ್ ಯಶಸ್ವಿಯಾಗಿ ನವೀಕರಿಸಲಾಗಿದೆ! ಈಗ ಲಾಗಿನ್ ಆಗಿ.",
        "account_created": "ನಿಮ್ಮ ಖಾತೆ ಯಶಸ್ವಿಯಾಗಿ ರಚಿಸಲಾಗಿದೆ!",
        "profile_updated": "ನಿಮ್ಮ ಪ್ರೊಫೈಲ್ ಉಳಿಸಲಾಗಿದೆ.",
        "otp_sent": "6-ಅಂಕಿಯ OTP ಅನ್ನು ನಿಮ್ಮ ಇಮೇಲ್‌ಗೆ ಕಳುಹಿಸಲಾಗಿದೆ.",
        "otp_verified": "ನಿಮ್ಮ ಇಮೇಲ್ ಯಶಸ್ವಿಯಾಗಿ ಪರಿಶೀಲಿಸಲಾಗಿದೆ!",
        "otp_invalid": "ತಪ್ಪಾದ ಅಥವಾ ಅವಧಿ ಮುಗಿದ OTP. ದಯವಿಟ್ಟು ಹೊಸ OTP ಕಳುಹಿಸಿ.",
        "quote_updated": "ನಿಮ್ಮ ದರಪಟ್ಟಿ (Quote) ಪ್ರತಿಕ್ರಿಯೆಯನ್ನು ಉಳಿಸಲಾಗಿದೆ.",
        "email_unconfigured": "ಸ್ವಯಂಚಾಲಿತ ಇಮೇಲ್ ಸೇವೆ ಇನ್ನೂ ಸಕ್ರಿಯಗೊಂಡಿಲ್ಲ. ಸಹಾಯಕ್ಕಾಗಿ +91 99800 84378 ಗೆ ಕರೆ ಮಾಡಿ.",
        "server_error": "ಕ್ಷಮಿಸಿ, ತಾತ್ಕಾಲಿಕ ದೋಷ ಉಂಟಾಗಿದೆ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
    }
    tbl = kn_map if lang == "kn" else en_map
    return tbl.get(code, tbl["server_error"])


@app.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    next: str = "/account",
    msg: str = "",
    kj_lang: Optional[str] = Cookie(default=None),
):
    lang = "kn" if kj_lang == "kn" else "en"
    if not _check_rate_limit(_PUBLIC_HITS, "auth_get:" + _client_ip(request), limit=30, window_sec=60):
        return HTMLResponse(_auth_msg("rate_limited", lang), status_code=429)
    if getattr(request.state, "user", None):
        return RedirectResponse(url=_safe_next_url(next), status_code=303)
    message = _auth_msg(msg, lang) if msg in ("password_updated", "account_created") else None
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "next_url": _safe_next_url(next),
            "identifier": "",
            "error": None,
            "message": message,
            "active_page": "login",
        },
    )


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    identifier: str = Form(default=""),
    password: str = Form(default=""),
    next: str = Form(default="/account"),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = "kn" if kj_lang == "kn" else "en"
    next_url = _safe_next_url(next)
    ip = _client_ip(request)
    norm_id = (identifier or "").strip().lower()[:120]

    if (
        not _check_rate_limit(_PUBLIC_HITS, "global_auth", limit=25, window_sec=10)
        or not _check_rate_limit(_LOGIN_FAILS, "u_login:" + ip, limit=5, window_sec=180)
        or (norm_id and not _check_rate_limit(_LOGIN_FAILS, "u_login_id:" + norm_id, limit=6, window_sec=300))
    ):
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "next_url": next_url,
                "identifier": identifier,
                "error": _auth_msg("rate_limited", lang),
                "message": None,
                "active_page": "login",
            },
            status_code=429,
        )

    if len(password) > 128:
        user = None
    else:
        user = db.authenticate_user(identifier, password)
    if not user:
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "next_url": next_url,
                "identifier": identifier,
                "error": _auth_msg("invalid_credentials", lang),
                "message": None,
                "active_page": "login",
            },
            status_code=401,
        )

    resp = RedirectResponse(url=next_url, status_code=303)
    resp.set_cookie(
        "kj_user",
        _sign_user_session(user["id"]),
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        max_age=2592000,
    )
    return resp


@app.get("/signup", response_class=HTMLResponse)
def signup_page(
    request: Request,
    next: str = "/account",
    kj_lang: Optional[str] = Cookie(default=None),
):
    lang = "kn" if kj_lang == "kn" else "en"
    if not _check_rate_limit(_PUBLIC_HITS, "auth_get:" + _client_ip(request), limit=30, window_sec=60):
        return HTMLResponse(_auth_msg("rate_limited", lang), status_code=429)
    if getattr(request.state, "user", None):
        return RedirectResponse(url=_safe_next_url(next), status_code=303)
    return templates.TemplateResponse(
        request,
        "signup.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "next_url": _safe_next_url(next),
            "form_data": {},
            "error": None,
            "active_page": "login",
        },
    )


@app.post("/signup", response_class=HTMLResponse)
def signup_submit(
    request: Request,
    full_name: str = Form(default=""),
    phone: str = Form(default=""),
    email: str = Form(default=""),
    village_address: str = Form(default=""),
    password: str = Form(default=""),
    confirm_password: str = Form(default=""),
    next: str = Form(default="/account"),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = "kn" if kj_lang == "kn" else "en"
    next_url = _safe_next_url(next)
    form_data = {
        "full_name": full_name,
        "phone": phone,
        "email": email,
        "village_address": village_address,
    }

    if (
        not _check_rate_limit(_PUBLIC_HITS, "global_auth", limit=25, window_sec=10)
        or not _check_rate_limit(_PUBLIC_HITS, "u_signup:" + _client_ip(request), limit=5, window_sec=300)
    ):
        return templates.TemplateResponse(
            request,
            "signup.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "next_url": next_url,
                "form_data": form_data,
                "error": _auth_msg("rate_limited", lang),
                "active_page": "login",
            },
            status_code=429,
        )

    if password != confirm_password:
        return templates.TemplateResponse(
            request,
            "signup.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "next_url": next_url,
                "form_data": form_data,
                "error": _auth_msg("password_mismatch", lang),
                "active_page": "login",
            },
            status_code=400,
        )

    user, err_code = db.create_user(full_name, phone, email, village_address, password)
    if err_code or not user:
        return templates.TemplateResponse(
            request,
            "signup.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "next_url": next_url,
                "form_data": form_data,
                "error": _auth_msg(err_code or "server_error", lang),
                "active_page": "login",
            },
            status_code=400,
        )

    target = "/account?msg=account_created" if next_url == "/account" else next_url
    resp = RedirectResponse(url=target, status_code=303)
    resp.set_cookie(
        "kj_user",
        _sign_user_session(user["id"]),
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        max_age=2592000,
    )
    return resp


@app.api_route("/logout", methods=["GET", "POST"])
def user_logout(request: Request):
    if request.method == "POST":
        _verify_same_origin(request)
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie("kj_user")
    return resp


@app.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request, kj_lang: Optional[str] = Cookie(default=None)):
    lang = "kn" if kj_lang == "kn" else "en"
    if not _check_rate_limit(_PUBLIC_HITS, "auth_get:" + _client_ip(request), limit=30, window_sec=60):
        return HTMLResponse(_auth_msg("rate_limited", lang), status_code=429)
    return templates.TemplateResponse(
        request,
        "forgot_password.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "email": "",
            "error": None,
            "message": None,
            "active_page": "login",
        },
    )


@app.post("/forgot-password", response_class=HTMLResponse)
def forgot_password_submit(
    request: Request,
    email: str = Form(default=""),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = "kn" if kj_lang == "kn" else "en"
    cleaned = db.normalize_email(email)
    if not cleaned:
        return templates.TemplateResponse(
            request,
            "forgot_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "email": email,
                "error": _auth_msg("invalid_email", lang),
                "message": None,
                "active_page": "login",
            },
            status_code=400,
        )

    if not _check_rate_limit(_PUBLIC_HITS, "fp:" + _client_ip(request), limit=3, window_sec=600):
        return templates.TemplateResponse(
            request,
            "forgot_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "email": email,
                "error": _auth_msg("rate_limited", lang),
                "message": None,
                "active_page": "login",
            },
            status_code=429,
        )

    if not mailer.is_email_configured():
        return templates.TemplateResponse(
            request,
            "forgot_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "email": cleaned,
                "error": _auth_msg("email_unconfigured", lang),
                "message": None,
                "active_page": "login",
            },
        )

    user, raw_token = db.create_password_reset(cleaned)
    if user and raw_token:
        reset_url = f"{_external_base_url(request)}/reset-password?token={raw_token}"
        ok, detail = mailer.send_password_reset_email(user["email"], user["full_name"], reset_url, lang)
        db.log_email("password_reset", user["email"], mailer.get_email_config().get("provider", ""), "sent" if ok else "failed", detail)

    ok_msg = (
        "ಈ ಇಮೇಲ್ ನೋಂದಾಯಿತವಾಗಿದ್ದರೆ, ಪಾಸ್‌ವರ್ಡ್ ಮರುಹೊಂದಿಸುವ ಲಿಂಕ್ ಅನ್ನು ನಿಮ್ಮ ಇನ್‌ಬಾಕ್ಸ್‌ಗೆ ಕಳುಹಿಸಲಾಗಿದೆ (Spam ಫೋಲ್ಡರ್ ಕೂಡ ನೋಡಿ)."
        if lang == "kn"
        else "If this email is registered, a password reset link has been sent to your inbox (please also check Spam/Promotions)."
    )
    return templates.TemplateResponse(
        request,
        "forgot_password.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "email": "",
            "error": None,
            "message": ok_msg,
            "active_page": "login",
        },
    )


@app.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(
    request: Request,
    token: str = "",
    kj_lang: Optional[str] = Cookie(default=None),
):
    lang = "kn" if kj_lang == "kn" else "en"
    valid = db.is_reset_token_valid(token)
    return templates.TemplateResponse(
        request,
        "reset_password.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "token": token,
            "valid_token": valid,
            "error": None if valid else _auth_msg("invalid_or_expired_token", lang),
            "active_page": "login",
        },
    )


@app.post("/reset-password", response_class=HTMLResponse)
def reset_password_submit(
    request: Request,
    token: str = Form(default=""),
    password: str = Form(default=""),
    confirm_password: str = Form(default=""),
    kj_lang: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    lang = "kn" if kj_lang == "kn" else "en"
    if not db.is_reset_token_valid(token):
        return templates.TemplateResponse(
            request,
            "reset_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "token": token,
                "valid_token": False,
                "error": _auth_msg("invalid_or_expired_token", lang),
                "active_page": "login",
            },
            status_code=400,
        )

    if password != confirm_password:
        return templates.TemplateResponse(
            request,
            "reset_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "token": token,
                "valid_token": True,
                "error": _auth_msg("password_mismatch", lang),
                "active_page": "login",
            },
            status_code=400,
        )

    ok, err_code = db.verify_and_consume_reset_token(token, password)
    if not ok:
        return templates.TemplateResponse(
            request,
            "reset_password.html",
            {
                "lang": lang,
                "t": TRANSLATIONS[lang],
                "categories": CATEGORIES,
                "token": token,
                "valid_token": err_code == "weak_password",
                "error": _auth_msg(err_code or "invalid_or_expired_token", lang),
                "active_page": "login",
            },
            status_code=400,
        )

    return RedirectResponse(url="/login?msg=password_updated", status_code=303)


@app.get("/account", response_class=HTMLResponse)
def account_page(
    request: Request,
    msg: str = "",
    err: str = "",
    kj_lang: Optional[str] = Cookie(default=None),
):
    lang = "kn" if kj_lang == "kn" else "en"
    user = getattr(request.state, "user", None)
    if not user:
        return RedirectResponse(url="/login?next=/account", status_code=303)
    history = db.get_user_orders_and_repairs(user["phone"])
    quotations = db.list_quotations_for_user(int(user["id"]))
    wishlist_products = db.list_wishlist_products(int(user["id"]))
    valid_msgs = {"account_created", "profile_updated", "otp_sent", "otp_verified", "quote_updated"}
    valid_errs = {"invalid_name", "invalid_email", "email_exists", "otp_invalid", "email_unconfigured", "rate_limited", "server_error"}
    return templates.TemplateResponse(
        request,
        "account.html",
        {
            "lang": lang,
            "t": TRANSLATIONS[lang],
            "categories": CATEGORIES,
            "user": user,
            "orders": history["orders"],
            "repairs": history["repairs"],
            "quotations": quotations,
            "wishlist_products": wishlist_products,
            "message": _auth_msg(msg, lang) if msg in valid_msgs else None,
            "error": _auth_msg(err, lang) if err in valid_errs else None,
            "active_page": "account",
        },
    )


@app.post("/account/update")
def account_update(
    request: Request,
    full_name: str = Form(default=""),
    village_address: str = Form(default=""),
    email: str = Form(default=""),
):
    _verify_same_origin(request)
    user = getattr(request.state, "user", None)
    if not user:
        return RedirectResponse(url="/login?next=/account", status_code=303)
    ok, err_code = db.update_user_profile(
        user["id"],
        full_name[:120],
        village_address[:250],
        email[:180],
    )
    if not ok:
        return RedirectResponse(url=f"/account?err={err_code or 'server_error'}", status_code=303)
    return RedirectResponse(url="/account?msg=profile_updated", status_code=303)


@app.post("/account/send-otp")
def account_send_otp(request: Request, kj_lang: Optional[str] = Cookie(default=None)):
    _verify_same_origin(request)
    lang = "kn" if kj_lang == "kn" else "en"
    user = getattr(request.state, "user", None)
    if not user:
        return RedirectResponse(url="/login?next=/account", status_code=303)
    if not user.get("email"):
        return RedirectResponse(url="/account?err=invalid_email", status_code=303)
    if not _check_rate_limit(_PUBLIC_HITS, "otp:" + _client_ip(request), limit=6, window_sec=300):
        return RedirectResponse(url="/account?err=rate_limited", status_code=303)
    if not mailer.is_email_configured():
        return RedirectResponse(url="/account?err=email_unconfigured", status_code=303)
    otp = db.create_email_otp(user["email"])
    if not otp:
        return RedirectResponse(url="/account?err=server_error", status_code=303)
    ok, detail = mailer.send_verification_otp_email(user["email"], user["full_name"], otp, lang)
    db.log_email("email_otp", user["email"], mailer.get_email_config().get("provider", ""), "sent" if ok else "failed", detail)
    return RedirectResponse(url="/account?msg=otp_sent" if ok else "/account?err=server_error", status_code=303)


@app.post("/account/verify-otp")
def account_verify_otp(request: Request, otp: str = Form(default="")):
    _verify_same_origin(request)
    user = getattr(request.state, "user", None)
    if not user:
        return RedirectResponse(url="/login?next=/account", status_code=303)
    if not user.get("email"):
        return RedirectResponse(url="/account?err=invalid_email", status_code=303)
    if not _check_rate_limit(_PUBLIC_HITS, "otp_v:" + _client_ip(request), limit=10, window_sec=300):
        return RedirectResponse(url="/account?err=rate_limited", status_code=303)
    if db.verify_email_otp(user["email"], otp):
        return RedirectResponse(url="/account?msg=otp_verified", status_code=303)
    return RedirectResponse(url="/account?err=otp_invalid", status_code=303)


@app.post("/admin/email-settings")
def admin_save_email_settings(
    request: Request,
    kj_admin: Optional[str] = Cookie(default=None),
    email_provider: str = Form(default="brevo"),
    email_from: str = Form(default=""),
    email_api_key: str = Form(default=""),
):
    _verify_same_origin(request)
    _require_admin(kj_admin, {"owner"})
    provider = email_provider.strip().lower()
    if provider not in ("google_script", "brevo", "resend", "gmail_smtp"):
        provider = "google_script"
    db.set_setting("email_provider", provider)
    db.set_setting("email_from", email_from.strip()[:250])
    clean_key = email_api_key.strip()[:300]
    if clean_key and not clean_key.startswith("••••"):
        db.set_setting("email_api_key", clean_key)
    return RedirectResponse(url="/admin#email-settings-box", status_code=303)


@app.post("/api/admin/email-test")
def admin_email_test(
    request: Request,
    payload: dict = Body(default={}),
    kj_admin: Optional[str] = Cookie(default=None),
):
    _verify_same_origin(request)
    _require_admin(kj_admin, {"owner"})
    to_email = db.normalize_email((payload or {}).get("to_email"))
    if not to_email:
        return JSONResponse({"ok": False, "detail": "Invalid recipient email."})
    ok, detail = mailer.send_email(
        to_email,
        "Kalikadevi Jewelers - Email Setup Test",
        mailer._branded_email_shell(
            "Email Setup Test Successful",
            "<p style='color:#e0e0e0;'>Your Kalikadevi Jewelers real-time email system is working for Password Resets and Email OTPs.</p>",
        ),
        "Your Kalikadevi Jewelers real-time email system is working for Password Resets and Email OTPs.",
    )
    db.log_email("test_email", to_email, mailer.get_email_config().get("provider", ""), "sent" if ok else "failed", detail)
    return JSONResponse({"ok": ok, "detail": detail})
