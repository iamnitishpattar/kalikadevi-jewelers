# Deployment, Free Standalone Domain (Option 2) & Automatic WhatsApp Guide

This setup keeps **Kalikadevi Jewelers** online smoothly on ₹0 free tiers without crashing or losing orders.

---

## Step 1: Create a Free Permanent Database (Neon PostgreSQL)
*(Prevents orders & rates from resetting when free hosting containers restart.)*
1. Sign up free at **https://neon.tech** (using GitHub).
2. Create a project named **`kalikadevi-jewelers`**.
3. Copy the **Connection String** (starts with `postgresql://...`).

---

## Step 2: Deploy the App on Render (Free HTTPS Host)
1. Push this repo (`iamnitishpattar/kalikadevi-jewelers`) to GitHub.
2. Go to **https://dashboard.render.com** → **New +** → **Web Service** → select **`kalikadevi-jewelers`**.
3. Render reads `render.yaml` automatically:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
4. Add Environment Variables:
   - `KALIKADEVI_ADMIN_PIN` = `9980` (or your preferred PIN)
   - `DATABASE_URL` = *(paste your Neon `postgresql://...` connection string)*
5. Click **Create Web Service**. Once live, copy your Render hostname (e.g., `kalikadevijewelers.onrender.com`).

---

## Step 3: Get Your Free Standalone Domain (Option 2 — No Student Pack Needed)

Choose **either** **DigitalPlat** or **ClouDNS** (both are free and work with Cloudflare SSL):

### Option 2A — DigitalPlat FreeDomain (`.dpdns.org` / `.qzz.io` / `.us.kg`)
1. Open **https://dash.domain.digitalplat.org** and sign in with your normal **GitHub account**.
2. Register **`kalikadevijewelers.dpdns.org`** (or `kalikadevijewelers.qzz.io`).
3. Create a free account at **https://dash.cloudflare.com** → **Add a site** → enter `kalikadevijewelers.dpdns.org` → select **Free Plan**.
4. Copy the 2 Cloudflare nameservers shown (e.g., `*.ns.cloudflare.com`) and paste them into DigitalPlat's DNS/Nameserver settings for your domain.
5. Wait a few minutes until Cloudflare shows **Active**.

### Option 2B — ClouDNS Free Plan (`.cloudns.in` / `.cloudns.org`)
1. Sign up free at **https://www.cloudns.net/**.
2. Create a free DNS zone like **`kalikadevijewelers.cloudns.in`**.
3. Inside ClouDNS DNS records, add a **CNAME** record pointing `@` (or `www`) to `kalikadevijewelers.onrender.com`.

### Connect Your Custom Domain to Render
1. In **Render → Your Service → Settings → Custom Domains**, add **`kalikadevijewelers.dpdns.org`** (or `.cloudns.in`).
2. In **Cloudflare DNS** (if using DigitalPlat), add a **CNAME** record:
   - **Name**: `@` (and `www`)
   - **Target**: `kalikadevijewelers.onrender.com`
   - **Proxy status**: **DNS only** (grey cloud) while Render verifies SSL, then optionally Proxied (orange cloud) with SSL mode **Full (strict)**.
3. Render automatically issues a free **HTTPS SSL certificate** for your custom domain!

---

## Step 4: Keep Free Hosting Awake 24/7 (Zero Sleep Delay)
1. Create a free account at **https://uptimerobot.com**.
2. Add a new **HTTP(s) Monitor** pointing to `https://your-custom-domain/health` every **5 minutes**.
3. This keeps your free Render service warm and responsive all day for Kokatnur/Sindagi buyers and WhatsApp webhooks.

---

## Step 5: Enable Automatic Background WhatsApp
1. Sign in at **https://developers.facebook.com/** → **My Apps → Create App → Business** → add **WhatsApp**.
2. In **WhatsApp → API Setup**, copy your **Access Token** and **Phone Number ID**.
3. Open `https://your-custom-domain/admin` (PIN: `9980`), paste both values under **WhatsApp Storefront & Notifications**, click **Save WhatsApp Settings**, and click **Send Test WhatsApp to Seller**.
4. In Meta **WhatsApp → Configuration → Webhook**:
   - **Callback URL**: `https://your-custom-domain/api/whatsapp/webhook`
   - **Verify Token**: `kalikadevi9980`
   - Click **Verify and Save** and subscribe to **`messages`**.
