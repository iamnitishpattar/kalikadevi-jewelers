# Kalikadevi Jewelers (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್) — Project Plan

> Status: **Requirements & Design Model Studied — Ready for Confirmation to Build**

---

## 1. Shop & Business Details (Confirmed)

| Field | Details |
| :--- | :--- |
| **Shop Name** | Kalikadevi Jewelers (ಕಾಳಿಕಾದೇವಿ ಜ್ಯುವೆಲರ್ಸ್) |
| **Owner** | Umesh Pattar (ಉಮೇಶ್ ಪತ್ತಾರ್) |
| **Phone / Contact** | +91 9980084378 |
| **Address** | Kokatnur, Tq Sindagi, Dist Vijaypura, Karnataka - 586115 |
| **Profession & Services** | Traditional Goldsmiths, Gold & Ornament Sellers, Jewellery Repair, Custom Ornament Making (All types of ornaments — gold, silver, custom & traditional) |
| **Languages** | Bilingual switchable: **English** & **Kannada (ಕನ್ನಡ)** |

---

## 2. Visual Design & Typography (Strictly Modeled on `https://www.westsideelectricalnw.com/`)

Studied directly from the reference website's HTML and stylesheets (`root.css`, `local.css`, `dark.css`, `grid.css`, `animations.css`) — **no extra design flavors added**:

### Exact Fonts
- **Headings (`h1`, `h2`)**: `'Russo One'` (`RussoOne-Regular.ttf`)
- **Body, Lists, Navigation, Buttons, Labels (`.sub`, `h3`)**: `'Barlow'` Regular (400) & Bold (700) (`Barlow-Regular.ttf`, `Barlow-Bold.ttf`)
- **Hero Subtitle (`#hero h2`)**: `'Roboto'`
- **Neon Eyebrow Accent (`.neon` in Dark Mode)**: `'Yellowtail'` (`Yellowtail-Regular.ttf`)
- **Kannada Script Support**: `'Noto Sans Kannada'` appended strictly as fallback after the exact fonts above so English renders identically to the reference website and Kannada renders cleanly.

### Exact Colors & Theme Modes
- **Default Theme**: Dark Mode (`#121212` background, `#181616` cards, `#292929` medium, `#3c3c3c` light) with working **Light / Dark Mode toggle** in the top-right corner (`#ffffff` background & `#292929` text in Light Mode).
- **Exact Accent Colors**: `--primary: #fa2044` and `--primaryDark: #9b021c`.
- **Footer**: `#232323` with angled diagonal top edge.

### Exact Layout Structure
1. **Header & Navigation**: Logo on left, clean top nav links (`Home`, `About`, `Ornaments / Order`, `Services & Repair`, `Track Order`, `Contact`), plus **EN / ಕನ್ನಡ** toggle and Light/Dark mode toggle.
2. **Hero Section (`#hero`)**: Full-bleed dark-overlay hero with `Russo One` headline, `Roboto` subtitle, primary `.button-solid` CTA (with the signature outer 3D border frame / dark-mode glow), and diagonal `.white-clip` + `.red-clip` bottom edge.
3. **4 Staggered Overlapping Cards (`#cards`)**: Overlapping the hero cut — *Gold Ornaments*, *Silver & Pooja*, *Custom Jewellery*, *Gold & Ornament Repair*.
4. **Live Gold & Silver Rate Strip**: Clean live rate bar showing **24K Gold**, **22K Gold**, and **Silver** rates (per 10g & per 1g) with timestamp for buyer transparency and reliability.
5. **About Section (`#about`)**: Editorial section with `.sub` / glowing `.neon` eyebrow, `Russo One` heading, heritage story of Umesh Pattar's goldsmith workshop in Kokatnur, and CTA.
6. **Featured Tiered 3-Card Services (`#services`)**: Left card (Gold & Silver Ornaments), highlighted taller Center card (Custom Bridal & Made-to-Order), Right card (Repair, Polish & Sizing).
7. **Ornaments Showcase & Online Ordering (`#portfolio` + Full Catalog)**:
   - Asymmetric 6-tile showcase grid with angled `--primary` strip.
   - Complete filterable online ordering catalog covering **ALL ornament categories**:
     - Mangalsutra, Necklaces & Haar, Bangles & Kadas, Rings, Earrings & Jhumkas, Chains, Nose Pins, Silver Anklets (Payal), Silver Pooja Items, Kids Ornaments, Custom Designs, and Repair Bookings.
   - Transparent pricing breakdown per item: `(Weight in grams × Live Gold/Silver Rate) + Making Charges = Estimated Total`.
8. **Customer Reviews (`#reviews`)**: 2×2 card grid with 5-star icons.
9. **Owner Qualities Split Section (`#quality`)**: Why choose Kalikadevi Jewelers, signed by **Umesh Pattar — Owner / Master Goldsmith**.
10. **Footer (`#footer`)**: Emblem, quick links, Phone (`9980084378`), Locations (Kokatnur, Sindagi, Vijaypura, Nearby Villages), Mission.

---

## 3. E-Commerce, Ordering & Backend Architecture

### Buyer Flow (Recommended for Village & Local Buyers)
- **No-Signup Quick Checkout**: Buyers simply enter **Name + Phone Number + Village/Address** (no password or complex signup).
- **Order Tracking Without Login**: Buyers receive an Order/Booking ID (e.g., `KJ-1001`) and can check status anytime on the **Track Order** page using their Phone Number or Order ID, plus optional one-tap WhatsApp message to `9980084378`.
- **Two Payment / Booking Options (Confirmed)**:
  1. **Pay at Shop** (Reserve ornament/repair online, pay & collect at Kokatnur shop)
  2. **Booking with Advance** (Reserve ornament/custom order with advance payment commitment / UPI reference / shop advance)

### Owner Admin Panel (For Umesh Pattar)
- Protected owner login (`/admin`) to:
  - View & update **Live Gold & Silver Rates** (auto-fetch live market reference + manual Kokatnur shop rate override).
  - Add/edit ornaments, weights, purity (22K/24K/925 Silver), making charges, and availability.
  - Manage incoming **Online Orders**, **Custom Ornament Requests**, and **Repair Bookings** (update status: `Pending` -> `Confirmed / Advance Received` -> `Crafting` -> `Ready for Pickup/Delivery` -> `Completed`).

### Full-Stack Tech Stack
- **Backend & Database**: **Python (3.15) + FastAPI / Flask + SQLite (`kalikadevi.db`)** — runs natively on this machine (Node.js is not installed), zero external database setup required, REST APIs for live gold/silver rates, ornaments catalog, online orders, custom/repair requests, order tracking, and owner admin panel.
- **Frontend**: Clean responsive HTML/CSS/JS following the **exact CSS structure and fonts** of `westsideelectricalnw.com` (`root.css`, `local.css`, `dark.css`, `grid.css`, `animations.css`) with instant client-side + persisted **English / ಕನ್ನಡ** switching and Light/Dark mode toggle.
- **Custom Images**: AI-generated high-resolution jewellery & goldsmith images saved locally in `static/images/`.
