/* IC-DMS Service Worker: App Shell Caching ONLY (Never caches private documents or /api/*) */

const CACHE_VERSION = "ic-dms-shell-v3";
const SHELL_ASSETS = [
  "/",
  "/offline",
  "/manifest.webmanifest",
  "/static/css/styles.css",
  "/static/js/api.js",
  "/static/js/auth.js",
  "/static/js/offline-db.js",
  "/static/js/dashboard.js",
  "/static/vendor/pdfjs/pdf.min.js",
  "/static/vendor/pdfjs/pdf.worker.min.js",
  "/static/icons/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then(async (cache) => {
      // Cache each shell asset individually so one redirect/auth hiccup never aborts install
      await Promise.allSettled(
        SHELL_ASSETS.map(async (url) => {
          try {
            const response = await fetch(url, { credentials: "same-origin" });
            if (response.ok && response.type === "basic" && !response.redirected) {
              await cache.put(url, response);
            }
          } catch (_err) {
            // Ignore unreachable asset during install
          }
        })
      );
    })
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_VERSION)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
  if (event.data && event.data.type === "CACHE_DASHBOARD_SHELL") {
    event.waitUntil(
      caches.open(CACHE_VERSION).then(async (cache) => {
        try {
          const response = await fetch("/", { credentials: "same-origin" });
          if (response.ok && !response.redirected) {
            await cache.put("/", response);
          }
        } catch (_err) {
          // Offline or unauthenticated
        }
      })
    );
  }
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // Only handle same-origin GET requests
  if (request.method !== "GET" || url.origin !== self.location.origin) {
    return;
  }

  // SECURITY: Never cache API calls or private document downloads in Cache Storage
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  // For HTML navigation requests: network-first, fall back to cached shell or /offline
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          // Update cached dashboard shell only when we get a real non-redirected 200 HTML response
          if (response.ok && !response.redirected && url.pathname === "/") {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put("/", copy));
          }
          return response;
        })
        .catch(async () => {
          const cachedExact = await caches.match(request.url);
          if (cachedExact) return cachedExact;
          const cachedRoot = await caches.match("/");
          if (cachedRoot) return cachedRoot;
          const offlineFallback = await caches.match("/offline");
          if (offlineFallback) return offlineFallback;
          return new Response("You are offline. Reconnect to load IC-DMS.", {
            status: 503,
            headers: { "Content-Type": "text/plain" },
          });
        })
    );
    return;
  }

  // For static shell assets: cache-first with background refresh
  if (
    url.pathname.startsWith("/static/") ||
    url.pathname === "/manifest.webmanifest"
  ) {
    event.respondWith(
      caches.match(request).then((cached) => {
        const networkFetch = fetch(request)
          .then((response) => {
            if (response.ok && response.type === "basic") {
              const copy = response.clone();
              caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
            }
            return response;
          })
          .catch(() => cached);
        return cached || networkFetch;
      })
    );
  }
});
