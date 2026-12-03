# Deployment & Automatic WhatsApp Setup Guide — Kalikadevi Jewelers

This project is deployment-ready (`render.yaml`, `Procfile`, `requirements.txt`, `.gitignore`).

---

## Step 1: Host the App on Public HTTPS (Render — Free Tier)
1. Push this folder (`Kalikadevi Jewelers`) to a GitHub repository.
2. Go to **https://dashboard.render.com** → **New +** → **Blueprint** (or **Web Service**) and select your repository.
3. Render automatically reads `render.yaml` (`pip install -r requirements.txt` and `uvicorn main:app --host 0.0.0.0 --port $PORT`).
4. Once deployed, copy your HTTPS URL (for example: `https://kalikadevi-jewelers.onrender.com`).

> Tip: In `/admin` (default PIN `9980`), you can change `KALIKADEVI_ADMIN_PIN` in Render Environment Variables anytime.

---

## Step 2: Get Meta WhatsApp Cloud API Credentials (Free Sandbox / Business)
1. Sign in at **https://developers.facebook.com/** and click **My Apps → Create App → Business** (or connect an existing Business Portfolio).
2. Add the **WhatsApp** product to your app and open **WhatsApp → API Setup**.
3. Copy these two values shown on that screen:
   - **Temporary / Permanent Access Token** (`WHATSAPP_TOKEN`)
   - **Phone Number ID** (`WHATSAPP_PHONE_ID`)

> Note: Meta's free test number lets you test immediately with up to 5 verified recipient numbers. For live customers in Kokatnur/Sindagi, generate a permanent System User token in Meta Business Settings and attach your dedicated business phone number (a number not logged into the regular WhatsApp mobile app).

---

## Step 3: Connect Credentials & Webhook
1. Open `https://your-domain/admin` (PIN: `9980`).
2. Under **WhatsApp Storefront & Notifications**:
   - Paste **Meta WhatsApp Access Token**
   - Paste **Meta Phone Number ID**
   - Keep **Webhook Verify Token** as `kalikadevi9980` (or set your own)
   - Keep **Seller WhatsApp Number** as `919980084378`
   - Click **Save WhatsApp Settings**, then click **Send Test WhatsApp to Seller** to verify delivery.
3. Back in **Meta Developer Dashboard → WhatsApp → Configuration → Webhook → Edit**:
   - **Callback URL**: `https://your-domain/api/whatsapp/webhook`
   - **Verify Token**: `kalikadevi9980`
   - Click **Verify and Save**, then subscribe to **`messages`**.

Once subscribed, every incoming WhatsApp message from buyers is handled automatically by the bilingual English/Kannada ordering bot, and both buyer & seller (`9980084378`) receive automatic background WhatsApp confirmations on orders and repairs.
