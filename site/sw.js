// FPL Lab: keep the app and its last data available offline; always try the network first for fresh data
const CACHE = "fpl-lab-v19";
const CORE = ["./", "index.html", "manifest.json", "favicon-32-v2.png", "icon-192-v2.png", "icon-512-v2.png", "apple-touch-icon-v2.png", "fonts/archivo-latin.woff2"];
// The planner's solver (3.7 MB) has its own copy, kept from release to release. The name ends in a fingerprint of the
// files in vendor/: when they change, .github/check_site.py says what to put here. Don't keep app code in vendor/.
const SOLVER = "fpl-lab-solver-593ec9bb";
// "no-cache" = check with the site that the browser's stored copy is still the latest, so a release shows on the next visit
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE.map(u => new Request(u, {cache: "no-cache"})))).then(() => self.skipWaiting())); });
// Clear old releases only: names starting "fpl-lab-". The app's own copy of the last good data ("fpllab-data") must stay.
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith("fpl-lab-") && k !== CACHE && k !== SOLVER).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (/\/(live|data)\.json$/.test(u.pathname)) return;   // live scores are never served stale; the app keeps its own copy of the numbers and says when it falls back to it
  if (u.pathname.includes("/vendor/")) {          // the solver: use the saved copy, download it only once
    e.respondWith(caches.open(SOLVER).then(c => c.match(e.request, {ignoreSearch: true}).then(hit => hit || fetch(e.request).then(r => {
      if (r.ok) c.put(e.request, r.clone()).catch(() => {});
      return r;
    }))).catch(() => fetch(e.request)));
    return;
  }
  const page = e.request.mode === "navigate";
  e.respondWith((page ? fetch(e.request, {cache: "no-cache"}) : fetch(e.request)).then(r => { if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); } return r; })
    .catch(() => caches.match(e.request, {ignoreSearch: true})));
});
