// Static-shell service worker for /app/. Never caches /api/ responses.
const CACHE = "pingdesk-shell-v1";
const SHELL = [
  "/app/",
  "/app/index.html",
  "/app/style.css",
  "/app/manifest.json",
  "/app/icon.svg",
  "/app/favicon.png",
  "/app/icon-192.png",
  "/app/icon-256.png",
  "/app/apple-touch-icon.png",
  "/app/vendor/fonts/IBMPlexSans-Var.woff2",
  "/app/vendor/fonts/IBMPlexMono-400.woff2",
  "/app/vendor/fonts/IBMPlexMono-500.woff2",
  "/app/js/theme-init.js",
  "/app/js/main.js",
  "/app/js/auth.js",
  "/app/js/api.js",
  "/app/js/state.js",
  "/app/js/time.js",
  "/app/js/ui.js",
  "/app/js/cmd.js",
  "/app/js/feed.js",
  "/app/js/alert-detail.js",
  "/app/js/playbooks.js",
  "/app/js/apps.js",
  "/app/js/log.js",
  "/app/js/settings.js",
  "/app/js/settings-access.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()).catch(() => {})
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;
  if (!url.pathname.startsWith("/app/")) return;

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).then((res) => {
        if (res.ok) caches.open(CACHE).then((c) => c.put("/app/index.html", res.clone())).catch(() => {});
        return res;
      }).catch(() => caches.match("/app/index.html"))
    );
    return;
  }

  event.respondWith(
    caches.match(req).then((cached) => {
      const live = fetch(req).then((res) => {
        if (res.ok) caches.open(CACHE).then((c) => c.put(req, res.clone())).catch(() => {});
        return res;
      }).catch(() => cached);
      return cached || live;
    })
  );
});
