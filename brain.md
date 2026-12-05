# Brain (`brain.md`) — Kalikadevi Jewelers Project Memory & Changelog

> **Purpose**: Persistent log of all conversations, requirements, decisions, design specs, architecture notes, generated assets, and updates made throughout the development of the **Kalikadevi Jewelers** full-stack web application.

---

## Current Project State
- **Phase**: Full-Stack Application Implemented & Tested
- **Runtime**: Python `3.15.2` (`.venv`), FastAPI + Uvicorn + Jinja2 + SQLite (`kalikadevi.db`)
- **Owner Admin PIN**: `9980` (configurable via `KALIKADEVI_ADMIN_PIN` environment variable)

---

## Confirmed Facts & Business Profile
- **Shop Name**: Kalikadevi Jewelers (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್)
- **Owner**: Umesh Pattar
- **Phone Number**: `9980084378`
- **Address**: Kokatnur, Tq Sindagi, Dist Vijaypura, Karnataka - 586115
- **Services**: Goldsmiths, Gold & Ornament Sellers, Jewellery Repair, Custom Jewellery Making (ALL ornament categories included).
- **Languages**: Bilingual **English** and **Kannada (ಕನ್ನಡ)** switchable across the entire site (`/set-lang/en` and `/set-lang/kn`).
- **Live Gold Rate**: Live Bullion Feed (INR) + Kokatnur Shop Rate override, with automatic per-gram breakdown on every ornament (`Weight × Live Rate + Making Charges`).
- **Payment Options**: Both **Pay at Shop** and **Booking with Advance** supported at checkout & custom/repair booking.
- **Checkout**: No-signup Quick Checkout (Name + Phone Number + Village/Address) with instant Order ID (`KJ-1001`) / Repair Request ID (`KR-1001`), `/track` lookup, and one-tap WhatsApp confirmation to `9980084378`.

---

## Reference Website Study (`https://www.westsideelectricalnw.com/`)
- **Exact Fonts** (downloaded directly into `static/fonts/`):
  - `RussoOne-Regular.ttf` (`'Russo'`) for `h1`, `h2`
  - `Barlow-Regular.ttf` (`'Barlow'`) & `Barlow-Bold.ttf` (`'BarlowBold'`) for `body`, `p`, `li`, `.sub`, `h3`, `.button-solid`, nav, footer
  - `Yellowtail-Regular.ttf` (`'neon'`) for glowing `.neon` eyebrow headers in Dark Mode
  - `Roboto` for hero subtitle + `Noto Sans Kannada` strictly as Kannada-glyph fallback
- **Exact Palette & Layout**:
  - Default `dark-mode` (`#121212` bg, `#181616` cards, `#232323` footer) + Light/Dark toggle (`#ffffff` bg / `#292929` text)
  - Primary Accent: `#fa2044` / `#9b021c`
  - Diagonal `.white-clip` + `.red-clip` hero cut, 4 staggered overlapping `#cards`, Live Rate bar, `#about`, tiered 3-card `#services`, `#portfolio` 6-tile grid + full online ordering catalog, `#custom-repair` booking form, 2×2 `#reviews`, `#quality` owner split signed by **Umesh Pattar**, and angled `#footer`.

---

## Implemented Files & Generated Assets
- **Backend & Data**:
  - [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py) — FastAPI server, bilingual routes (`/`, `/track`, `/admin`), live gold/silver rate fetcher (`/api/rates/refresh`), catalog API (`/api/products`), ordering API (`/api/orders`), custom/repair API (`/api/custom-repairs`), tracking API (`/api/track`), and admin endpoints.
  - [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py) — SQLite schema (`rates`, `products`, `orders`, `custom_repairs`) + initial seed of 12 products across all ornament categories.
  - [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py) — Complete English & Kannada (`kn`) translation dictionary and category list.
  - [requirements.txt](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/requirements.txt) — Frozen Python dependencies (`fastapi`, `uvicorn`, `jinja2`, `python-multipart`).
- **Templates & Frontend**:
  - [templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html)
  - [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html)
  - [templates/track.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/track.html)
  - [templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html)
  - [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js)
  - CSS: `static/css/animations.css`, `root.css`, `local.css`, `grid.css`, `dark.css`, `shop.css`
- **Custom Generated Images (`static/images/`)**:
  - `hero-workshop.jpg`, `workshop-craft.jpg`, `ornament-mangalsutra.jpg`, `ornament-necklace.jpg`, `ornament-bangles.jpg`, `ornament-earrings.jpg`, `ornament-rings.jpg`, `ornament-chains.jpg`, `ornament-silver.jpg`
  - Custom SVGs: `logo.svg`, `gem.svg`, `gem-white.svg`, `moon.svg`, `sun.svg`, `stars.svg`

---

## Conversation & Update Log

### 2026-12-03 — Session 1: Kickoff & Documentation
- Created/populated `PROJECT_PLAN.md` and `brain.md` with initial shop info and open questions.

### 2026-12-03 — Session 2: Requirements & Reference Website Analysis
- Confirmed live gold rate, both payment modes (Advance Booking & Pay at Shop), all ornament categories, and `https://www.westsideelectricalnw.com/` as the exact design & font model.
- Recommended No-Signup Quick Checkout (Name + Phone + Village) + Phone/Order ID tracking.

### 2026-12-03 — Session 3: Full-Stack Build & Verification
- User confirmed: `"okay, implement"`.
- Created `.venv` with Python `3.15.2` and installed `fastapi`, `uvicorn`, `jinja2`, `python-multipart`.
- Downloaded the exact reference `.ttf` fonts (`RussoOne-Regular.ttf`, `Barlow-Regular.ttf`, `Barlow-Bold.ttf`, `Yellowtail-Regular.ttf`).
- Generated 9 custom high-resolution goldsmith & ornament images via `image-generator` and saved them to `static/images/`.
- Built the complete bilingual (English + Kannada) FastAPI + SQLite full-stack web application modeled strictly on `westsideelectricalnw.com`.
- Fixed Jinja2 `o.items` dict-method collision in `templates/admin.html` (`o['items']`) discovered during automated verification.
- Verified English & Kannada home pages, `/track`, `/admin` login & dashboard, all 12 ornament products, `pay_at_shop` + `advance_booking` orders, and custom/repair requests (`ALL_CHECKS_PASSED`).

### 2026-12-03 — Session 4: WhatsApp Confirmation Integration (Buyer & Seller)
- **User Decision**: Chose WhatsApp over normal SMS for buyer and seller confirmations.
- **Actions Taken**:
  - Created [whatsapp.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/whatsapp.py) with Indian phone normalization, bilingual (English + Kannada) confirmation/status message builders, 1-tap `wa.me` links, and automatic **Meta WhatsApp Cloud API** sender (`WHATSAPP_TOKEN` + `WHATSAPP_PHONE_ID`).
  - Added `whatsapp_logs` table, `log_whatsapp()`, and `list_whatsapp_logs()` in [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py).
  - Updated [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py) (`POST /api/orders`, `POST /api/custom-repairs`, `/admin/orders/{id}/status`, `/admin/repairs/{id}/status`) to dispatch background WhatsApp notifications to both buyer and seller (`9980084378`) when Cloud API is configured, and return bilingual `wa.me` links immediately.
  - Updated [templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html) and [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js) with 1-tap **"WhatsApp Buyer"** buttons per order/repair, WhatsApp status badge, and delivery logs.

### 2026-12-03 — Session 5: Live Karnataka Gold & Silver Rate Accuracy Fix
- **User Feedback**: Uploaded PhonePe MMTC-PAMP screenshot (`₹13,241.77/g + 3% GST = ₹1,36,390.24/10g`) vs. website showing `₹1,22,730 (₹12,209/g)`.
- **Root Causes Found**:
  1. `static/js/app.js` updated `10g` values on Refresh without updating the `/g` `<small>` spans (`₹1,22,730` vs `₹12,209/g`).
  2. `main.py` used international XAU spot × `1.095` instead of true Indian Karnataka retail bullion rates.
- **Fixes Applied**:
  - Updated `fetch_live_market_rates()` in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py) to fetch live Karnataka retail bullion rates (GoodReturns Karnataka 24K/22K/18K Gold & Silver 1kg) first, with calibrated spot fallback (`1.144` gold / `1.26` silver).
  - Added Indian `inr` formatting filter in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py) and synced `/g` spans in [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html) and [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js).

### 2026-12-03 — Session 6: Direct Buying & Interactive Ordering via WhatsApp
- **User Request**: Buyers should be able to buy and order ornaments directly through WhatsApp as well.
- **Actions Taken**:
  - Added **Order on WhatsApp** button directly on every ornament card ([templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js)) and **Order Cart Directly on WhatsApp** in the cart section.
  - Built stateful bilingual WhatsApp Ordering Bot (`handle_incoming_whatsapp_message` in [whatsapp.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/whatsapp.py)) backed by `wa_sessions` table in [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py) — buyers can check live rates, browse ornaments, pick Pay at Shop / Advance Booking, and create real orders (`KJ-xxxx`) or repair requests (`KR-xxxx`) inside WhatsApp chat.
  - Added Meta Cloud API Webhook endpoints (`GET/POST /api/whatsapp/webhook`) in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py).
  - Added browser-based **WhatsApp Settings** form (`settings` table in SQLite) and **WhatsApp Ordering Bot Simulator** right inside `/admin` ([templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html)).
  - Fixed product card alignment (`.product-footer` pushed to bottom with `margin-top: auto`), matched full-width `.product-actions` button sizing, fixed `.button-outline-red` white-on-red hover state, applied Indian `inr` formatting to card prices, and added `?v=20261203b` CSS/JS cache-busting in [templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html).
  - Added `/api/admin/whatsapp-test` and **Send Test WhatsApp to Seller** button in `/admin`, plus deployment files ([render.yaml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/render.yaml), [Procfile](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/Procfile), [.gitignore](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/.gitignore), and [DEPLOYMENT_AND_WHATSAPP_GUIDE.md](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/DEPLOYMENT_AND_WHATSAPP_GUIDE.md)).

### 2026-12-03 — Session 7: GitHub Repository Setup
- User created GitHub repo: `https://github.com/iamnitishpattar/kalikadevi-jewelers`
- Added [README.md](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/README.md) and initialized local Git for push.

### 2026-12-04 — Session 8: Option 2 Free Standalone Domain & Cloud Database Readiness
- **User Decision**: Selected **Option 2 (Free Standalone Domains via GitHub / Free DNS — DigitalPlat / ClouDNS + Cloudflare)** without Student Pack, with crash-free reliability.
- **Actions Taken**:
  - Upgraded [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py) to support permanent cloud **PostgreSQL (`DATABASE_URL`)** via `pg8000` (for Neon/Supabase/Render Postgres) with automatic fallback to local SQLite `kalikadevi.db`.
  - Installed `pg8000` into `.venv` and updated [requirements.txt](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/requirements.txt).
  - Added `/health` endpoint in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py) and updated [render.yaml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/render.yaml) for UptimeRobot 24/7 keep-alive.
  - Updated [DEPLOYMENT_AND_WHATSAPP_GUIDE.md](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/DEPLOYMENT_AND_WHATSAPP_GUIDE.md) with step-by-step instructions for Neon PostgreSQL, Render, DigitalPlat (`.dpdns.org` / `.qzz.io`) + Cloudflare / ClouDNS (`.cloudns.in`), UptimeRobot, and Meta WhatsApp Cloud API.
  - Deployed live to Render (`https://kalikadevi-jewelers.onrender.com`), connected Neon Singapore PostgreSQL, registered free custom domain **`https://kalikadevigold.dpdns.org`** (HTTPS active), added UptimeRobot monitor, and enabled `HEAD` method support on `/` and `/health` in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py).

### 2026-12-04 — Session 9: Mobile & Laptop Speed Optimization
- **Diagnosis**: Live Render Free instance spun down (>12s cold start because UptimeRobot `HEAD` requests failed prior to pushing `f4ee4b3`), plus 9 unoptimized JPEGs totaled ~7.4 MB and `/` opened 3 sequential Neon TLS connections per visit.
- **Fixes Applied**:
  - Compressed/resized all 9 images in `static/images/` from ~7.4 MB down to ~860 KB total (`720px` cards, `1280px` hero).
  - Added 60-second in-memory TTL cache (`get_rates()`, `list_products()`, `invalidate_cache()`) in [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py).
  - Added `GZipMiddleware` and 7-day `Cache-Control` headers for `/static/` in [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py).
  - Moved `init_db()` to a non-blocking startup warm thread with fast-path check and added 10s connection timeout in `pg8000` ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)) so Render binds `$PORT` immediately on cold start.
  - Fixed critical N+1 DB bottleneck on `/` and `/api/products`: `whatsapp.get_wa_config()` previously opened 4 Neon connections per product (52 TLS handshakes per page load!). Added cached `db.get_all_settings()` and passed `seller_ph` once ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [whatsapp.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/whatsapp.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)).
  - Fixed mobile top bar & hamburger alignment in [static/css/root.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/root.css) (explicit `left: 0` on `.hamburger-inner`, aligned `.hamburger` and `.header-controls` on exact `top: 0.7em; height: 2em;`, sticky dark `.mobile-wrapper` strip) and bumped `?v=20261204c` in [templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html).
  - Replaced CSS-pseudo hamburger bars with a centered inline `<svg>` icon placed directly inside `.header-controls` flex row (`32px` uniform height across language, cart, theme, and menu buttons) and bumped `?v=20261204d` ([templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [static/css/root.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/root.css), [static/css/dark.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/dark.css)).

### 2026-12-04 — Session 10: Full Security Audit & Hardening
- **Vulnerabilities Found & Fixed**:
  1. **Signed HMAC Admin Cookies & Constant-Time PIN Check** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Replaced raw PIN cookie with signed `ts.nonce.hmac_sha256` token (`httponly`, `samesite=lax`, `secure` on HTTPS), `hmac.compare_digest` check, and IP brute-force login limiter (`429`).
  2. **CSRF / Origin Check & Rate Limits** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added `_verify_same_origin()` on `/admin/*` POST actions, 60s cooldown on public `/api/rates/refresh`, and per-IP rate limits on `/api/orders` & `/api/custom-repairs`.
  3. **PII Leak Fixed in `/api/track`** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Removed partial `phone LIKE '%q%'` wildcard matching (which previously dumped customer records on 1-digit queries like `?q=9`), requiring exact Order/Request ID or full 10-digit phone number and returning only non-sensitive tracking fields.
  4. **Open Redirect & Input Validation** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Blocked `//evil.com` in `/set-lang`, added `Field` bounds, strict status allowlist, `/static/images/` path enforcement on new products, and optional `WHATSAPP_APP_SECRET` `X-Hub-Signature-256` webhook verification.
  5. **DOM XSS & Token Masking** ([templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html)): Replaced `innerHTML` with `textContent` on `wa-test-result` and masked `whatsapp_token` in HTML.
  6. **HTTP Security Headers & Docs Hardening** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and disabled `/docs` & `/openapi.json` when Postgres production is active.

### 2026-12-04 — Session 11: Buyer Signup, Mobile/Email Login, Show/Hide Password & Free Email Password Reset
- **Core Features Implemented (₹0 Forever, Neon PostgreSQL + SQLite Compatible)**:
  1. **Database Schema & PBKDF2 Auth** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Added `users`, `password_resets`, and `email_otps` tables; updated `_init_db_locked()` fast-path check to ensure existing Neon PostgreSQL creates all 3 new tables cleanly on boot; implemented stdlib PBKDF2-HMAC-SHA256 (`120,000` iterations + per-user random salt), Indian 10-digit mobile & email normalization, SHA-256 hashed 30-min password reset tokens (single-use), 6-digit single-use email OTP verification, and `get_user_orders_and_repairs()` matching linked buyer orders/repairs.
  2. **Zero-Cost Real-Time Email Mailer** ([mailer.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/mailer.py)): Added crash-free transactional email sender supporting **Brevo (free 300/day)**, **Resend (free 100/day)**, and **Gmail App Password SMTP (free 500/day)** with branded English & Kannada HTML reset-link and OTP templates.
  3. **Matching Site UI & Bilingual Support** ([templates/login.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/login.html), [templates/signup.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/signup.html), [templates/forgot_password.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/forgot_password.html), [templates/reset_password.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/reset_password.html), [templates/account.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/account.html), [templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [static/css/shop.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/shop.css), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js), [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py)): Extended `base.html` `#hero`/`.panel-box`/`.button-solid` styling across all auth & account pages with Show/Hide Password toggles, EN/ಕನ್ನಡ translations, navbar Login/Account link, and automatic checkout/repair pre-fill in [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html) while preserving guest checkout.
  4. **Routes & Admin Email Setup** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html)): Added `attach_buyer_session` middleware, signed `kj_user` HMAC session cookies, open-redirect prevention, per-IP rate limiting, `/login`, `/signup`, `/logout`, `/forgot-password`, `/reset-password`, `/account` (with OTP verify & linked order history), plus `/admin` Free Email Credentials panel with key masking and live Test Email button.
- **Verification**: All checks in `verify_app.py` passed (`ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1064 repair= KR-1001 auth=OK`).

### 2026-12-04 — Session 12: Mandatory Account Gate for Ordering & Strict Auth Rate-Limit Shield
- **User Decision**: Keep homepage/live rates/catalog open for browsing, require a logged-in buyer account before placing ornament orders or booking repairs/custom designs, and enforce strict login/auth request limits to prevent crashes.
- **Fixes Applied**:
  - **Order & Repair Login Gate** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html), [templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js), [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py)): Enforced `401 Unauthorized` on unauthenticated `POST /api/orders` and `POST /api/custom-repairs`; gated direct product WhatsApp order links, Cart checkout form, and Repair booking form behind `Login Now` / `Create Free Account` (with `localStorage` cart preserved across login).
  - **Crash & Flood Shield** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Tightened `POST /login` to **5 attempts per 3 minutes per IP** + **6 per 5 minutes per identifier**, `POST /signup` to **5/5min**, `POST /forgot-password` to **3/10min**, `GET` auth pages to **30/min**, global PBKDF2 burst guard (`25/10s`), and stale-key pruning in `_check_rate_limit()` to prevent memory OOM on Render.
- **Verification**: Ran `verify_app.py` -> `ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1072 repair= KR-1001 auth_gate+rate_limit=OK`.

### 2026-12-04 — Session 13: Fix Gmail 550-5.7.1 Delivery Block via Google Apps Script Relay & Admin Email/User Logs
- **Root Cause Diagnosed (via Brevo `/v3/smtp/statistics/events`)**: Render, Neon, and Brevo API worked cleanly, and Brevo attempted delivery for both `Email Setup Test` and `Reset Your Password` (`nitishpattar7@gmail.com`). However, Google (`gsmtp`) bounced Brevo's shared IP (`77.32.148.25`/`28`) + newly registered `.dpdns.org` domain with `550-5.7.1 UnsolicitedMessageError`.
- **Fixes Applied**:
  - Added **`google_script`** provider in [mailer.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/mailer.py) and [templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html) (with 60-second copy-paste Apps Script instructions) so Render sends via HTTPS POST (`443`) to Google's own servers (`MailApp.sendEmail`), delivering directly to Gmail Primary Inbox for ₹0 (100/day) without shared-IP spam blocks or Render SMTP port blocks.
  - Added `email_logs` table + `log_email()`, `list_email_logs()`, and `list_users_admin()` (omitting `password_hash`) in [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py) and [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), plus Registered Buyer Accounts & Recent Email Delivery Logs tables in `/admin`.
- **Verification**: Ran `verify_app.py` -> `ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1076 repair= KR-1001 auth_gate+rate_limit=OK`.

### 2026-12-04 — Session 14: Comprehensive Security Audit & Crash-Prevention Hardening
- **Vulnerabilities & Crash Risks Fixed**:
  1. **Unpredictable Persistent Session Secret** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Replaced `ADMIN_PIN + BASE_DIR` fallback with a cryptographically random 256-bit secret persisted in `settings` (`get_or_create_session_secret()`), preventing cookie forgery even if `KALIKADEVI_SESSION_SECRET` env var is unset.
  2. **Session Revocation on Password Reset** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Bound a 12-char `password_hash` digest tag into `kj_user` cookies so resetting a password immediately invalidates all prior sessions across devices.
  3. **Host Header Injection & SSRF Guards** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [mailer.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/mailer.py)): Enforced `_ALLOWED_PUBLIC_HOSTS` allowlist in `_external_base_url()` for reset links, restricted `google_script` URLs strictly to `https://script.google.com/macros/`, and rejected `\r`/`\n` in recipient emails.
  4. **PBKDF2 CPU DoS, XFF IP Spoofing & CSRF Hardening** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Capped password inputs to `128` characters before PBKDF2 hashing, switched `_client_ip()` to `cf-connecting-ip`/rightmost proxy hop to block `X-Forwarded-For` rate-limit bypass, blocked empty-host & `Origin: null` CSRF, and added `_verify_same_origin()` to `POST /api/orders`, `/api/custom-repairs`, and `/api/rates/refresh`.
  5. **Render 512MB Memory/Crash Shield & Security Headers** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Replaced `BaseHTTPMiddleware` with a pure ASGI `SecurityAndSessionMiddleware` (eliminating per-request anyio stream overhead & skipping DB session lookups on `/static/` and `/health`), added `Content-Security-Policy` + `Strict-Transport-Security`, bounded external HTTP `.read(512_000)` and admin queries (`LIMIT 200`), wrapped DB connections in `try/finally`, capped webhook payloads (`256 KB`) + safe JSON parsing, and added a global exception fallback handler.
- **Verification**: Ran `verify_app.py` -> `ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1088 repair= KR-1001 auth_gate+rate_limit=OK`.

### 2026-12-05 — Session 15: Checklist-Driven White-Box Audit & Final Remediation (6 Gaps Fixed)
- **Audit Scope** (guided by `auth-sec`, `business-logic-vuln`, `web-cache-deception`, `injection-checking`, `xss-cross-site-scripting`): Reviewed [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [mailer.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/mailer.py), [whatsapp.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/whatsapp.py), [render.yaml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/render.yaml), [.gitignore](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/.gitignore), `templates/`, and [app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js).
- **6 Fixes Applied**:
  1. **Cache Privacy (`no-store`)** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added `Cache-Control: no-store, private` and `Pragma: no-cache` on `/admin`, `/account`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/logout`, and `/api/*` in `SecurityAndSessionMiddleware`.
  2. **Concurrent Order/Repair Collision Retry** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Replaced single-shot `next_code()` insert with atomic retry loop (`6` attempts + random suffix fallback) in `create_order()` and `create_custom_repair()` so simultaneous checkouts never fail with `UniqueViolation`.
  3. **Tracking Enumeration Rate Limit & Query Caps** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added per-IP limit (`30/min`) + `60`-char slice on `GET /api/track` and parameter length caps on `GET /api/products`.
  4. **Webhook Rate Limit & Safe Error Handling** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added `60/min` IP rate limit, input length slicing, and `try/except` around `handle_incoming_whatsapp_message()` on `POST /api/whatsapp/webhook`.
  5. **Input Bounds & DB Connection Cleanup** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Added length limits on `/account/update`, `/admin/email-settings`, `/admin/whatsapp-settings`, and wrapped remaining DB operations (`list_products`, `get_product`, `next_code`, `create_order`, `create_custom_repair`, `track_by_query`, `list_email_logs`, `list_users_admin`, `find_user_by_identifier`, `create_password_reset`, `get_user_orders_and_repairs`) in `try/finally: conn.close()`.
  6. **Config Hygiene** ([render.yaml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/render.yaml)): Changed `KALIKADEVI_ADMIN_PIN` from hardcoded `"9980"` to `sync: false`.
- **Verification**: Ran `verify_app.py` -> `ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1096 repair= KR-1001 auth_gate+rate_limit=OK`.

### 2026-12-05 — Session 16: ₹0 Installable Bilingual PWA ("Kalikadevi Gold" / "ಕಾಳಿಕಾದೇವಿ ಚಿನ್ನ")
- **Approved Branding**:
  - **App Name**: `Kalikadevi Gold` (English) / `ಕಾಳಿಕಾದೇವಿ ಚಿನ್ನ` (Kannada)
  - **App Logo**: Concept 2 — Obsidian `#121212` circle, Royal 24K Gold lotus crest framing the crimson-ruby `#fa2044` diamond (`static/images/app-icon-192.png`, `app-icon-512.png`, `app-icon-maskable-512.png`, `apple-touch-icon.png`).
- **PWA Architecture Implemented**:
  1. **Manifest & Service Worker Routes** ([main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py)): Added dynamic cookie-aware `/manifest.webmanifest` (`display: standalone`, localized EN/KN `name` & `short_name`, `Vary: Cookie`) and `/sw.js` (`Service-Worker-Allowed: /`, `Cache-Control: no-cache`), and exempted both from DB session middleware lookups.
  2. **Offline-Safe Service Worker** ([static/sw.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/sw.js)): Pre-caches core static icons/styles/scripts and serves `/static/*` stale-while-revalidate; explicitly bypasses `/admin`, `/account`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/logout`, `/set-lang`, and `/api/*` so private sessions and live gold/silver rates are never cached stale; renders a branded bilingual offline fallback card when offline during navigation.
  3. **Bilingual Centered Square Install Modal & iOS Support** ([templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [static/css/shop.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/shop.css), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js), [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py)): Added PWA & Apple Touch meta tags, centered medium `340×320` square install modal (`#pwa-install-banner` with backdrop dim, `×` close button, Escape/backdrop dismissal, and bilingual *"Download our app for better experience"* copy) triggered via `beforeinstallprompt` (Android/Desktop) or Share tip (iOS Safari), subtle footer `#footer-install-btn`, 7-day dismiss memory (`kj_pwa_dismissed_at`), automatic hiding in `standalone` mode and `/admin`, plus `?v=20261205c` asset cache bump.
  4. **Menu Bar `Download App` Pill & Isolated `Account` Divider** ([templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [static/css/shop.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/shop.css), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js), [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py)): Placed gold-outlined `#nav-download-btn` (`Download App` / `ಆ್ಯಪ್ ಡೌನ್‌ಲೋಡ್`) right after main store links & Contact CTA, followed by a `.nav-divider` line (vertical on desktop, horizontal inside mobile drawer) separating the `Account` / `Login` section (`.nav-account-li` with user icon) cleanly from all other menu items.
  5. **Buyer Ease-of-Use Polish** ([templates/base.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/base.html), [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html), [templates/account.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/account.html), [templates/signup.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/signup.html), [static/js/app.js](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/js/app.js), [static/css/shop.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/shop.css), [translations.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/translations.py)): Added sticky `#floating-cart-bar` (auto-hides when `#cart-section` is in view via `IntersectionObserver`), `#floating-wa-btn` quick WhatsApp chat pill (hidden on `/admin`), footer **Open in Google Maps** exact pin (`https://maps.app.goo.gl/WDEdER5TWP16D8hR7`), clickable `.grid-cat-link` showcase tiles jumping directly to filtered categories, `250ms` debounced search + clear `×` button, **Clear Cart** & per-item `×` remove buttons, 1-tap UPI number copy (`9980084378`) on Advance Booking, double-submit loading guards on Checkout/Repair forms, translated `/track` payment/delivery labels, and Kannada-translated `/account` headers with clickable `/track?q=...` links + OTP spam-folder hint.
  6. **Dedicated Product Photography for Every Ornament** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py), [templates/index.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/index.html), [static/css/grid.css](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/css/grid.css), [static/images/](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/static/images)): Generated 6 separate `720×720` dark-slate studio photographs (`ornament-payal.jpg`, `ornament-pooja.jpg`, `ornament-nosepin.jpg`, `ornament-kids.jpg`, `ornament-coin.jpg`, `ornament-kasinasara.jpg`) so every one of the 12 seeded catalog ornaments has its own unique image (separating **Silver Payal** and **Silver Pooja Set** completely), added idempotent `_sync_dedicated_product_images()` to auto-update existing Neon PostgreSQL & SQLite rows on startup without overwriting custom admin photos, expanded `#portfolio` showcase grid into 8 balanced clickable tiles (`2×4` mobile, `4×2` desktop), and bumped static assets to `?v=20261205e`.
- **Verification**: Ran `verify_app.py` -> `ALL_CHECKS_PASSED products= 12 orders= KJ-1010 KJ-1166 repair= KR-1001 auth_gate+rate_limit+pwa=OK`.

### 2026-12-05 — Session 17: Full Production-Readiness Hardening Across All 6 Pillars
- **Gap Remediation Implemented**:
  1. **Structured Observability & External Retry** ([infra.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/infra.py), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [mailer.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/mailer.py), [whatsapp.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/whatsapp.py)): Added stdout structured JSON logging (`get_logger`), ASGI request latency logging (`method`, `path`, `status`, `ms`), failed admin login audit warnings, active `/health` DB ping (`SELECT 1` + `db_ms` + `503` degraded status), and `http_fetch_with_retry()` (exponential backoff retry on transient network/5xx failures without retrying 4xx) across bullion fetches, email delivery, and WhatsApp Cloud API.
  2. **Scalability: PostgreSQL Connection Pool & Secondary DB Indexes** ([db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Added thread-safe LIFO PostgreSQL connection pool (`_PG_POOL`, clean `rollback()` on close, 180s max connection age, broken-socket eviction) + 7 secondary indexes (`orders.phone`, `orders.created_at`, `custom_repairs.phone`, `password_resets.user_id`, `email_otps.email`, `email_logs.created_at`, `whatsapp_logs.created_at`) applied idempotently via `_ensure_indexes()`, plus `Optional` typing import fix discovered by `ruff` (preventing `NameError` on Python 3.12).
  3. **Reliability & Recovery** ([templates/error.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/error.html), [templates/admin.html](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/templates/admin.html), [main.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/main.py), [db.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/db.py)): Added branded bilingual `404` page handler (`StarletteHTTPException`) while keeping `/api/*` JSON 404 responses clean, and added authenticated 1-click sanitized `/admin/backup.json` disaster-recovery export (stripping password hashes, reset/OTP hashes, and API secrets).
  4. **In-Repo CI & Automated Testing** ([tests/test_app.py](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/tests/test_app.py), [.github/workflows/ci.yml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/.github/workflows/ci.yml), [pyproject.toml](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/pyproject.toml), [requirements-dev.txt](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/requirements-dev.txt), [.gitignore](file:///c:/Users/Nitish%20Pattar/Desktop/Kalikadevi%20Jewelers/.gitignore)): Created isolated 10-test `pytest` suite (`KALIKADEVI_DB_PATH` temp DB) covering `pythonpath = ["."]` in `pyproject.toml`, pool exhaustion & broken-socket eviction, transaction rollbacks, 8-worker concurrency, backup JSON roundtrip restoration via `restore_backup_data()`, strict `POST` + `Sec-Fetch-Site`/Origin CSRF guards on `/admin/backup.json`, idempotent retry/timeout guards (Resend `Idempotency-Key`, non-idempotent POST no-retry on timeout, webhook `wamid` dedupe), `ruff` lint config, and CI workflow at `.github/workflows/ci.yml` with `deploy-after-ci` hook support.
- **Verification**: `ruff check .` -> `All checks passed!`; `pytest.exe -v` -> `10 passed in 3.35s`.
