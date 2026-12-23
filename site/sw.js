// FPL Lab: keep the app and its last data available offline; always try the network first for fresh data
const CACHE = "fpl-lab-v17";
const KEEP = [CACHE, "fpllab-data", "fpl-lab-solver"];   // the app's copy of the last good numbers, and the solver's files, survive an app update
const CORE = ["./", "index.html", "manifest.json", "favicon-32-v2.png", "icon-192-v2.png", "icon-512-v2.png", "apple-touch-icon-v2.png", "fonts/archivo-latin.woff2"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => !KEEP.includes(k)).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname.endsWith("live.json")) return;   // live scores are never served stale
  e.respondWith(fetch(e.request).then(r => { if (r.ok) { const copy = r.clone(); caches.open(u.pathname.includes("/vendor/") ? "fpl-lab-solver" : CACHE).then(c => c.put(e.request, copy)); } return r; })
    .catch(() => caches.match(e.request, {ignoreSearch: true})));
});
