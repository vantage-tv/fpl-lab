// Notifications from end to end on one computer: the real app and the real sw.js in Chromium, and the real notification service
// (push/src) running here with its own database. Only the browsers' push service is pretend: it opens each sealed message
// with the phone's keys, as a phone would, and hands it to sw.js.
//   NODE_PATH=$(npm root -g) node tests/push.app.test.js        (Playwright with Chromium, Node 22.13 or later; no internet)
//   SHOTS=/some/folder ...                                       (also saves screenshots, light and dark, phone and wide)
const {chromium, devices} = require("playwright"), fs = require("fs"), path = require("path"), zlib = require("zlib"), http = require("http"), os = require("os"), {pathToFileURL} = require("url"), {DatabaseSync} = require("node:sqlite");
const ROOT = path.join(__dirname, ".."), SITE = path.join(ROOT, "site"), FX = path.join(__dirname, "fixtures"), SHOTS = process.env.SHOTS || "";
const BASE = JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(FX, "data-gw17.json.gz")))), SQUAD = JSON.parse(fs.readFileSync(path.join(FX, "squads.json")))[0];
const TYPES = {html: "text/html; charset=utf-8", js: "text/javascript", json: "application/json", wasm: "application/wasm", png: "image/png", woff2: "font/woff2"};
const PUSH = "https://push.test", NOW = "2026-12-24T12:00:00Z", DEADLINE = "2026-12-26T11:00:00+00:00", {subtle} = crypto, realFetch = globalThis.fetch;
let pass = 0, fail = 0; const check = (name, ok, extra = "") => { if (ok) pass++; else { fail++; console.log(`  FAIL ${name}${extra ? ": " + extra : ""}`); } };
const enc = new TextEncoder(), b64u = b => Buffer.from(b).toString("base64url"), un = s => new Uint8Array(Buffer.from(s, "base64url"));
const clockCode = at => `(() => { const R = Date, off = R.parse("${at}") - R.now(); globalThis.Date = class extends R { constructor(...a){ if (a.length) super(...a); else super(R.now() + off); } static now(){ return R.now() + off; } }; })();`;

async function unseal(body, k){
  const h = async (salt, ikm, info, n) => new Uint8Array(await subtle.deriveBits({name: "HKDF", hash: "SHA-256", salt, info}, await subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]), n * 8));
  const b = new Uint8Array(body), salt = b.slice(0, 16), from = b.slice(21, 86), shared = new Uint8Array(await subtle.deriveBits({name: "ECDH", public: await subtle.importKey("raw", from, {name: "ECDH", namedCurve: "P-256"}, false, [])}, k.priv, 256));
  const ikm = await h(un(k.auth), shared, Buffer.concat([enc.encode("WebPush: info\0"), un(k.p256dh), from]), 32);
  const key = await subtle.importKey("raw", await h(salt, ikm, enc.encode("Content-Encoding: aes128gcm\0"), 16), "AES-GCM", false, ["decrypt"]);
  const t = Buffer.from(await subtle.decrypt({name: "AES-GCM", iv: await h(salt, ikm, enc.encode("Content-Encoding: nonce\0"), 12)}, key, b.slice(86)));
  return t.subarray(0, t.lastIndexOf(2)).toString();
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "pushapp-")); fs.writeFileSync(path.join(tmp, "package.json"), '{"type":"module"}');
  for (const f of fs.readdirSync(path.join(ROOT, "push/src"))) fs.copyFileSync(path.join(ROOT, "push/src", f), path.join(tmp, f));
  const App = await import(pathToFileURL(path.join(tmp, "index.js"))); fs.rmSync(tmp, {recursive: true});
  let on = true, asked = [];
  const news = {generated: "2026-12-24T11:30:00Z", season: "2026-2027", last_gw: 16, done_gw: 16, next_gw: 17, deadlines: [{gw: 17, at: DEADLINE}], out: {}};
  const server = http.createServer((q, r) => { const p = q.url.split("?")[0].slice(1) || "index.html", f = path.join(SITE, p), send = (b, t) => { r.writeHead(200, {"Content-Type": t, "Cache-Control": "no-store"}); r.end(b); };
    if (p === "data.json") return send(JSON.stringify({...BASE, meta: {...BASE.meta, push: on ? PUSH : null, deadlines: [{gw: 17, at: DEADLINE}]}}), TYPES.json);
    if (p === "news.json") return send(JSON.stringify(news), TYPES.json);
    if (p === "sw.js") return send(clockCode(NOW) + fs.readFileSync(f), TYPES.js);
    if (p === "live.json" || !fs.existsSync(f) || !fs.statSync(f).isFile()) { r.writeHead(404); return r.end(); }
    send(fs.readFileSync(f), TYPES[p.split(".").pop()] || "application/octet-stream"); });
  await new Promise(r => server.listen(0, "127.0.0.1", r)); const ORIGIN = `http://localhost:${server.address().port}`;

  // the notification service, with a pretend push service behind it
  function service(){
    const db = new DatabaseSync(":memory:"), w = {now: Date.parse(NOW), got: [], phones: {}, db};
    const sql = {exec(q, ...a){ const s = db.prepare(q); let rows = []; if (/^\s*SELECT/i.test(q)) rows = s.all(...a).map(r => ({...r})); else s.run(...a); return {toArray: () => rows}; }};
    let ready; const env = {ALLOWED_ORIGINS: ORIGIN, SITE_URL: ORIGIN + "/"}; w.hub = new App.Hub({storage: {sql, setAlarm: async () => {}}, blockConcurrencyWhile: f => (ready = f())}, env); w.hub.clock = () => w.now;
    env.HUB = {idFromName: x => x, get: () => ({fetch: (u, i) => ready.then(() => w.hub.fetch(new Request(u, i)))})}; w.env = env; w.log = [];
    globalThis.fetch = async (u, i = {}) => { u = String(u);
      if (u.startsWith(ORIGIN + "/news.json")) return new Response(JSON.stringify(news));
      const k = w.phones[u]; if (!k) return new Response(null, {status: 410});
      w.got.push(await unseal(i.body, k)); return new Response(null, {status: 201}); };
    w.rows = () => db.prepare("SELECT dl, news, review, players FROM subs").all().map(r => ({...r}));
    w.tick = async at => { w.now = Date.parse(at); return w.hub.tick(w.now); };
    w.answer = async rq => { w.log.push([new URL(rq.url()).pathname, rq.postData() && JSON.parse(rq.postData())]);
      const h = {...rq.headers(), origin: ORIGIN}, r = await App.default.fetch(new Request(rq.url(), {method: rq.method(), headers: h, ...(rq.method() === "POST" ? {body: rq.postData()} : {})}), env);
      return {status: r.status, headers: Object.fromEntries(r.headers), body: await r.text()}; };
    return w;
  }
  const browser = await chromium.launch({channel: "chromium"});     // the smaller headless build can’t show notifications
  // one phone: its browser's push address and keys live here, so they last from page to page
  async function phone(w, {perm = "default", say = "granted", device = "Pixel 7", dark = false, team = true, wide = false, noPush = false} = {}){
    const ctx = await browser.newContext({...(wide ? {viewport: {width: 1280, height: 900}} : {...devices[device], viewport: {width: 390, height: 844}}), colorScheme: dark ? "dark" : "light", permissions: ["notifications"]});
    const ph = {ctx, perm, asks: 0, sub: null, n: 0};
    await ctx.route("**/*", async r => { const u = r.request().url(); if (u.startsWith(ORIGIN)) return r.fallback(); if (!u.startsWith(PUSH)) return r.abort();
      if (ph.offline) return r.abort(); if (ph.slow) await new Promise(x => setTimeout(x, ph.slow)); try { await r.fulfill(await w.answer(r.request())); } catch(e) { console.log("route", e.message); r.abort().catch(() => {}); } });
    await ctx.exposeFunction("__phone", async (what, a) => {
      if (what === "ask"){ ph.asks++; ph.perm = say; return say; } if (what === "perm") return ph.perm;
      if (what === "get") return ph.sub; if (what === "drop"){ if (ph.sub) delete w.phones[ph.sub.endpoint]; ph.sub = null; return true; }
      const k = await subtle.generateKey({name: "ECDH", namedCurve: "P-256"}, true, ["deriveBits"]), s = {endpoint: `https://fcm.googleapis.com/fcm/send/phone${Object.keys(w.phones).length}${++ph.n}`, key: a, keys: {p256dh: b64u(await subtle.exportKey("raw", k.publicKey)), auth: b64u(crypto.getRandomValues(new Uint8Array(16)))}};
      w.phones[s.endpoint] = {priv: k.privateKey, ...s.keys}; return ph.sub = s; });
    await ctx.addInitScript(clockCode(NOW));
    await ctx.addInitScript(({perm, noPush, ids, team}) => {
      let p = sessionStorage.getItem("perm") || perm; const ask = window.__phone;
      Object.defineProperty(Notification, "permission", {get: () => p}); Notification.requestPermission = async () => { window.__gesture = navigator.userActivation.isActive; p = await ask("ask"); if (p === "dismiss") p = "default"; sessionStorage.setItem("perm", p); return p; };
      const wrap = s => s && {endpoint: s.endpoint, options: {applicationServerKey: Uint8Array.from(atob(s.key.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0)).buffer}, toJSON: () => ({endpoint: s.endpoint, expirationTime: null, keys: s.keys}), unsubscribe: () => ask("drop")};
      if (noPush) delete window.PushManager; else { PushManager.prototype.getSubscription = async () => wrap(await ask("get"));
        PushManager.prototype.subscribe = async o => { if (p !== "granted" || !o.userVisibleOnly) throw new Error("not allowed"); return wrap(await ask("new", btoa(String.fromCharCode(...o.applicationServerKey)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""))); }; }
      if (!localStorage.getItem("fpllab.guide.v1")){ localStorage.setItem("fpllab.guide.v1", "1"); localStorage.setItem("fpllab.version.v1", "9"); if (team) localStorage.setItem("fpllab.squad.v1", JSON.stringify({ids, bank: 1, ft: 2, chips: {}})); }
    }, {perm, noPush, ids: SQUAD.ids, team});
    ph.pg = await ctx.newPage(); ph.errs = []; ph.pg.on("pageerror", e => ph.errs.push(e.message));
    ph.go = async h => { if (ph.pg.url().startsWith(ORIGIN)) await ph.pg.evaluate(x => { location.hash = x; }, h); else { await ph.pg.goto(ORIGIN + "/"); await ph.pg.waitForSelector("#view h2, #view .decide", {timeout: 20000}); await ph.pg.evaluate(x => { location.hash = x; }, h); } await ph.pg.waitForTimeout(150); };
    ph.tap = async s => { await ph.pg.locator(s).scrollIntoViewIfNeeded(); await (wide ? ph.pg.click(s) : ph.pg.tap(s)); };
    ph.idle = () => ph.pg.waitForFunction(() => !/One moment/.test(document.querySelector("#ntfbox")?.textContent || "")).then(() => ph.pg.waitForTimeout(60));
    ph.text = s => ph.pg.locator(s).innerText();
    ph.state = () => ph.pg.$$eval("#ntfbox [role=switch]", l => l.map(b => b.getAttribute("aria-checked") === "true"));
    // hand a message to sw.js the way the browser would, and read what it shows
    ph.deliver = async msg => { const c = await ctx.newCDPSession(ph.pg); let id; c.on("ServiceWorker.workerRegistrationUpdated", e => { for (const r of e.registrations) if (!r.isDeleted) id = r.registrationId; }); await c.send("ServiceWorker.enable");
      for (let i = 0; i < 40 && !id; i++) await new Promise(r => setTimeout(r, 50));
      await c.send("ServiceWorker.deliverPushMessage", {origin: ORIGIN + "/", registrationId: id, data: msg}); await ph.pg.waitForTimeout(700); await c.detach(); return ph.shown(); };
    ph.shown = () => ph.pg.evaluate(async () => (await (await navigator.serviceWorker.getRegistration()).getNotifications()).map(n => ({title: n.title, body: n.body, tag: n.tag, data: n.data, icon: n.icon})));
    ph.clear = () => ph.pg.evaluate(async () => { (await (await navigator.serviceWorker.getRegistration()).getNotifications()).forEach(n => n.close()); });
    ph.sw = () => ctx.serviceWorkers()[0];
    return ph;
  }
  const shot = async (ph, name, sel = "#ntfbox") => { if (!SHOTS) return; const t = ph.pg.locator(sel).first(); await t.evaluate(e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 90)); await ph.pg.waitForTimeout(350); await ph.pg.screenshot({path: path.join(SHOTS, name + ".png")}); };
  const settled = (f, ms = 6000) => new Promise(async r => { const end = Date.now() + ms; while (Date.now() < end){ if (f()) return r(true); await new Promise(x => setTimeout(x, 100)); } r(false); });

  try {
    { // 1. switched off for the site: nothing anywhere
      on = false; const w = service(), ph = await phone(w); await ph.go("#settings");
      check("no notification settings while it's off", !await ph.pg.locator("#ntfbox").count() && !/notification/i.test(await ph.text("#view")));
      await ph.go("#about"); check("the About page doesn't mention it either", !/notification/i.test(await ph.pg.locator("#view").evaluate(e => e.textContent))); check("and nothing is asked for", !w.log.length && !ph.errs.length, ph.errs.join()); on = true; await ph.ctx.close();
    }
    { // 2. the switches
      const w = service(), ph = await phone(w); await ph.go("#settings");
      check("three switches, all off", JSON.stringify(await ph.state()) === "[false,false,false]"); check("nothing asked or sent before a tap", !ph.asks && !w.log.length);
      await shot(ph, "settings-off-390-light");
      const box = await ph.pg.$$eval("#ntfbox [role=switch]", l => l.map(b => { const r = b.getBoundingClientRect(), i = parseFloat(getComputedStyle(b, "::after").top); return [r.width, r.height - 2 * i]; }));
      check("switches are at least 44 px to tap", box.every(([a, b]) => a >= 44 && b >= 44), JSON.stringify(box));
      await ph.tap('[data-ntsw="dl"]'); await ph.idle();
      check("the browser asks straight from the tap", ph.asks === 1 && await ph.pg.evaluate(() => window.__gesture)); check("the deadline reminder is on, two hours before", JSON.stringify(w.rows()) === JSON.stringify([{dl: 2, news: 0, review: 0, players: ""}]), JSON.stringify(w.rows()));
      check("no player numbers leave the device for that", w.log.every(([, b]) => !b || !(b.players || []).length)); check("a first notification is sent", w.got.length === 1 && /Notifications are on/.test(w.got[0])); check("and says so", /first notification is on its way/.test(await ph.text(".ntmsg")));
      const s = await ph.deliver(w.got[0]); check("sw.js shows it", s.length === 1 && s[0].title === "Notifications are on" && /icon-192/.test(s[0].icon), JSON.stringify(s)); await ph.clear();
      await ph.tap('[data-ntlead="24"]'); await ph.idle(); check("the day before", w.rows()[0].dl === 24 && await ph.pg.locator('[data-ntlead="24"][aria-pressed=true]').count() === 1); await ph.tap('[data-ntlead="2"]'); await ph.idle();
      await ph.tap('[data-ntsw="news"]'); await ph.idle(); check("player news stores the squad's 15 numbers", w.rows()[0].players === `,${[...SQUAD.ids].sort((a, b) => a - b).join(",")},` && w.rows()[0].news === 1, w.rows()[0].players);
      await ph.tap('[data-ntsw="review"]'); await ph.idle(); check("asked for permission only once, one device", ph.asks === 1 && w.rows().length === 1 && JSON.stringify(await ph.state()) === "[true,true,true]");
      await ph.tap("[data-nttest]"); await ph.idle(); check("the test button", /It works/.test(w.got.at(-1)) && /Sent\./.test(await ph.text(".ntmsg")));
      await shot(ph, "settings-on-390-light"); check("no sideways scrolling", await ph.pg.evaluate(() => document.documentElement.scrollWidth <= 390));

      // 3. the reminder: general from the service, finished on the device
      await ph.pg.waitForTimeout(1800); const out = SQUAD.ids[3], name = BASE.players.find(p => p.id === out).n, before = w.got.length;
      await w.tick("2026-12-24T12:05:00Z"); check("nothing two days early", w.got.length === before);
      news.generated = "2026-12-25T12:00:00Z"; news.out = {[out]: [name, 0, "knee injury"], 99999: ["Somebody", 0, "ill"]};
      await w.tick("2026-12-25T12:05:00Z"); check("news about one of the squad", w.got.length === before + 1 && w.got.at(-1).includes(`${name}: out`), w.got.at(-1));
      const nn = await ph.deliver(w.got.at(-1)); check("shown as it is, opening his page", nn.some(x => x.title === `${name}: out` && x.data.page === `?p=${out}#players`), JSON.stringify(nn)); await ph.clear();
      await w.tick("2026-12-26T09:00:00Z"); const dl = w.got.at(-1); check("the reminder names nobody when it leaves the service", w.got.length === before + 2 && /GW17 deadline in 2 hours/.test(dl) && !dl.includes(name), dl);
      const note = await ph.pg.evaluate(async () => (await (await caches.open("fpllab-push")).match("device.json")).json()); check("the app has left sw.js a note", note.gw === 17 && note.ids.length === 15 && note.cap && note.cap.n, JSON.stringify(note));
      await ph.sw().evaluate(clockCode("2026-12-26T09:00:00Z")); const d = (await ph.deliver(dl))[0];
      check("on the phone it has the captain and who's flagged", d && d.title === "GW17 deadline in 2 hours" && d.body.includes(`captain pick from your team: ${note.cap.n}`) && d.body.includes(`Flagged: ${name} (out)`) && !d.body.includes("Somebody"), JSON.stringify(d));
      if (SHOTS) fs.writeFileSync(path.join(SHOTS, "reminder.json"), JSON.stringify(d));
      await ph.sw().evaluate(clockCode("2026-12-26T10:20:00Z")); check("delivered late, it says how long is really left", (await ph.deliver(dl))[0].title === "GW17 deadline in 40 minutes");
      await ph.sw().evaluate(clockCode("2026-12-25T23:55:00Z")); check("a day-before reminder read late still names the right day", (await ph.deliver(dl))[0].title === "GW17 deadline tomorrow at 11:00", JSON.stringify(await ph.shown()));
      await ph.sw().evaluate(clockCode("2026-12-26T00:05:00Z")); check("also just after midnight", (await ph.deliver(dl))[0].title === "GW17 deadline today at 11:00", JSON.stringify(await ph.shown()));
      for (const [what, msg] of [["nothing inside", ""], ["not JSON", "hello"], ["no title", '{"notification":{}}'], ["a reminder without a date", '{"notification":{"title":"GW17","body":"x","data":{"k":"dl","gw":17}}}']]){ await ph.clear(); check("something always shows: " + what, (await ph.deliver(msg)).length === 1); }
      await ph.sw().evaluate(clockCode(NOW));

      // 4. tapping a notification with the app already open
      const click = page => ph.sw().evaluate(async page => { WindowClient.prototype.focus = async function(){ return this; }; await self.registration.showNotification("t", {tag: "t", data: {page}}); const n = (await self.registration.getNotifications({tag: "t"}))[0]; let p; const e = new NotificationEvent("notificationclick", {notification: n}); e.waitUntil = x => { p = x; }; self.dispatchEvent(e); await p; }, page);
      await click("?n=1#squad"); await ph.pg.waitForTimeout(400); check("a tap opens the Squad page", await ph.pg.evaluate(() => location.hash) === "#squad");
      await click(`?p=${out}#players`); await ph.pg.waitForTimeout(700); check("and a player's page", await ph.pg.evaluate(() => document.querySelector("#sheet").open) && (await ph.text("#sheetBody")).includes(name));
      await click("https://evil.example/#week"); await ph.pg.waitForTimeout(1300); check("and never anywhere else", ph.pg.url().startsWith(ORIGIN) && await ph.pg.evaluate(() => location.hash) === "#week" && !await ph.pg.evaluate(() => document.querySelector("#sheet").open), ph.pg.url());

      // 5. the stored players follow the squad
      const drop = SQUAD.ids[0]; await ph.pg.evaluate(id => { const s = JSON.parse(localStorage.getItem("fpllab.squad.v1")); s.ids = s.ids.filter(x => x !== id); localStorage.setItem("fpllab.squad.v1", JSON.stringify(s)); }, drop);
      await ph.pg.reload(); check("a changed squad reaches the service by itself", await settled(() => w.rows()[0].players && !w.rows()[0].players.includes(`,${drop},`)), w.rows()[0].players);
      const calls = w.log.length; await ph.pg.waitForTimeout(500); await ph.go("#settings"); await ph.pg.waitForTimeout(1900); check("and nothing is sent when nothing has changed", w.log.length === calls, JSON.stringify(w.log.slice(calls)));
      check("the switches are remembered", JSON.stringify(await ph.state()) === "[true,true,true]");
      const dlp = ph.pg.waitForEvent("download"); await ph.pg.evaluate(() => { document.querySelectorAll("details.fold").forEach(x => { x.open = true; }); document.querySelector('[data-backup="export"]').click(); });
      const saved = fs.readFileSync(await (await dlp).path(), "utf8"); check("the settings export leaves the sign-up out", !/fpllab\.notify|fcm\.googleapis/.test(saved) && /fpllab\.squad/.test(saved));

      // 6. the browser gives the device a new address; the service loses it
      const old = ph.sub.endpoint; await ph.pg.evaluate(() => window.__phone("new", "")); ph.sub.key = w.log.find(x => x[0] === "/key") && await w.hub.fetch(new Request("https://hub/key", {method: "POST", body: "{}"})).then(r => r.json()).then(x => x.key);
      await ph.sw().evaluate(async s => { const e = new ExtendableEvent("pushsubscriptionchange"); e.newSubscription = {toJSON: () => s}; let p; e.waitUntil = x => { p = x; }; self.dispatchEvent(e); await p; }, {endpoint: ph.sub.endpoint, keys: ph.sub.keys});
      const moved = w.db.prepare("SELECT endpoint, dl, players FROM subs").all(); check("a new address replaces the old one and keeps the choices", moved.length === 1 && moved[0].endpoint === ph.sub.endpoint && moved[0].endpoint !== old && moved[0].dl === 2 && moved[0].players, JSON.stringify(moved));
      await ph.pg.reload(); check("the app catches up with it", await ph.pg.waitForFunction(x => JSON.parse(localStorage.getItem("fpllab.notify.v1")).endpoint === x, ph.sub.endpoint, {timeout: 6000}).then(() => true, () => false));
      w.db.exec("DELETE FROM subs"); await ph.go("#settings"); await ph.tap('[data-ntlead="24"]'); await ph.idle(); check("if the service has lost the device, it signs up again by itself", w.rows().length === 1 && w.rows()[0].dl === 24 && w.rows()[0].news === 1);

      // 7. forgetting the team
      await ph.pg.evaluate(() => { document.querySelector("#ntfbox").insertAdjacentHTML("beforebegin", '<button id="fg" data-myforget="1">x</button>'); }); await ph.tap("#fg"); check("the forget sheet says player news stops", /numbers are deleted from the notification service/.test(await ph.text("#sheetBody")));
      await ph.tap("[data-myforgetgo]"); check("forgetting the team deletes the players' numbers", await settled(() => w.rows()[0].players === "" && w.rows()[0].news === 0), JSON.stringify(w.rows())); check("and keeps the other reminders", w.rows()[0].dl === 24 && w.rows()[0].review === 1);
      await ph.pg.waitForTimeout(1300); await ph.go("#settings"); await ph.idle(); await ph.tap('[data-ntsw="news"]'); check("player news needs a team", /Load your team first/.test(await ph.text(".ntmsg")) && w.rows()[0].news === 0);

      // 8. everything off
      await ph.tap('[data-ntsw="review"]'); await ph.idle(); ph.offline = true; await ph.tap('[data-ntsw="dl"]'); await ph.idle();
      check("off works without a connection", JSON.stringify(await ph.state()) === "[false,false,false]" && !ph.sub && w.rows().length === 1); ph.offline = false; await ph.pg.reload();
      check("and the service is told when it's back", await settled(() => w.rows().length === 0)); check("nothing is left on the device", await ph.pg.evaluate(async () => !await caches.has("fpllab-push")));
      check("no errors on the page", !ph.errs.length, ph.errs.join(" | "));
      await ph.go("#about"); check("the About page says what's kept", /Notifications are off unless you turn them on/.test(await ph.pg.locator("#view").evaluate(e => e.textContent))); await ph.pg.evaluate(() => { document.querySelectorAll("details.fold").forEach(x => { x.open = /Private by design/.test(x.textContent); }); }); await shot(ph, "about-390-light", 'details[data-fold="ab-priv"]');
      await ph.ctx.close();
    }
    { // 8b. two tabs, and forgetting the team while a request is on its way
      const w = service(), ph = await phone(w); await ph.go("#settings"); await ph.tap('[data-ntsw="news"]'); await ph.idle(); await ph.pg.waitForTimeout(1700);
      const tab = async asleep => { const p = await ph.ctx.newPage(); if (asleep) await p.addInitScript(() => window.addEventListener("storage", e => e.stopImmediatePropagation())); await p.goto(ORIGIN + "/"); await p.evaluate(() => sessionStorage.setItem("perm", "granted")); await p.reload(); await p.waitForSelector("#view h2, #view .decide"); await p.evaluate(() => { location.hash = "#settings"; }); await p.waitForSelector("#ntfbox [aria-checked=true]"); return p; };
      const two = await tab(false), three = await tab(true); await two.waitForTimeout(1700); await ph.pg.bringToFront(); await ph.tap('[data-ntsw="news"]'); await ph.idle(); check("turned off in one tab", !w.rows().length && !ph.sub);
      check("the other tab shows it too", await two.waitForSelector("#ntfbox [aria-checked=true]", {state: "detached", timeout: 3000}).then(() => true, () => false));
      check("(a tab that slept through it still thinks it's on)", await three.locator("#ntfbox [aria-checked=true]").count() === 1); await three.evaluate(() => { location.hash = "#players"; });
      await three.waitForTimeout(2500); check("and never signs the device up again", !w.rows().length && !ph.sub, JSON.stringify(w.rows())); await two.close(); await three.close();
      await ph.tap('[data-ntsw="dl"]'); await ph.idle(); await ph.pg.evaluate(() => { document.querySelector("#ntfbox").insertAdjacentHTML("beforebegin", '<button id="fg" data-myforget="1">x</button>'); });
      ph.slow = 2500; await ph.tap('[data-ntsw="news"]'); await ph.tap("#fg"); await ph.tap("[data-myforgetgo]"); check("(player news was still being turned on)", w.rows()[0].news === 0 && !w.log.some(([p, x]) => p === "/update" && x && x.prefs && x.prefs.news && x.prefs.dl)); await ph.pg.waitForTimeout(2600); ph.slow = 0;
      check("forgetting the team while player news is being turned on: the numbers still go", await settled(() => w.rows().length === 1 && w.rows()[0].news === 0 && w.rows()[0].players === ""), JSON.stringify(w.rows())); await ph.idle(); check("and the switch is off", JSON.stringify(await ph.state()) === "[true,false,false]");
      await ph.ctx.close();
    }
    { // 9. not allowed, dismissed, not possible
      const w = service(); let ph = await phone(w, {say: "denied"}); await ph.go("#settings"); await ph.tap('[data-ntsw="dl"]'); await ph.idle();
      check("blocked: says so and how to undo it", /Notifications are blocked on this device/.test(await ph.text("#ntfbox")) && !w.log.length); await shot(ph, "blocked-390-light"); await ph.ctx.close();
      ph = await phone(w, {say: "dismiss"}); await ph.go("#settings"); await ph.tap('[data-ntsw="review"]'); await ph.idle(); check("closed the question: nothing on, and it says why", /Nothing was turned on/.test(await ph.text(".ntmsg")) && JSON.stringify(await ph.state()) === "[false,false,false]" && !w.log.length); await ph.ctx.close();
      ph = await phone(w, {noPush: true}); await ph.go("#settings"); check("a browser without notifications", /can’t show notifications/.test(await ph.text("#ntfbox"))); await ph.ctx.close();
      ph = await phone(w, {device: "iPhone 13"}); await ph.go("#settings"); check("iPhone in Safari: home screen first", /home screen first/.test(await ph.text("#ntfbox")) && !await ph.pg.locator("[data-ntsw]").count()); await shot(ph, "iphone-home-screen-390-light");
      await ph.tap("#ntfbox [data-a2hs]"); check("with the steps one tap away", /Add FPL Lab to your home screen/.test(await ph.text("#sheetTitle"))); await ph.ctx.close();
      ph = await phone(w); ph.offline = true; await ph.go("#settings"); await ph.tap('[data-ntsw="dl"]'); await ph.idle(); check("no connection: says so, and the switch stays off", /isn’t answering/.test(await ph.text(".ntmsg")) && !(await ph.state())[0]); await ph.ctx.close();
    }
    if (SHOTS) for (const [n, o] of [["390-dark", {dark: true}], ["1280-light", {wide: true}], ["1280-dark", {wide: true, dark: true}]]){
      const w = service(), ph = await phone(w, o); await ph.go("#settings"); if (n === "390-dark") await shot(ph, "settings-off-" + n); for (const k of ["dl", "news"]){ await ph.tap(`[data-ntsw="${k}"]`); await ph.idle(); } await shot(ph, "settings-on-" + n); await ph.ctx.close();
      if (n === "390-dark") for (const [f, x] of [["iphone-home-screen-", {device: "iPhone 13"}], ["blocked-", {perm: "denied"}]]){ const p = await phone(w, {...o, ...x}); await p.go("#settings"); await shot(p, f + n); await p.ctx.close(); }
    }
  } catch(e) { fail++; console.log("  STOPPED", e.stack.slice(0, 900)); }
  await browser.close(); server.close(); globalThis.fetch = realFetch;
  console.log(`${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);
})();
