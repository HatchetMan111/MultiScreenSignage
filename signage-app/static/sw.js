/*
 * MultiScreenSignage – Service Worker für den Player (Offline-Verhalten: online-only).
 *
 * Zweck:
 *  - PWA-Installierbarkeit ("Zum Home-Bildschirm hinzufügen") im Secure Context
 *    (HTTPS oder localhost; im LAN-HTTP greift kein Service Worker).
 *  - App-Shell (Player-Seite + Icons + Manifest) offline aus dem Cache laden,
 *    damit statt einer weißen Seite eine klare Offline-Meldung erscheint.
 *  - Live-Inhalte (/api/player/next*) werden NIE gecacht – ein Digital-Signage-
 *    Player darf keine veralteten Slides als "live" ausgeben.
 */
const CACHE_VERSION = "signage-shell-v2";
const SHELL_URLS = [
  "/player",
  "/player/manifest.webmanifest",
  "/static/icon-192.png",
  "/static/icon-512.png",
  "/static/icon-maskable-512.png",
  "/static/apple-touch-icon-180.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => cache.addAll(SHELL_URLS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE_VERSION).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // API-Aufrufe: network-only. Bei Verbindungsfehler liefert der SW eine klare
  // JSON-Antwort, damit die Player-Logik "offline" anzeigen kann.
  if (url.pathname.startsWith("/api/player/next")) {
    event.respondWith(
      fetch(request).catch(() =>
        new Response(JSON.stringify({ offline: true, error: "Keine Verbindung zum Signage-Server" }), {
          status: 503,
          headers: { "Content-Type": "application/json" },
        })
      )
    );
    return;
  }
  if (url.pathname.startsWith("/api/")) return;

  // Player-Seiten (/player, /player/<id>): network-first, Cache-Fallback.
  if (url.pathname === "/player" || url.pathname.startsWith("/player/")) {
    if (url.pathname === "/player/sw.js") return;
    if (url.pathname.endsWith("/manifest.webmanifest")) {
      event.respondWith(
        fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        }).catch(() => caches.match(request))
      );
      return;
    }
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(async () => {
          const cached = await caches.match(request);
          if (cached) return cached;
          const shell = await caches.match("/player");
          if (shell) return shell;
          return new Response("<!doctype html><meta charset='utf-8'><title>Offline</title><body style='font-family:system-ui;background:#000;color:#fff;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center;padding:2rem'><div><h1>Keine Verbindung</h1><p>Der Signage-Server ist gerade nicht erreichbar.</p></div>", {
            status: 200,
            headers: { "Content-Type": "text/html; charset=utf-8" },
          });
        })
    );
    return;
  }

  // Icons/Assets der App-Shell: cache-first mit Hintergrund-Update.
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(request).then((cached) => {
        const network = fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        }).catch(() => cached);
        return cached || network;
      })
    );
  }
});
