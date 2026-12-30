/* StudyFlow Service Worker — Secure, Static-Only Caching & Offline Fallback.
 *
 * Security rules:
 * - NEVER cache POST/non-GET requests.
 * - NEVER cache cross-origin responses (respects CSP `connect-src 'self'`).
 * - NEVER cache authenticated HTML pages, auth routes (/login, /register, /logout),
 *   CSRF tokens, /health, or private JSON endpoints (/progress/data, /focus/data).
 * - Navigation requests are strictly network-only with cached /offline fallback.
 * - Only safe, same-origin static assets (CSS, JS, icons, manifest, /offline)
 *   are stored in Cache Storage.
 */

const CACHE_NAME = "studyflow-static-v2";
const OFFLINE_URL = "/offline";

const PRECACHE_ASSETS = [
  OFFLINE_URL,
  "/manifest.json",
  "/static/css/style.css?v=7",
  "/static/js/app.js?v=8",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png",
];

function isSafeStaticAsset(url) {
  if (url.origin !== self.location.origin) return false;
  if (url.pathname === "/manifest.json") return true;
  if (url.pathname.startsWith("/static/")) return true;
  return false;
}

function isIconAsset(url) {
  return url.origin === self.location.origin && url.pathname.startsWith("/static/icons/");
}

function isCacheableResponse(response) {
  if (!response || !response.ok || response.status !== 200) return false;
  if (response.type !== "basic") return false;
  const cacheControl = (response.headers.get("Cache-Control") || "").toLowerCase();
  if (cacheControl.includes("no-store")) return false;
  return true;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("studyflow-") && key !== CACHE_NAME)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

async function buildOfflineFallbackResponse() {
  const headers = new Headers({
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
  });
  const cached = await caches.match(OFFLINE_URL);
  if (cached) {
    const body = await cached.text();
    for (const name of ["Content-Security-Policy", "X-Content-Type-Options", "Referrer-Policy"]) {
      const value = cached.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(body, {
      status: 503,
      statusText: "Service Unavailable",
      headers,
    });
  }
  headers.set("Content-Type", "text/plain; charset=utf-8");
  return new Response("You are offline. Please reconnect and try again.", {
    status: 503,
    statusText: "Service Unavailable",
    headers,
  });
}

self.addEventListener("fetch", (event) => {
  const { request } = event;

  // Never intercept or cache non-GET requests (POST, PUT, DELETE, etc.).
  if (request.method !== "GET") return;

  const url = new URL(request.url);

  // Never intercept cross-origin requests (keeps CSP connect-src 'self' strict).
  if (url.origin !== self.location.origin) return;

  // Never cache navigation HTML (authenticated pages, login/register, CSRF tokens).
  // Bypass the HTTP cache on navigation so retries always hit the live server, and
  // serve the precached /offline fallback with strict no-store headers on failure.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request, { cache: "no-store" }).catch(() => buildOfflineFallbackResponse())
    );
    return;
  }

  // Strictly ignore /sw.js, /health, /progress/data, /focus/data, and any dynamic endpoint.
  if (!isSafeStaticAsset(url)) return;

  // Cache-first for immutable app icons.
  if (isIconAsset(url)) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (isCacheableResponse(response)) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
    return;
  }

  // Stale-while-revalidate for safe same-origin CSS, JS, and manifest.json.
  event.respondWith(
    caches.match(request).then((cached) => {
      const networkFetch = fetch(request)
        .then((response) => {
          if (isCacheableResponse(response)) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => cached);

      return cached || networkFetch;
    })
  );
});
