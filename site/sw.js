// FPL Lab: keep the app and its last data available offline; always try the network first for fresh data
const CACHE = "fpl-lab-v28";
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
  if (/\/(live|data|matches|ranksample)\.json$/.test(u.pathname)) return;   // live scores are never served stale; the app keeps its own copy of the numbers and says when it falls back to it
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

/* ---------- notifications (push/) ---------- */
// Nothing here runs until someone turns notifications on in Settings. The app leaves a note (device.json) in its own cache:
// the squad, our captain pick and the sign-up. The deadline reminder is finished here, on the device, from that note, so
// the notification service never needs to know the captain or, for this, the squad.
const NOTES = "fpllab-push", PAGE = /^(\?(n=1|p=\d{1,6}))?#[a-z]+$/;
const readNote = () => caches.open(NOTES).then(c => c.match("device.json")).then(r => r ? r.json() : null).catch(() => null);
const within = (p, ms) => Promise.race([p.catch(() => null), new Promise(r => setTimeout(r, ms, null))]);
const PLAIN = {title: "FPL Lab", body: "Open FPL Lab to see what’s new.", tag: "fpllab-other", data: {page: "?n=1#week"}};
async function deadlineNote(m){
  const d = m.data, at = Date.parse(d.at), left = at - Date.now();
  if (!Number.isFinite(at)) return m;
  if (left <= 0) return {...m, title: `The GW${d.gw} deadline has passed`, body: "Your team is locked in. Good luck."};
  const mins = Math.max(5, Math.round(left / 300000) * 5), h = Math.round(left / 3600000);
  // the message may have waited for the phone to wake up, so the time left is worked out again
  // (the service's own wording is in UK time; here it's the phone's, like the rest of the message)
  const day = t => new Date(t).toDateString(), hm = new Date(at).toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"});
  const when = left < 55 * 60000 ? `in ${mins} minutes` : h <= 10 ? `in ${h} hour${h === 1 ? "" : "s"}` : day(at) === day(Date.now()) ? `today at ${hm}` : day(at) === day(Date.now() + 864e5) ? `tomorrow at ${hm}` : `on ${new Date(at).toLocaleDateString("en-GB", {weekday: "long"})} at ${hm}`;
  const title = `GW${d.gw} deadline ${when}`;
  const time = new Date(at).toLocaleString("en-GB", {weekday: "long", hour: "2-digit", minute: "2-digit"});
  const me = await readNote();
  if (!me || me.gw !== d.gw || !Array.isArray(me.ids) || !me.ids.length) return {...m, title, body: `Closes ${time}. Check your captain, your transfers and anyone flagged.`};
  const news = await within(fetch("news.json", {cache: "no-cache"}).then(r => r.ok ? r.json() : null), 4000);
  const fresh = news && news.out && news.next_gw === d.gw && Date.now() - Date.parse(news.generated) < 24 * 3600000, out = fresh ? news.out : {};
  const bad = me.ids.filter(id => out[id]).map(id => out[id]).sort((a, b) => a[1] - b[1]);
  const flagged = bad.slice(0, 4).map(x => `${x[0]} (${x[1] ? x[1] + "%" : "out"})`).join(", ") + (bad.length > 4 ? ` and ${bad.length - 4} more` : "");
  const cap = me.cap && !out[me.cap.id] ? `Our captain pick from your team: ${me.cap.n}. ` : "";
  return {...m, title, body: `Closes ${time}. ${cap}${flagged ? `Flagged: ${flagged}.` : fresh ? "None of your players are flagged." : "Check anyone flagged before then."}`};
}
async function pushText(e){
  let m = null; try { m = e.data.json().notification; } catch(x) {}
  if (!m && e.notification) m = {title: e.notification.title, body: e.notification.body, tag: e.notification.tag, data: e.notification.data};   // Safari hands over one it has already read
  if (!m || !m.title) return PLAIN;
  if (!m.data || typeof m.data !== "object") m.data = {page: "?n=1#week"};
  return m.data.k === "dl" ? deadlineNote(m).catch(() => m) : m;
}
const showNote = m => self.registration.showNotification(m.title, {body: m.body || "", tag: m.tag, lang: "en-GB", icon: "icon-192-v2.png", badge: "badge-96.png", data: m.data});
// Phones stop a site's notifications if it's woken and shows nothing, so something always shows
self.addEventListener("push", e => { e.waitUntil(pushText(e).then(showNote).catch(() => showNote(PLAIN))); });
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const d = e.notification.data || {}, page = PAGE.test(d.page) ? d.page : "?n=1#week";
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then(async all => {
    const open = all.find(c => c.focused) || all.find(c => c.visibilityState === "visible") || all[0];
    if (open) try { const c = await open.focus(); (c || open).postMessage({fpllabOpen: page}); return; } catch(x) {}   // already open: it changes page itself, keeping what's being worked on
    return self.clients.openWindow(new URL(page, self.registration.scope).href);
  }));
});
// Now and then a browser gives a device a new address. Pass it on, proving who we are with the old one.
self.addEventListener("pushsubscriptionchange", e => { e.waitUntil((async () => {
  const me = await readNote(); if (!me || !me.url || !me.endpoint) return;
  const post = (path, o) => fetch(me.url + path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(o)});
  let sub = e.newSubscription || await self.registration.pushManager.getSubscription();
  if (!sub){ const k = await (await fetch(me.url + "/key")).json(); sub = await self.registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: k.key}); }
  const s = sub.toJSON(), r = await post("/update", {endpoint: me.endpoint, auth: me.auth, sub: {endpoint: s.endpoint, keys: s.keys}});
  if (r.ok) await caches.open(NOTES).then(c => c.put("device.json", new Response(JSON.stringify({...me, endpoint: s.endpoint, auth: s.keys.auth}))));
})().catch(() => {})); });
