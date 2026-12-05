import json
import os
import re
import urllib.parse
import urllib.request

import db
import infra

_LOG = infra.get_logger("kalikadevi.whatsapp")

SELLER_PHONE_DEFAULT = "919980084378"


def normalize_indian_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        return "91" + digits
    if len(digits) == 11 and digits.startswith("0"):
        return "91" + digits[1:]
    return digits


def get_wa_config() -> dict:
    s = db.get_all_settings()
    token = (s.get("whatsapp_token") or os.environ.get("WHATSAPP_TOKEN", "")).strip()
    phone_id = (s.get("whatsapp_phone_id") or os.environ.get("WHATSAPP_PHONE_ID", "")).strip()
    verify_token = (s.get("whatsapp_verify_token") or os.environ.get("WHATSAPP_VERIFY_TOKEN", "kalikadevi9980")).strip()
    seller_ph = (s.get("whatsapp_seller_phone") or os.environ.get("WHATSAPP_SELLER_PHONE", SELLER_PHONE_DEFAULT)).strip()
    return {
        "token": token,
        "phone_id": phone_id,
        "verify_token": verify_token,
        "seller_phone": normalize_indian_phone(seller_ph),
        "configured": bool(token and phone_id),
    }


def is_cloud_api_configured() -> bool:
    return get_wa_config()["configured"]


def seller_phone() -> str:
    return get_wa_config()["seller_phone"]


def build_wa_link(phone: str, message: str) -> str:
    norm = normalize_indian_phone(phone)
    return f"https://wa.me/{norm}?text={urllib.parse.quote(message)}"


def build_direct_product_order_url(product: dict, lang: str = "en", seller_ph: str | None = None) -> str:
    name = product["name_kn"] if lang == "kn" else product["name_en"]
    target_phone = seller_ph or seller_phone()
    if lang == "kn":
        msg = (
            f"ನಮಸ್ಕಾರ ಉಮೇಶ್ ಪತ್ತಾರ್ (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್) 🙏\n"
            f"ನಾನು ಈ ಆಭರಣವನ್ನು WhatsApp ಮೂಲಕ ಆರ್ಡರ್ ಮಾಡಲು ಬಯಸುತ್ತೇನೆ:\n"
            f"• ಆಭರಣ: {name}\n"
            f"• ಲೋಹ: {product['metal']} | ತೂಕ: {product['weight_grams']}g\n"
            f"• ಅಂದಾಜು ಬೆಲೆ: ₹{round(product['estimated_total']):,}\n"
            f"ನನ್ನ ಹೆಸರು: \n"
            f"ಗ್ರಾಮ: \n"
            f"ಪಾವತಿ: ಅಂಗಡಿಯಲ್ಲಿ ಪಾವತಿ / ಮುಂಗಡ ಬುಕಿಂಗ್"
        )
    else:
        msg = (
            f"Namaste Umesh Pattar (Kalikadevi Jewelers) 🙏\n"
            f"I want to order this ornament via WhatsApp:\n"
            f"• Ornament: {name}\n"
            f"• Metal: {product['metal']} | Weight: {product['weight_grams']}g\n"
            f"• Est. Total: ₹{round(product['estimated_total']):,}\n"
            f"My Name: \n"
            f"Village: \n"
            f"Payment: Pay at Shop / Advance Booking"
        )
    return build_wa_link(target_phone, msg)


def format_order_messages(order: dict) -> tuple[str, str]:
    items = order.get("items") or json.loads(order.get("items_json", "[]"))
    items_lines = "\n".join(
        f"• {it['name_en']} ({it['name_kn']}) × {it['quantity']} — ₹{round(it['line_total']):,}"
        for it in items
    )
    pay_label = "Booking with Advance / ಮುಂಗಡ ಬುಕಿಂಗ್" if order["payment_mode"] == "advance_booking" else "Pay at Shop / ಅಂಗಡಿಯಲ್ಲಿ ಪಾವತಿ"
    del_label = "Local Delivery" if order["delivery_mode"] == "local_delivery" else "Pickup at Kokatnur Shop"
    adv_line = ""
    if float(order.get("advance_amount") or 0) > 0:
        adv_line = f"\nAdvance: ₹{round(float(order['advance_amount'])):,} (Ref: {order.get('advance_ref') or '-'})"

    buyer_msg = (
        f"Namaste {order['customer_name']} 🙏\n"
        f"ನಮಸ್ಕಾರ {order['customer_name']},\n\n"
        f"Thank you for your order at *Kalikadevi Jewelers, Kokatnur* (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್).\n"
        f"Order ID: *{order['order_code']}*\n"
        f"Items:\n{items_lines}\n"
        f"Est. Total: *₹{round(float(order['estimated_total'])):,}*\n"
        f"Payment: {pay_label}{adv_line}\n"
        f"Delivery: {del_label}\n\n"
        f"Umesh Pattar will review and confirm shortly. Call/WhatsApp: 9980084378"
    )

    seller_msg = (
        f"🔔 *NEW ONLINE ORDER — {order['order_code']}*\n"
        f"Buyer: {order['customer_name']}\n"
        f"Phone: {order['phone']}\n"
        f"Village/Address: {order['village_address']}\n"
        f"Items:\n{items_lines}\n"
        f"Est. Total: *₹{round(float(order['estimated_total'])):,}*\n"
        f"Payment: {pay_label}{adv_line}\n"
        f"Delivery: {del_label}\n"
        f"Notes: {order.get('notes') or '-'}"
    )
    return buyer_msg, seller_msg


def format_repair_messages(req_row: dict) -> tuple[str, str]:
    kind = "Custom Ornament Design / ಕಸ್ಟಮ್ ಆಭರಣ" if req_row["request_type"] == "custom_design" else "Jewellery Repair / ಆಭರಣ ರಿಪೇರಿ"
    buyer_msg = (
        f"Namaste {req_row['customer_name']} 🙏\n"
        f"ನಮಸ್ಕಾರ {req_row['customer_name']},\n\n"
        f"Your *{kind}* request at *Kalikadevi Jewelers, Kokatnur* has been received.\n"
        f"Request ID: *{req_row['request_code']}*\n"
        f"Ornament: {req_row['ornament_type']} ({req_row['metal']})\n"
        f"Approx Weight: {req_row.get('approx_weight') or '-'}\n\n"
        f"Umesh Pattar will contact you shortly. Ph: 9980084378"
    )

    seller_msg = (
        f"🛠️ *NEW {kind.upper()} — {req_row['request_code']}*\n"
        f"Customer: {req_row['customer_name']}\n"
        f"Phone: {req_row['phone']}\n"
        f"Village: {req_row['village_address']}\n"
        f"Ornament: {req_row['ornament_type']} ({req_row['metal']}, {req_row.get('approx_weight') or '-'})\n"
        f"Payment Pref: {req_row.get('payment_mode', 'pay_at_shop')}\n"
        f"Details: {req_row['description']}"
    )
    return buyer_msg, seller_msg


def format_status_update_message(code: str, customer_name: str, status: str, lang: str = "en") -> str:
    en_map = {
        "pending": "Pending Confirmation",
        "confirmed": "Confirmed by Umesh Pattar",
        "crafting": "Crafting / Repair in Progress",
        "ready": "Ready for Pickup / Delivery at Kokatnur Shop",
        "completed": "Completed — Thank you!",
        "cancelled": "Cancelled",
    }
    kn_map = {
        "pending": "ದೃಢೀಕರಣ ಬಾಕಿ",
        "confirmed": "ಉಮೇಶ್ ಪತ್ತಾರ್ ಅವರಿಂದ ದೃಢೀಕರಿಸಲಾಗಿದೆ",
        "crafting": "ತಯಾರಿಕೆ / ರಿಪೇರಿ ಪ್ರಗತಿಯಲ್ಲಿದೆ",
        "ready": "ಕೊಕಟನೂರು ಅಂಗಡಿಯಲ್ಲಿ ಪಡೆಯಲು ಸಿದ್ಧವಾಗಿದೆ",
        "completed": "ಪೂರ್ಣಗೊಂಡಿದೆ — ಧನ್ಯವಾದಗಳು!",
        "cancelled": "ರದ್ದಾಗಿದೆ",
    }
    if lang == "kn":
        return (
            f"ನಮಸ್ಕಾರ {customer_name} 🙏\n"
            f"ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್, ಕೊಕಟನೂರು (9980084378)\n\n"
            f"ನಿಮ್ಮ ಆರ್ಡರ್/ವಿನಂತಿ *{code}* ಸ್ಥಿತಿ: *{kn_map.get(status, status)}*"
        )
    return (
        f"Namaste {customer_name} 🙏\n"
        f"Kalikadevi Jewelers, Kokatnur (9980084378)\n\n"
        f"Update for *{code}*: *{en_map.get(status, status)}* ({kn_map.get(status, status)})"
    )


def send_cloud_whatsapp(to_phone: str, message_text: str) -> tuple[bool, str]:
    cfg = get_wa_config()
    if not cfg["configured"]:
        return False, "Cloud API not configured (1-tap wa.me mode active)"

    to_norm = normalize_indian_phone(to_phone)
    url = f"https://graph.facebook.com/v20.0/{cfg['phone_id']}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_norm,
        "type": "text",
        "text": {"body": message_text},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {cfg['token']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        status, body_bytes = infra.http_fetch_with_retry(req, timeout=8, attempts=1, idempotent=False)
        body = body_bytes.decode("utf-8", errors="replace")
        return True, f"HTTP {status}: {body[:160]}"
    except Exception as exc:
        _LOG.warning("WhatsApp Cloud API send failed", extra={"extra_data": {"err": str(exc)[:160]}})
        return False, str(exc)[:200]


def _menu_text(lang: str) -> str:
    if lang == "kn":
        return (
            "🙏 *ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್ (ಕೊಕಟನೂರು)* ಗೆ ಸ್ವಾಗತ!\n"
            "ಮಾಲೀಕರು: ಉಮೇಶ್ ಪತ್ತಾರ್ | 9980084378\n\n"
            "ಸಂಖ್ಯೆಯನ್ನು ಕಳುಹಿಸಿ:\n"
            "1️⃣ ಇಂದಿನ ಲೈವ್ ಚಿನ್ನ ಮತ್ತು ಬೆಳ್ಳಿ ದರ\n"
            "2️⃣ ಆಭರಣಗಳನ್ನು ನೋಡಿ ಮತ್ತು ಆರ್ಡರ್ ಮಾಡಿ\n"
            "3️⃣ ಆಭರಣ ರಿಪೇರಿ / ಕಸ್ಟಮ್ ವಿನ್ಯಾಸ ಬುಕ್ ಮಾಡಿ\n"
            "4️⃣ ಆರ್ಡರ್ ಸ್ಥಿತಿ ತಿಳಿಯಿರಿ\n"
            "👉 ಇಂಗ್ಲಿಷ್‌ಗಾಗಿ *EN* ಕಳುಹಿಸಿ"
        )
    return (
        "🙏 Welcome to *Kalikadevi Jewelers, Kokatnur*!\n"
        "Owner: Umesh Pattar | Ph: 9980084378\n\n"
        "Reply with a number:\n"
        "1️⃣ Today's Live Gold & Silver Rates\n"
        "2️⃣ Browse & Order Ornaments\n"
        "3️⃣ Book Jewellery Repair / Custom Design\n"
        "4️⃣ Track Order Status\n"
        "👉 Reply *KN* for ಕನ್ನಡ (Kannada)"
    )


def handle_incoming_whatsapp_message(from_phone: str, sender_name: str, text: str) -> tuple[str, str | None]:
    """
    Stateful bilingual WhatsApp ordering bot.
    Returns (reply_to_buyer, optional_seller_notification).
    """
    phone = normalize_indian_phone(from_phone)
    clean = (text or "").strip()
    low = clean.lower()
    sess = db.get_wa_session(phone)
    lang = sess.get("lang", "en")
    step = sess.get("step", "menu")
    data = sess.get("data", {})

    # Global commands
    if low in ("kn", "kannada", "ಕನ್ನಡ"):
        lang = "kn"
        db.save_wa_session(phone, lang, "menu", {})
        return _menu_text("kn"), None
    if low in ("en", "english"):
        lang = "en"
        db.save_wa_session(phone, lang, "menu", {})
        return _menu_text("en"), None
    if low in ("0", "menu", "hi", "hello", "namaste", "start", "ನಮಸ್ಕಾರ"):
        db.save_wa_session(phone, lang, "menu", {})
        return _menu_text(lang), None

    # Quick track command e.g. "track KJ-1001" or "KJ-1001"
    if low.startswith("track ") or re.fullmatch(r"k[jr]-\d+", low):
        q = clean.split()[-1]
        res = db.track_by_query(q)
        if not res["orders"] and not res["repairs"]:
            return ("❌ ಆರ್ಡರ್ ಕಂಡುಬಂದಿಲ್ಲ. *0* ಕಳುಹಿಸಿ." if lang == "kn" else "❌ No order/repair found. Reply *0* for menu."), None
        lines = []
        for o in res["orders"]:
            lines.append(f"Order *{o['order_code']}*: Status *{o['status'].upper()}* (₹{round(o['estimated_total']):,})")
        for r in res["repairs"]:
            lines.append(f"Request *{r['request_code']}* ({r['ornament_type']}): Status *{r['status'].upper()}*")
        return "\n".join(lines), None

    # Menu choices
    if step == "menu":
        if low in ("1", "rate", "rates", "gold rate"):
            r = db.get_rates()
            if lang == "kn":
                return (
                    f"📊 *ಇಂದಿನ ಲೈವ್ ದರ ({r['source']})*\n"
                    f"• 24K ಚಿನ್ನ (10g): ₹{round(r['gold_24k_10g']):,} (₹{round(r['gold_24k_10g']/10):,}/g)\n"
                    f"• 22K ಚಿನ್ನ (10g): ₹{round(r['gold_22k_10g']):,} (₹{round(r['gold_22k_10g']/10):,}/g)\n"
                    f"• 18K ಚಿನ್ನ (10g): ₹{round(r['gold_18k_10g']):,}\n"
                    f"• ಬೆಳ್ಳಿ (1kg): ₹{round(r['silver_1kg']):,} (₹{round(r['silver_1kg']/1000):,}/g)\n\n"
                    f"ಆರ್ಡರ್ ಮಾಡಲು *2* ಕಳುಹಿಸಿ, ಮೆನುಗೆ *0*."
                ), None
            return (
                f"📊 *Today's Live Rates ({r['source']})*\n"
                f"• 24K Gold (10g): ₹{round(r['gold_24k_10g']):,} (₹{round(r['gold_24k_10g']/10):,}/g)\n"
                f"• 22K Gold (10g): ₹{round(r['gold_22k_10g']):,} (₹{round(r['gold_22k_10g']/10):,}/g)\n"
                f"• 18K Gold (10g): ₹{round(r['gold_18k_10g']):,}\n"
                f"• Silver (1kg): ₹{round(r['silver_1kg']):,} (₹{round(r['silver_1kg']/1000):,}/g)\n\n"
                f"Reply *2* to order ornaments or *0* for menu."
            ), None

        if low in ("2", "order", "buy", "ornaments"):
            prods = db.list_products()
            lines = []
            for idx, p in enumerate(prods, start=1):
                pname = p["name_kn"] if lang == "kn" else p["name_en"]
                lines.append(f"{idx}. {pname} ({p['metal']}, {p['weight_grams']}g) — ₹{round(p['estimated_total']):,}")
            db.save_wa_session(phone, lang, "pick_product", {})
            header = "🛍️ *ಆಭರಣ ಆಯ್ಕೆ ಮಾಡಿ (ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ):*" if lang == "kn" else "🛍️ *Select an Ornament (Reply with number):*"
            return header + "\n\n" + "\n".join(lines) + "\n\n(0 = Menu)", None

        if low in ("3", "repair", "custom"):
            db.save_wa_session(phone, lang, "repair_details", {})
            if lang == "kn":
                return "🛠️ ನಿಮ್ಮ *ಹೆಸರು, ಗ್ರಾಮ, ಆಭರಣ ಮತ್ತು ರಿಪೇರಿ/ಕಸ್ಟಮ್ ವಿವರ*ವನ್ನು ಒಂದೇ ಸಂದೇಶದಲ್ಲಿ ಕಳುಹಿಸಿ (ಉದಾ: ರಮೇಶ್, ಕೊಕಟನೂರು, ಚಿನ್ನದ ಸರ ಬೆಸುಗೆ):", None
            return "🛠️ Send your *Name, Village, Ornament & Repair/Custom details* in one message (e.g. Ramesh, Kokatnur, Gold chain solder):", None

        if low in ("4", "track"):
            return ("🔎 ನಿಮ್ಮ ಆರ್ಡರ್ ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ (ಉದಾ: *KJ-1001*):" if lang == "kn" else "🔎 Reply with your Order ID (e.g. *KJ-1001*):"), None

        return _menu_text(lang), None

    # Step: Pick product
    if step == "pick_product":
        prods = db.list_products()
        if clean.isdigit() and 1 <= int(clean) <= len(prods):
            chosen = prods[int(clean) - 1]
            db.save_wa_session(phone, lang, "pick_payment", {"product_id": chosen["id"]})
            pname = chosen["name_kn"] if lang == "kn" else chosen["name_en"]
            if lang == "kn":
                return (
                    f"✅ ಆಯ್ಕೆ: *{pname}* (₹{round(chosen['estimated_total']):,})\n\n"
                    f"ಪಾವತಿ ವಿಧಾನ ಆಯ್ಕೆ ಮಾಡಿ:\n"
                    f"1️⃣ ಅಂಗಡಿಯಲ್ಲಿ ಪಾವತಿ (Pay at Shop)\n"
                    f"2️⃣ ಮುಂಗಡ ಬುಕಿಂಗ್ (Booking with Advance)"
                ), None
            return (
                f"✅ Selected: *{pname}* (Est. ₹{round(chosen['estimated_total']):,})\n\n"
                f"Choose Payment Mode:\n"
                f"1️⃣ Pay at Shop (Reserve now, pay in Kokatnur)\n"
                f"2️⃣ Booking with Advance"
            ), None
        return ("ದಯವಿಟ್ಟು ಸರಿಯಾದ ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ (ಅಥವಾ *0* ಮೆನುಗೆ)." if lang == "kn" else "Please reply with a valid item number (or *0* for menu)."), None

    # Step: Pick payment
    if step == "pick_payment":
        if low in ("1", "2"):
            pay_mode = "advance_booking" if low == "2" else "pay_at_shop"
            data["payment_mode"] = pay_mode
            db.save_wa_session(phone, lang, "enter_customer", data)
            if lang == "kn":
                return "✍️ ಈಗ ನಿಮ್ಮ *ಹೆಸರು, ಗ್ರಾಮ* ಕಳುಹಿಸಿ (ಉದಾ: ಬಸವರಾಜ್ ಪಾಟೀಲ್, ಕೊಕಟನೂರು):", None
            return "✍️ Now reply with your *Full Name, Village/Address* (e.g. Basavaraj Patil, Kokatnur):", None
        return ("*1* (ಅಂಗಡಿಯಲ್ಲಿ ಪಾವತಿ) ಅಥವಾ *2* (ಮುಂಗಡ ಬುಕಿಂಗ್) ಕಳುಹಿಸಿ." if lang == "kn" else "Please reply *1* (Pay at Shop) or *2* (Booking with Advance)."), None

    # Step: Enter name & village -> create real order!
    if step == "enter_customer":
        parts = [p.strip() for p in clean.split(",", 1)]
        cust_name = parts[0] if parts[0] else (sender_name or "WhatsApp Buyer")
        village = parts[1] if len(parts) > 1 and parts[1] else "Kokatnur / Sindagi"
        order = db.create_order(
            customer_name=cust_name,
            phone=phone,
            village_address=village,
            payment_mode=data.get("payment_mode", "pay_at_shop"),
            delivery_mode="shop_pickup",
            advance_amount=2000 if data.get("payment_mode") == "advance_booking" else 0,
            advance_ref="WhatsApp Order",
            items=[{"product_id": data["product_id"], "quantity": 1}],
            notes="Ordered via WhatsApp Chat",
        )
        db.save_wa_session(phone, lang, "menu", {})
        buyer_msg, seller_msg = format_order_messages(order)
        return buyer_msg, seller_msg

    # Step: Repair / custom request -> create real request!
    if step == "repair_details":
        parts = [p.strip() for p in clean.split(",")]
        cust_name = parts[0] if len(parts) >= 1 and parts[0] else (sender_name or "WhatsApp Customer")
        village = parts[1] if len(parts) >= 2 else "Kokatnur"
        ornament = parts[2] if len(parts) >= 3 else "Jewellery Item"
        desc = ", ".join(parts[3:]) if len(parts) >= 4 else clean
        req_row = db.create_custom_repair(
            request_type="repair",
            customer_name=cust_name,
            phone=phone,
            village_address=village,
            ornament_type=ornament,
            metal="22K Gold",
            approx_weight="-",
            payment_mode="pay_at_shop",
            description=desc,
        )
        db.save_wa_session(phone, lang, "menu", {})
        buyer_msg, seller_msg = format_repair_messages(req_row)
        return buyer_msg, seller_msg

    db.save_wa_session(phone, lang, "menu", {})
    return _menu_text(lang), None
