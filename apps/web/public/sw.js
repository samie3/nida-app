/* nida service worker — offline shell + fast static assets. Never caches API data or pages with
 * personal data: navigations always go to the network first and only fall back to /offline.html.
 * Bump VERSION to drop old caches. Registered only in production builds (src/components/pwa/pwa.tsx). */
const VERSION = "nida-v2";
const SHELL = ["/offline.html", "/go-targets.json", "/icon.svg", "/icons/icon-192.png", "/icons/icon-512.png", "/manifest.webmanifest"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  if (event.data === "skip-waiting") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // API calls, auth and live data: always the network, never stored.
  if (url.pathname.startsWith("/api/")) return;
  // The two copies' addresses: fresh when this copy is up, the saved copy when it is not.
  if (url.pathname === "/go-targets.json") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put("/go-targets.json", copy));
          }
          return res;
        })
        .catch(() => caches.match("/go-targets.json")),
    );
    return;
  }

  // Page navigations: network first; offline -> the offline screen.
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match("/offline.html")));
    return;
  }

  // Hashed Next.js build files and icons never change: cache first.
  if (url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/icons/") || url.pathname === "/icon.svg") {
    event.respondWith(
      caches.match(req).then(
        (hit) =>
          hit ||
          fetch(req).then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(VERSION).then((c) => c.put(req, copy));
            }
            return res;
          }),
      ),
    );
  }
});
