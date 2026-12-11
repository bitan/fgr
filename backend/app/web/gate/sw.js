/* FaceGate gate service worker.
 *
 * Caches only the app shell. Every API call goes to the network: a cached
 * verification decision would be a fabricated one, and camera pages must never
 * be served stale. Bump CACHE when the shell changes.
 */

const CACHE = "facegate-gate-v3";
const SHELL = [
  "/gate/",
  "/gate/gate.css?v=2",
  "/gate/gate.js?v=3",
  "/gate/manifest.webmanifest",
  "/gate/icon-192.png",
  "/gate/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)),
    )),
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/v1/")) return;

  event.respondWith(
    caches.match(request).then((cached) => cached || fetch(request).then((response) => {
      if (response.ok && url.pathname.startsWith("/gate/")) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    })),
  );
});
