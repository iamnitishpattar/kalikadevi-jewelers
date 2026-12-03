# Kalikadevi Jewelers (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್)

Bilingual (**Kannada & English**) full-stack web application and online/WhatsApp ordering platform for **Kalikadevi Jewelers**, Kokatnur, Tq Sindagi, Dist Vijaypura, Karnataka - 586115.

- **Owner**: Umesh Pattar
- **Phone / WhatsApp**: `+91 99800 84378`

## Features
- **Bilingual Storefront (English / ಕನ್ನಡ)**: One-tap language switch across all pages, ornaments, live rate ticker, checkout, tracking, and WhatsApp messages.
- **Live Karnataka Gold & Silver Rates**: Live 24K, 22K, 18K Gold and Silver rates with automatic per-item transparent breakdown (`Weight × Rate + Making Charges`) and owner override in `/admin`.
- **All Ornament Categories & Custom/Repair Booking**: Mangalsutra, Necklaces & Haar, Bangles & Kadas, Earrings & Jhumkas, Rings, Chains, Nose Pins, Silver Payal, Silver Pooja Items, Kids Ornaments, Coins/Custom, and Repair Services.
- **No-Signup Quick Checkout**: Supports both **Pay at Shop** and **Booking with Advance**, instant Order ID (`KJ-1001`) / Request ID (`KR-1001`), and `/track` order lookup.
- **WhatsApp Ordering & Confirmations**: Direct **Order on WhatsApp** buttons on every ornament & cart, 1-tap **WhatsApp Buyer** buttons in `/admin`, and built-in **Meta WhatsApp Cloud API** webhook (`/api/whatsapp/webhook`).

## Run Locally (Python 3.11+)
```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000
```
- Website: `http://127.0.0.1:8000`
- Track Order: `http://127.0.0.1:8000/track`
- Owner Admin: `http://127.0.0.1:8000/admin` (Default PIN: `9980`, override with `KALIKADEVI_ADMIN_PIN`)

## Deploy on HTTPS & Enable Automatic WhatsApp
See [DEPLOYMENT_AND_WHATSAPP_GUIDE.md](DEPLOYMENT_AND_WHATSAPP_GUIDE.md).
