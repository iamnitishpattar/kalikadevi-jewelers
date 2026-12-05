"""
Zero-cost real-time transactional email helper for Kalikadevi Jewelers.
Supports:
  1. Brevo (free 300 emails/day via HTTPS API)
  2. Resend (free 100 emails/day via HTTPS API)
  3. Gmail SMTP with App Password (free 500 emails/day via stdlib smtplib)

Never raises unhandled exceptions so signup, password reset, and OTP verification never crash.
"""

from __future__ import annotations

import html
import json
import os
import smtplib
import urllib.error
import urllib.request
import uuid
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import db
import infra

_LOG = infra.get_logger("kalikadevi.mailer")


def get_email_config() -> dict[str, str]:
    settings = db.get_all_settings()
    provider = (settings.get("email_provider") or os.environ.get("EMAIL_PROVIDER", "")).strip().lower()
    api_key = (
        settings.get("email_api_key")
        or os.environ.get("BREVO_API_KEY")
        or os.environ.get("RESEND_API_KEY")
        or os.environ.get("SMTP_PASS")
        or ""
    ).strip()
    from_email = (
        settings.get("email_from")
        or os.environ.get("EMAIL_FROM")
        or os.environ.get("SMTP_USER")
        or ""
    ).strip()

    if not provider:
        if os.environ.get("BREVO_API_KEY"):
            provider = "brevo"
        elif os.environ.get("RESEND_API_KEY"):
            provider = "resend"
        elif os.environ.get("SMTP_PASS"):
            provider = "gmail_smtp"
        else:
            provider = "brevo"

    return {
        "provider": provider,
        "api_key": api_key,
        "from_email": from_email,
    }


def is_email_configured() -> bool:
    cfg = get_email_config()
    if cfg["provider"] == "google_script":
        return bool(cfg["from_email"].startswith("https://script.google.com/macros/") and cfg["api_key"])
    if cfg["provider"] == "gmail_smtp":
        return bool(cfg["from_email"] and cfg["api_key"])
    if cfg["provider"] == "resend":
        return bool(cfg["api_key"])
    # Brevo requires both api_key and verified sender email
    return bool(cfg["api_key"] and cfg["from_email"])


def send_email(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    *,
    idempotency_key: str | None = None,
) -> tuple[bool, str]:
    """Send transactional email using configured free provider. Never raises."""
    cfg = get_email_config()
    provider = cfg["provider"]
    api_key = cfg["api_key"]
    from_email = cfg["from_email"]
    dispatch_key = (idempotency_key or uuid.uuid4().hex)[:64]

    if not to_email or "@" not in to_email or len(to_email) > 180 or "\r" in to_email or "\n" in to_email:
        return False, "Invalid recipient email."

    if not api_key:
        return False, "Email service is not configured yet (missing API key / App Password)."

    sender_name = "Kalikadevi Jewelers"

    try:
        if provider == "google_script":
            if not from_email.startswith("https://script.google.com/macros/"):
                return False, "Invalid Apps Script URL (must start with https://script.google.com/macros/)."
            payload = {
                "secret": api_key,
                "to": to_email,
                "subject": subject,
                "html": html_body,
                "text": text_body,
                "name": sender_name,
                "idempotency_key": dispatch_key,
            }
            req = urllib.request.Request(
                from_email,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            status, body_bytes = infra.http_fetch_with_retry(req, timeout=12, attempts=1, idempotent=False)
            raw = body_bytes.decode("utf-8", errors="ignore")
            try:
                parsed = json.loads(raw)
                if parsed.get("ok"):
                    return True, "Sent via Gmail (Apps Script)"
                return False, str(parsed.get("error") or "Apps Script error")[:160]
            except Exception:
                if 200 <= status < 300:
                    return True, "Sent via Google Apps Script"
                return False, f"Apps Script HTTP {status}"

        if provider == "brevo":
            if not from_email:
                return False, "Sender email address is required for Brevo."
            payload = {
                "sender": {"name": sender_name, "email": from_email},
                "to": [{"email": to_email}],
                "subject": subject,
                "htmlContent": html_body,
                "textContent": text_body,
            }
            req = urllib.request.Request(
                "https://api.brevo.com/v3/smtp/email",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "api-key": api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                method="POST",
            )
            status, _ = infra.http_fetch_with_retry(req, timeout=8, attempts=1, idempotent=False)
            if 200 <= status < 300:
                return True, "Sent via Brevo"
            return False, f"Brevo HTTP {status}"

        if provider == "resend":
            sender = f"{sender_name} <{from_email}>" if from_email else "Kalikadevi Jewelers <onboarding@resend.dev>"
            payload = {
                "from": sender,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            }
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Idempotency-Key": dispatch_key,
                },
                method="POST",
            )
            status, _ = infra.http_fetch_with_retry(req, timeout=8, attempts=2, idempotent=True)
            if 200 <= status < 300:
                return True, "Sent via Resend"
            return False, f"Resend HTTP {status}"

        if provider == "gmail_smtp":
            if not from_email:
                return False, "Gmail address is required for Gmail SMTP."
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = f"{sender_name} <{from_email}>"
            msg["To"] = to_email
            msg.attach(MIMEText(text_body, "plain", "utf-8"))
            msg.attach(MIMEText(html_body, "html", "utf-8"))

            clean_pass = api_key.replace(" ", "")
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8) as server:
                server.login(from_email, clean_pass)
                server.sendmail(from_email, [to_email], msg.as_string())
            return True, "Sent via Gmail SMTP"

        return False, f"Unknown email provider: {provider}"

    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read(512).decode("utf-8", errors="ignore")[:180]
        except Exception:
            err_body = str(exc)
        _LOG.warning("Email HTTP failure", extra={"extra_data": {"provider": provider, "status": exc.code}})
        return False, f"Provider HTTP {exc.code}: {err_body}"
    except Exception as exc:
        _LOG.warning("Email dispatch error", extra={"extra_data": {"provider": provider, "err": str(exc)[:160]}})
        return False, f"Email dispatch error: {str(exc)[:160]}"


def _branded_email_shell(title: str, inner_html: str) -> str:
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#121212;color:#ffffff;font-family:Arial,Helvetica,sans-serif;">
  <div style="max-width:540px;margin:0 auto;background:#181616;border:1px solid #fa2044;padding:28px;">
    <div style="border-bottom:2px solid #9b021c;padding-bottom:14px;margin-bottom:20px;">
      <div style="font-size:18px;font-weight:700;letter-spacing:1.2px;color:#ffffff;">KALIKADEVI JEWELERS</div>
      <div style="font-size:11px;letter-spacing:1.5px;color:#fa2044;text-transform:uppercase;margin-top:4px;">Umesh Pattar &bull; Kokatnur, Karnataka</div>
    </div>
    <h2 style="margin:0 0 14px;font-size:20px;color:#ffffff;">{safe_title}</h2>
    {inner_html}
    <p style="margin:24px 0 0;padding-top:14px;border-top:1px solid #333;font-size:12px;color:#aaaaaa;">
      Kalikadevi Jewelers, Kokatnur, Tq. Sindagi, Dist. Vijayapura, Karnataka - 586112
    </p>
  </div>
</body>
</html>"""


def send_password_reset_email(to_email: str, full_name: str, reset_url: str, lang: str = "en") -> tuple[bool, str]:
    safe_name = html.escape(full_name or "Customer")
    safe_url = html.escape(reset_url, quote=True)
    if lang == "kn":
        subject = "Kalikadevi Jewelers - ಪಾಸ್‌ವರ್ಡ್ ಮರುಹೊಂದಿಸುವ ಲಿಂಕ್"
        inner = f"""
        <p style="color:#e0e0e0;line-height:1.6;">ನಮಸ್ಕಾರ {safe_name},</p>
        <p style="color:#e0e0e0;line-height:1.6;">ನಿಮ್ಮ Kalikadevi Jewelers ಖಾತೆಯ ಪಾಸ್‌ವರ್ಡ್ ಅನ್ನು ಮರುಹೊಂದಿಸಲು ಕೆಳಗಿನ ಬಟನ್ ಒತ್ತಿರಿ. ಈ ಲಿಂಕ್ 30 ನಿಮಿಷಗಳವರೆಗೆ ಮಾನ್ಯವಾಗಿರುತ್ತದೆ.</p>
        <p style="margin:24px 0;">
          <a href="{safe_url}" style="display:inline-block;background:#9b021c;color:#ffffff;padding:12px 24px;text-decoration:none;font-weight:700;letter-spacing:0.8px;border:1px solid #fa2044;">ಪಾಸ್‌ವರ್ಡ್ ಮರುಹೊಂದಿಸಿ</a>
        </p>
        <p style="color:#aaaaaa;font-size:12px;word-break:break-all;">ಲಿಂಕ್: {safe_url}</p>
        """
        text = f"ನಮಸ್ಕಾರ {full_name},\n\nಪಾಸ್‌ವರ್ಡ್ ಮರುಹೊಂದಿಸಲು ಈ ಲಿಂಕ್ ತೆರೆಯಿರಿ (30 ನಿಮಿಷಗಳಲ್ಲಿ ಅವಧಿ ಮುಗಿಯುತ್ತದೆ):\n{reset_url}\n"
    else:
        subject = "Kalikadevi Jewelers - Reset Your Password"
        inner = f"""
        <p style="color:#e0e0e0;line-height:1.6;">Namaste {safe_name},</p>
        <p style="color:#e0e0e0;line-height:1.6;">We received a request to reset the password for your Kalikadevi Jewelers account. Click the button below to choose a new password. This link expires in 30 minutes.</p>
        <p style="margin:24px 0;">
          <a href="{safe_url}" style="display:inline-block;background:#9b021c;color:#ffffff;padding:12px 24px;text-decoration:none;font-weight:700;letter-spacing:0.8px;border:1px solid #fa2044;">Reset Password</a>
        </p>
        <p style="color:#aaaaaa;font-size:12px;word-break:break-all;">Direct link: {safe_url}</p>
        <p style="color:#aaaaaa;font-size:12px;">If you did not request this, you can safely ignore this email.</p>
        """
        text = f"Namaste {full_name},\n\nOpen this link to reset your Kalikadevi Jewelers password (valid for 30 minutes):\n{reset_url}\n"
    return send_email(to_email, subject, _branded_email_shell(subject, inner), text)


def send_verification_otp_email(to_email: str, full_name: str, otp: str, lang: str = "en") -> tuple[bool, str]:
    safe_name = html.escape(full_name or "Customer")
    safe_otp = html.escape(otp)
    if lang == "kn":
        subject = "Kalikadevi Jewelers - ಇಮೇಲ್ ಪರಿಶೀಲನೆ OTP"
        inner = f"""
        <p style="color:#e0e0e0;line-height:1.6;">ನಮಸ್ಕಾರ {safe_name},</p>
        <p style="color:#e0e0e0;line-height:1.6;">ನಿಮ್ಮ ಇಮೇಲ್ ಪರಿಶೀಲಿಸಲು ಕೆಳಗಿನ 6-ಅಂಕಿಯ OTP ಬಳಸಿ (15 ನಿಮಿಷ ಮಾನ್ಯತೆ):</p>
        <div style="margin:20px 0;padding:16px;background:#121212;border:1px solid #fa2044;font-size:28px;font-weight:700;letter-spacing:6px;text-align:center;color:#ffffff;">{safe_otp}</div>
        """
        text = f"ನಮಸ್ಕಾರ {full_name},\n\nನಿಮ್ಮ Kalikadevi Jewelers ಇಮೇಲ್ OTP: {otp} (15 ನಿಮಿಷ ಮಾನ್ಯತೆ)\n"
    else:
        subject = "Kalikadevi Jewelers - Email Verification OTP"
        inner = f"""
        <p style="color:#e0e0e0;line-height:1.6;">Namaste {safe_name},</p>
        <p style="color:#e0e0e0;line-height:1.6;">Use this 6-digit OTP to verify your email address on Kalikadevi Jewelers (valid for 15 minutes):</p>
        <div style="margin:20px 0;padding:16px;background:#121212;border:1px solid #fa2044;font-size:28px;font-weight:700;letter-spacing:6px;text-align:center;color:#ffffff;">{safe_otp}</div>
        """
        text = f"Namaste {full_name},\n\nYour Kalikadevi Jewelers email OTP is: {otp} (valid for 15 minutes)\n"
    return send_email(to_email, subject, _branded_email_shell(subject, inner), text)
