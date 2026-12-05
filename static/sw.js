// Kalikadevi Gold PWA Service Worker
// Caches ONLY static shell assets & renders a bilingual offline screen when offline.
// NEVER caches /admin, /account, /login, /signup, /forgot-password, /reset-password, or /api/* responses.

const CACHE_NAME = "kj-static-v20261205a";

const PRECACHE_ASSETS = [
    "/static/images/app-icon-192.png",
    "/static/images/app-icon-512.png",
    "/static/images/apple-touch-icon.png",
    "/static/images/logo.svg",
    "/static/images/gem.svg",
    "/static/css/shop.css?v=20261205a",
    "/static/js/app.js?v=20261205a",
];

const PRIVATE_PREFIXES = [
    "/admin",
    "/account",
    "/login",
    "/signup",
    "/forgot-password",
    "/reset-password",
    "/logout",
    "/set-lang",
    "/api/",
];

const OFFLINE_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#121212">
<title>Kalikadevi Gold — Offline</title>
<style>
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #121212; color: #f5f5f5; display: flex; min-height: 100vh; align-items: center; justify-content: center; padding: 24px; text-align: center; }
  .card { max-width: 420px; background: #181616; border: 1px solid #333; border-radius: 14px; padding: 32px 24px; box-shadow: 0 12px 32px rgba(0,0,0,0.45); }
  img { width: 88px; height: 88px; border-radius: 20px; margin-bottom: 16px; }
  h1 { font-size: 1.35rem; margin: 0 0 8px; color: #fff; }
  p { color: #b9b9b9; font-size: 0.95rem; line-height: 1.5; margin: 0 0 18px; }
  .kn { color: #e8ba44; font-size: 0.9rem; margin-bottom: 20px; }
  .btn { display: inline-block; background: #fa2044; color: #fff; border: none; border-radius: 8px; padding: 11px 22px; font-weight: 700; cursor: pointer; font-size: 0.95rem; text-decoration: none; }
</style>
</head>
<body>
  <div class="card">
    <img src="/static/images/app-icon-192.png" alt="Kalikadevi Gold">
    <h1>You are offline</h1>
    <p>Please check your internet connection to view live gold &amp; silver rates or submit orders.</p>
    <p class="kn">ಇಂಟರ್ನೆಟ್ ಸಂಪರ್ಕವಿಲ್ಲ. ಲೈವ್ ಚಿನ್ನ ಮತ್ತು ಬೆಳ್ಳಿ ದರಗಳನ್ನು ನೋಡಲು ದಯವಿಟ್ಟು ಆನ್‌ಲೈನ್‌ಗೆ ಬನ್ನಿ.</p>
    <button class="btn" type="button" onclick="window.location.reload()">Try Again / ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ</button>
  </div>
</body>
</html>`;

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_ASSETS))
    );
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(
                keys
                    .filter((k) => k.startsWith("kj-static-") && k !== CACHE_NAME)
                    .map((k) => caches.delete(k))
            )
        ).then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    const req = event.request;
    if (req.method !== "GET") return;

    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;

    if (
        url.pathname === "/sw.js" ||
        url.pathname === "/manifest.webmanifest" ||
        url.pathname === "/health" ||
        PRIVATE_PREFIXES.some(
            (p) => url.pathname === p || url.pathname.startsWith(p + "/") || (p.endsWith("/") && url.pathname.startsWith(p))
        )
    ) {
        return;
    }

    if (url.pathname.startsWith("/static/")) {
        event.respondWith(
            caches.open(CACHE_NAME).then((cache) =>
                cache.match(req).then((cached) => {
                    if (cached) {
                        fetch(req)
                            .then((res) => {
                                if (res && res.ok && res.type === "basic") {
                                    cache.put(req, res.clone());
                                }
                            })
                            .catch(() => {});
                        return cached;
                    }
                    return fetch(req).then((res) => {
                        if (res && res.ok && res.type === "basic") {
                            cache.put(req, res.clone());
                        }
                        return res;
                    });
                })
            )
        );
        return;
    }

    if (req.mode === "navigate") {
        event.respondWith(
            fetch(req).catch(
                () =>
                    new Response(OFFLINE_HTML, {
                        status: 200,
                        headers: {
                            "Content-Type": "text/html; charset=utf-8",
                            "Cache-Control": "no-store",
                        },
                    })
            )
        );
    }
});
