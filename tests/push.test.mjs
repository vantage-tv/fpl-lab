// The notification service (push/) with a pretend site and pretend push services: encryption against the RFC's own example,
// the signed header, who hears what and when, quiet hours, no duplicates, dead devices, limits.
//   node tests/push.test.mjs        (needs Node 22.13 or later for its built-in SQLite; no internet)
import { readFileSync, readdirSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const warn = process.emitWarning; process.emitWarning = (m, ...a) => { if (!/SQLite/.test(String(m))) warn.call(process, m, ...a); };
const { DatabaseSync } = await import("node:sqlite");
const root = join(dirname(fileURLToPath(import.meta.url)), ".."), tmp = mkdtempSync(join(tmpdir(), "push-"));
writeFileSync(join(tmp, "package.json"), '{"type":"module"}');
for (const f of readdirSync(join(root, "push/src"))) writeFileSync(join(tmp, f), readFileSync(join(root, "push/src", f)));
const [W, R, App] = await Promise.all(["webpush.js", "rules.js", "index.js"].map(f => import(pathToFileURL(join(tmp, f)))));
rmSync(tmp, { recursive: true });

let bad = 0, n = 0;
const ok = (name, pass, extra = "") => { n++; if (!pass) bad++; if (!pass || process.env.LOUD) console.log(`${pass ? "ok  " : "FAIL"} ${name}${pass ? "" : " " + extra}`); };
const same = (name, a, b) => ok(name, JSON.stringify(a) === JSON.stringify(b), `got ${JSON.stringify(a)}, want ${JSON.stringify(b)}`);
const LOG = console.log, MIN = 60000, HOUR = 60 * MIN, DAY = 24 * HOUR, t = s => Date.parse(s.length === 16 ? s + ":00Z" : s), dec = new TextDecoder(), enc = new TextEncoder();
const { b64u, unb64u } = W;

/* ---------- a browser's side: keys, and opening what arrives ---------- */
async function hkdf(salt, secret, info, len) { const k = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveBits"]); return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, k, len * 8)); }
const cat = (...a) => Uint8Array.from(a.flatMap(x => [...x]));
async function openMessage(body, dev) {
  const b = new Uint8Array(body), salt = b.slice(0, 16), rs = new DataView(b.buffer, b.byteOffset).getUint32(16), idlen = b[20], theirs = b.slice(21, 21 + idlen), sealed = b.slice(21 + idlen);
  if (rs !== 4096 || idlen !== 65) throw new Error("header");
  const pub = await crypto.subtle.importKey("raw", theirs, { name: "ECDH", namedCurve: "P-256" }, false, []), shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: pub }, dev.priv, 256));
  const ikm = await hkdf(unb64u(dev.auth), shared, cat(enc.encode("WebPush: info\0"), unb64u(dev.p256dh), theirs), 32);
  const key = await crypto.subtle.importKey("raw", await hkdf(salt, ikm, enc.encode("Content-Encoding: aes128gcm\0"), 16), "AES-GCM", false, ["decrypt"]);
  const plain = new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: await hkdf(salt, ikm, enc.encode("Content-Encoding: nonce\0"), 12) }, key, sealed));
  let end = plain.length - 1; while (end >= 0 && plain[end] === 0) end--; if (plain[end] !== 2) throw new Error("no end mark");
  return dec.decode(plain.slice(0, end));
}
let made = 0;
async function device(host = "https://fcm.googleapis.com/fcm/send/") {
  const k = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  return { endpoint: `${host}device${++made}`, priv: k.privateKey, p256dh: b64u(await crypto.subtle.exportKey("raw", k.publicKey)), auth: b64u(crypto.getRandomValues(new Uint8Array(16))) };
}

/* ---------- 1. encryption: the example in RFC 8291, section 5 ---------- */
{
  const priv = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94", pub = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", auth = "BTBZMqHH6r4Tts7J_aSIgg";
  const asPriv = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw", asPub = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8";
  const want = "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN";
  const key = (d, p) => { const b = unb64u(p); return crypto.subtle.importKey("jwk", { kty: "EC", crv: "P-256", d, x: b64u(b.slice(1, 33)), y: b64u(b.slice(33)), ext: true }, { name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]); };
  const pubKey = await crypto.subtle.importKey("raw", unb64u(asPub), { name: "ECDH", namedCurve: "P-256" }, true, []);
  const got = await W.encrypt("When I grow up, I want to be a watermelon", pub, auth, { pad: 0, fixed: { keys: { privateKey: await key(asPriv, asPub), publicKey: pubKey }, salt: unb64u("DGv6ra1nlYgDCS1FRnbzlw") } });
  same("RFC 8291 example, byte for byte", b64u(got), want);
  same("and the pretend browser can open it", await openMessage(got, { priv: await key(priv, pub), p256dh: pub, auth }), "When I grow up, I want to be a watermelon");
  const d = await device(), a = await W.encrypt("Ødegaard’s knee", d.p256dh, d.auth), b = await W.encrypt("Ødegaard’s knee", d.p256dh, d.auth);
  same("a real message opens", await openMessage(a, d), "Ødegaard’s knee"); ok("same length whatever is inside", (await W.encrypt("x".repeat(200), d.p256dh, d.auth)).length === a.length);
  ok("a new key and salt every time", b64u(a.slice(0, 86)) !== b64u(b.slice(0, 86)) && b64u(a.slice(0, 16)) !== b64u(b.slice(0, 16)));
  ok("too long is refused", await W.encrypt("x".repeat(3901), d.p256dh, d.auth).then(() => false, () => true)); ok("the longest fits in 4096 bytes", (await W.encrypt("x".repeat(3900), d.p256dh, d.auth)).length <= 4096);
}

/* ---------- 2. the signed header (VAPID) ---------- */
async function vapidOk(header, endpoint, now) {
  const m = header.match(/^vapid t=([\w-]+)\.([\w-]+)\.([\w-]+), k=([\w-]+)$/); if (!m) return "shape";
  const h = JSON.parse(dec.decode(unb64u(m[1]))), c = JSON.parse(dec.decode(unb64u(m[2])));
  const key = await crypto.subtle.importKey("raw", unb64u(m[4]), { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
  if (h.alg !== "ES256" || h.typ !== "JWT") return "alg"; if (c.aud !== new URL(endpoint).origin) return "aud " + c.aud;
  if (!(c.exp * 1000 > now && c.exp * 1000 <= now + DAY)) return "exp"; if (!/^(https:|mailto:)/.test(c.sub)) return "sub";
  return await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, key, unb64u(m[3]), enc.encode(`${m[1]}.${m[2]}`)) ? m[4] : "signature";
}
{
  const v = await W.newVapid(), now = t("2026-12-24T12:00"), e = "https://web.push.apple.com/abc", h = await W.vapidHeader(v, e, "https://fpllab.co.uk/", now);
  same("the signature checks out against the public key", await vapidOk(h.header, e, now), v.pub); ok("12 hours, inside the 24 allowed", h.until === now + 12 * HOUR); ok("the public key is a point", unb64u(v.pub).length === 65);
  ok("a changed header fails", await vapidOk(h.header.replace(/t=[\w-]+\./, x => x.replace("ey", "eZ")), e, now).then(x => x !== v.pub, () => true));
}

/* ---------- 3. only the browsers' push services ---------- */
for (const e of ["https://fcm.googleapis.com/fcm/send/abc:def", "https://fcm.googleapis.com/wp/abc", "https://updates.push.services.mozilla.com/wpush/v2/gAAA", "https://web.push.apple.com/QGuQ", "https://wns2-par02p.notify.windows.com/w/?token=BQYA%2f"]) ok("allowed: " + e, R.allowedEndpoint(e));
for (const e of ["http://fcm.googleapis.com/fcm/send/a", "https://fcm.googleapis.com/", "https://fcm.googleapis.com/v1/projects/x/messages:send", "https://fcm.googleapis.com.evil.com/fcm/send/a", "https://evil.com/fcm/send/a", "https://evilpush.apple.com/a", "https://notify.windows.com.evil.org/a",
  "https://fcm.googleapis.com:8443/fcm/send/a", "https://user@fcm.googleapis.com/fcm/send/a", "https://fcm.googleapis.com@evil.com/fcm/send/a", "https://fcm.googleapis.com/fcm/send/../../x", "https://127.0.0.1/wpush/a", "https://169.254.169.254/", "https://web.push.apple.com/a#b", "https://web.push.apple.com/a b", "https://web.push.apple.com\\@evil.com/a", "https://web.push.apple.com/" + "a".repeat(1000), "", null, 5, {}])
  ok("not allowed: " + String(e).slice(0, 60), !R.allowedEndpoint(e));

/* ---------- 4. when reminders go ---------- */
same("2 hours before 11:00", R.plannedAt(t("2026-12-26T11:00"), 2), t("2026-12-26T09:00")); same("24 hours before", R.plannedAt(t("2026-12-29T18:00"), 24), t("2026-12-28T18:00"));
same("in summer the clock is an hour ahead", [R.quiet(t("2026-08-21T07:30")), R.quiet(t("2026-08-21T06:30")), R.quiet(t("2026-12-24T07:30"))], [false, true, true]);
same("24 hours before a 07:00 kick-off day waits for 08:00", R.plannedAt(t("2026-12-26T07:00"), 24), t("2026-12-25T08:00")); same("2 hours before 09:00 would be 07:00, and 08:00 is too late, so the evening before", R.plannedAt(t("2026-12-26T09:00"), 2), t("2026-12-25T21:45"));
same("quiet hours", ["21:59", "22:00", "03:00", "07:59", "08:00"].map(h => R.quiet(t(`2026-12-24T${h}`))), [false, true, true, true, false]);
same("until 22:00", R.untilQuiet(t("2026-08-21T12:30")) / MIN, 8 * 60 + 30);
same("wording", ["2026-12-26T09:00", "2026-12-26T10:20", "2026-12-25T11:00", "2026-12-24T11:00", "2026-12-26T10:01"].map(x => R.deadlineText(17, t("2026-12-26T11:00"), t(x)).title), ["GW17 deadline in 2 hours", "GW17 deadline in 40 minutes", "GW17 deadline tomorrow at 11:00", "GW17 deadline on Saturday at 11:00", "GW17 deadline in 1 hour"]);
same("wording in summer uses UK time", R.deadlineText(1, t("2026-08-21T17:30"), t("2026-08-20T17:30")).title, "GW1 deadline tomorrow at 18:30");
same("one player", R.newsText([{ n: "Saka", level: 75, words: "thigh injury, 75% chance of playing" }]), { title: "Saka: doubt", body: "Thigh injury, 75% chance of playing." });
ok("many players stay short", R.newsText(Array.from({ length: 9 }, (_, i) => ({ n: "P" + i, level: 0, words: "knee injury, no return date yet" }))).body.endsWith("And 4 more."));

/* ---------- the pretend world ---------- */
const ORIGIN = "https://fpllab.co.uk";
function world(o = {}) {
  const w = { now: o.now || t("2026-12-24T12:00"), got: [], news: { generated: "2026-12-24T08:05:00Z", season: "2026-2027", last_gw: 16, done_gw: 16, next_gw: 17, deadlines: [{ gw: 17, at: "2026-12-26T11:00:00Z" }, { gw: 18, at: "2026-12-29T18:00:00Z" }], out: { 5: ["Old news", 0, "knee injury"] } },
    status: () => 201, alarm: null, devices: new Map(), asked: 0, retryAfter: null };
  const db = new DatabaseSync(":memory:"); w.db = db;
  const sql = { exec(q, ...a) { const s = db.prepare(q); let rows = []; if (/^\s*SELECT/i.test(q)) rows = s.all(...a).map(r => ({ ...r })); else s.run(...a); return { toArray: () => rows }; } };
  w.ready = null;
  const ctx = { storage: { sql, setAlarm: async at => { w.alarm = at; } }, blockConcurrencyWhile: f => (w.ready = f()) };
  const env = { ALLOWED_ORIGINS: ORIGIN, SITE_URL: ORIGIN + "/" }; w.env = env;
  w.hub = new App.Hub(ctx, env); w.hub.clock = () => w.now; w.again = () => { const h = new App.Hub(ctx, env); h.clock = () => w.now; w.hub = h; return w.ready; };
  env.HUB = { idFromName: x => x, get: () => ({ fetch: (u, i) => w.ready.then(() => w.hub.fetch(new Request(u, i))) }) };
  globalThis.fetch = async (url, init = {}) => {
    url = String(url);
    if (url.startsWith(ORIGIN + "/news.json")) { w.asked++; if (o.siteDown || w.siteDown) throw new Error("no answer"); return new Response(typeof w.news === "string" ? w.news : JSON.stringify(w.news), { status: w.newsStatus || 200 }); }
    if (!R.allowedEndpoint(url) || init.redirect !== "manual") throw new Error("unexpected request to " + url);
    const st = w.status(url, w.got.length); w.tries = (w.tries || 0) + 1;
    if (st === "timeout") throw new Error("timed out");
    if (st < 300) { const d = w.devices.get(url), m = JSON.parse(await openMessage(init.body, d)); w.got.push({ at: w.now, to: url.split("/").pop(), h: init.headers, url, ...m.notification, raw: m }); }
    return new Response(null, { status: st, headers: st === 429 && w.retryAfter ? { "Retry-After": w.retryAfter } : {} });
  };
  w.call = async (path, body, over = {}) => { const r = await App.default.fetch(new Request("https://push.fpllab.co.uk" + path, { method: over.method || (path === "/key" || path === "/" ? "GET" : "POST"), headers: { Origin: ORIGIN, "Content-Type": "application/json", ...(over.headers || {}) }, ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) }) }), over.env || env);
    return { status: r.status, body: await r.json().catch(() => null), cors: r.headers.get("Access-Control-Allow-Origin") }; };
  w.join = async (prefs, players = [], host) => { const d = await device(host); w.devices.set(d.endpoint, d); d.key = { endpoint: d.endpoint, auth: d.auth }; d.name = d.endpoint.split("/").pop();
    d.res = await w.call("/subscribe", { sub: { endpoint: d.endpoint, keys: { p256dh: d.p256dh, auth: d.auth } }, prefs, players }); return d; };
  w.run = async (to, step = 5 * MIN) => { console.log = () => {}; to = t(to); for (; w.now <= to; w.now += step) { await w.hub.tick(w.now); while (w.alarm) { const keep = w.now; w.now = Math.max(w.now, w.alarm); w.alarm = null; w.runs = (w.runs || 0) + 1; await w.hub.alarm(); w.now = keep; } } console.log = LOG; };
  w.take = k => { const out = w.got.filter(m => !k || m.data.k === k); w.got = w.got.filter(m => k && m.data.k !== k); return out; };
  w.count = tb => db.prepare(`SELECT COUNT(*) AS n FROM ${tb}`).get().n;
  return w;
}
const when = m => new Date(m.at).toISOString().slice(5, 16);

/* ---------- 5. signing up ---------- */
{
  const w = world(), key = await w.call("/key"); ok("the key is a public key", unb64u(key.body.key).length === 65 && key.cors === ORIGIN);
  const d = await w.join({ dl: 2, news: true, review: true }, [30, 5, 5, "x", -1, 2.5, 1e9, ...Array.from({ length: 30 }, (_, i) => 100 + i)]);
  same("signed up", [d.res.status, d.res.body], [200, { ok: true, sent: true }]); const m = w.take()[0];
  same("one message says what's on", m.body, "You’ll get a reminder 2 hours before each deadline, news when FPL flags one of your players and a note when each gameweek’s review is in.");
  same("signed with the key the browser was given", await vapidOk(m.h.Authorization, d.endpoint, w.now), key.body.key); ok("headers", m.h.TTL === "600" && m.h["Content-Encoding"] === "aes128gcm" && m.h.Topic === "hello___" && m.h.Urgency === "high");
  ok("readable by Safari on its own", m.raw.web_push === 8030 && m.raw.mutable === true && m.navigate === ORIGIN + "/?n=1#settings" && m.title);
  const row = w.db.prepare("SELECT * FROM subs").get(); same("15 player numbers at most, junk dropped", row.players, ",5,30," + Array.from({ length: 13 }, (_, i) => 100 + i).join(",") + ",");
  same("nothing else is stored", Object.keys(row).sort(), ["auth", "dl", "dl_since", "endpoint", "fails", "id", "log", "news", "news_next", "p256dh", "players", "review", "review_since", "seen", "tests"]);
  await w.call("/update", { ...d.key, prefs: { dl: 2, news: false, review: true }, players: [30] }); same("news off: the players go", w.db.prepare("SELECT news, players FROM subs").get().players, "");
  await w.again(); same("the key pair survives a restart", (await w.call("/key")).body.key, key.body.key);
  ok("joining twice doesn't send twice", (await w.call("/subscribe", { sub: { endpoint: d.endpoint, keys: { p256dh: d.p256dh, auth: d.auth } }, prefs: { dl: 24 } })).status === 200 && !w.take().length && w.count("subs") === 1);
  // refused by the push service: nothing saved
  w.status = () => 403; const x = await w.join({ dl: 2 }); same("a sign-up the push service refuses isn't saved", [x.res.status, w.count("subs")], [502, 1]); w.status = () => 410; same("nor an expired one", (await w.join({ dl: 2 })).res.status, 410); w.status = () => 201;
  // requests that aren't ours
  const good = { sub: { endpoint: d.endpoint, keys: { p256dh: d.p256dh, auth: d.auth } }, prefs: { dl: 2 } };
  for (const [name, path, body, over, want] of [["another site", "/subscribe", good, { headers: { Origin: "https://evil.com" } }, 403], ["a look-alike", "/subscribe", good, { headers: { Origin: "https://fpllab.co.uk.evil.com" } }, 403], ["no origin", "/subscribe", good, { headers: { Origin: "" } }, 403], ["the key from another site", "/key", undefined, { headers: { Origin: "https://evil.com" } }, 403],
    ["plain text", "/subscribe", good, { headers: { "Content-Type": "text/plain" } }, 400], ["not JSON", "/subscribe", "{oops", {}, 400], ["a list", "/subscribe", "[1]", {}, 400], ["too big", "/subscribe", { ...good, x: "y".repeat(5000) }, {}, 400], ["GET", "/subscribe", undefined, { method: "GET" }, 405], ["unknown page", "/admin", {}, {}, 404], ["a tick from outside", "/tick", {}, {}, 404],
    ["an address that isn't a push service", "/subscribe", { ...good, sub: { ...good.sub, endpoint: "https://evil.com/x" } }, {}, 400], ["a key off the curve", "/subscribe", { ...good, sub: { ...good.sub, keys: { p256dh: b64u(Uint8Array.from([4, ...Array(64).fill(7)])), auth: d.auth } } }, {}, 400], ["a short secret", "/subscribe", { ...good, sub: { ...good.sub, keys: { p256dh: d.p256dh, auth: "AAAA" } } }, {}, 400],
    ["nothing switched on", "/subscribe", { ...good, prefs: { dl: 0 } }, {}, 400], ["update to an address that isn't a push service", "/update", { ...d.key, sub: { endpoint: "https://10.0.0.1/", keys: good.sub.keys } }, {}, 400]])
    same("refused: " + name, (await w.call(path, body, over)).status, want);
  ok("nothing was sent by any of those", !w.take().length); same("a refused site gets no permission header", (await w.call("/subscribe", good, { headers: { Origin: "https://evil.com" } })).cors, null);
  const pre = (o, want) => App.default.fetch(new Request("https://push.fpllab.co.uk/subscribe", { method: "OPTIONS", headers: { Origin: o } }), w.env).then(r => same("preflight " + o, r.status, want)); await pre(ORIGIN, 204); await pre("https://evil.com", 403);
  same("the wrong secret can't change, test or remove a device", [(await w.call("/update", { ...d.key, auth: x.auth, prefs: { dl: 24 } })).status, (await w.call("/test", { ...d.key, auth: x.auth })).status, (await w.call("/unsubscribe", { ...d.key, auth: x.auth })).status, w.count("subs")], [404, 404, 200, 1]);
  const lim = { ...w.env, LIMITER: { limit: async () => ({ success: false }) } }; same("too many requests", (await w.call("/subscribe", good, { env: lim })).status, 429);
  // test messages
  const codes = []; for (let i = 0; i < 6; i++) codes.push((await w.call("/test", d.key)).status); same("five tests a day", codes, [200, 200, 200, 200, 200, 429]); same("each one arrives", w.take("test").length, 5); w.now += DAY; same("and five more tomorrow", (await w.call("/test", d.key)).status, 200); w.take();
  // a new address from the browser
  const e = await device(); w.devices.set(e.endpoint, e); same("the browser changed the address", (await w.call("/update", { ...d.key, sub: { endpoint: e.endpoint, keys: { p256dh: e.p256dh, auth: e.auth } } })).status, 200);
  same("choices carried over", [w.count("subs"), { ...w.db.prepare("SELECT endpoint, dl FROM subs").get() }], [1, { endpoint: e.endpoint, dl: 24 }]);
  same("unsubscribe deletes everything", [(await w.call("/unsubscribe", { endpoint: e.endpoint, auth: e.auth })).status, w.count("subs"), w.count("queue"), w.count("held")], [200, 0, 0, 0]);
  const a = await w.call("/", undefined, { headers: { Origin: "" } }); ok("the status page gives nothing away", a.status === 200 && !/jwk|vapid|endpoint|devices/.test(JSON.stringify(a.body)));
}

/* ---------- 6. a real fortnight: GW17 to GW18 ---------- */
{
  const w = world(), a = await w.join({ dl: 2, news: true, review: true }, [10, 11, 12]), b = await w.join({ dl: 24 }, [10]), c = await w.join({ review: true }, [], "https://web.push.apple.com/"); w.take();
  await w.run("2026-12-26T08:55"); same("24 hours before: only the one who asked", w.take().map(m => [m.to, m.title, when(m)]), [[b.name, "GW17 deadline tomorrow at 11:00", "12-25T11:00"]]);
  await w.run("2026-12-26T12:00"); let m = w.take(); same("2 hours before: once, however often it wakes", m.map(x => [x.to, x.title, when(x)]), [[a.name, "GW17 deadline in 2 hours", "12-26T09:00"]]);
  same("it opens the Squad page and is dropped before the deadline", [m[0].navigate, +m[0].h.TTL, m[0].h.Topic, m[0].data.at], [ORIGIN + "/?n=1#squad", 105 * 60, "dl-17___", "2026-12-26T11:00:00.000Z"]);
  // matches in: the review arrives in the 02:05 run, and waits for 08:00
  w.news = { ...w.news, generated: "2026-12-28T02:06:00Z", last_gw: 17, done_gw: 17, next_gw: 18 }; w.now = t("2026-12-28T02:10"); await w.run("2026-12-28T12:00");
  m = w.take(); same("the review, once each, after 08:00", m.map(x => [x.to, x.title, when(x)]).sort(), [[a.name, "Your GW17 review is in", "12-28T08:00"], [c.name, "Your GW17 review is in", "12-28T08:00"]].sort()); ok("it expires at 22:00", +m[0].h.TTL === 14 * 3600);
  await w.run("2026-12-29T19:00"); same("GW18's reminders", w.take().map(x => [x.to, when(x)]), [[b.name, "12-28T18:00"], [a.name, "12-29T16:00"]]);
  ok("only one signature per push service per half day", w.hub.tokens && Object.keys(w.hub.tokens).length === 2);
  // somebody who joins inside the window isn't told what the app has just shown them
  const w2 = world({ now: t("2026-12-26T09:30") }); await w2.join({ dl: 2 }); w2.take(); await w2.run("2026-12-26T12:00"); same("joined 90 minutes before: no reminder for this one", w2.take().length, 0);
  // changing from 24 hours to 2 hours after the first has gone
  const w3 = world(), z = await w3.join({ dl: 24 }); w3.take(); await w3.run("2026-12-25T13:00"); same("told the day before", w3.take().length, 1); await w3.call("/update", { ...z.key, prefs: { dl: 2 } }); await w3.run("2026-12-26T12:00"); same("not told twice about one deadline", w3.take().length, 0);
  // FPL moves the deadline after the reminder went
  const w4 = world(); await w4.join({ dl: 2 }); w4.take(); await w4.run("2026-12-26T09:30"); w4.news = { ...w4.news, generated: "2026-12-26T09:20:00Z", deadlines: [{ gw: 17, at: "2026-12-26T13:00:00Z" }] }; await w4.run("2026-12-26T14:00"); same("a moved deadline isn't announced twice", w4.take().length, 1);
  // asleep over the reminder time
  const w5 = world(); await w5.join({ dl: 2 }); w5.take(); await w5.run("2026-12-26T08:00"); w5.now = t("2026-12-26T10:10"); await w5.run("2026-12-26T10:20"); same("a late start still helps", w5.take().map(x => x.title), ["GW17 deadline in 50 minutes"]);
  const w6 = world(); await w6.join({ dl: 2 }); w6.take(); await w6.run("2026-12-26T08:00"); w6.now = t("2026-12-26T10:40"); await w6.run("2026-12-26T13:00"); same("but not in the last half hour", w6.take().length, 0);
}

/* ---------- 7. player news ---------- */
{
  const w = world(), a = await w.join({ news: true }, [10, 11, 12, 13]), b = await w.join({ news: true }, [99]), c = await w.join({ dl: 2 }, [10]); w.take();
  const run = async (at, gen, out, to) => { w.news = { ...w.news, generated: gen + ":00Z", out: { 5: ["Old news", 0, "knee injury"], ...out } }; w.now = t(at); await w.run(to || at); return w.take("news"); };
  await w.run("2026-12-24T12:05"); same("the first look is never news", w.take().length, 0);
  let m = await run("2026-12-24T18:10", "2026-12-24T18:03", { 10: ["Saka", 75, "thigh injury, 75% chance of playing"], 20: ["Someone", 0, "ankle injury"] }, "2026-12-24T19:00");
  same("only the owner hears, once", m.map(x => [x.to, x.title, x.body, x.navigate]), [[a.name, "Saka: doubt", "Thigh injury, 75% chance of playing.", ORIGIN + "/?p=10#players"]]); ok("no topic, so nothing is swallowed", !m[0].h.Topic);
  m = await run("2026-12-24T21:00", "2026-12-24T20:55", { 10: ["Saka", 0, "thigh injury, expected back 9 Jan"], 11: ["Palmer", 50, "knock, 50% chance of playing"], 12: ["Isak", 0, "groin injury"] }, "2026-12-25T07:55"); same("a second one the same day waits", m.length, 0);
  w.news = { ...w.news, generated: "2026-12-25T08:03:00Z", out: { 10: ["Saka", 0, "thigh injury, expected back 9 Jan"], 11: ["Palmer", 50, "knock, 50% chance of playing"] } }; await w.run("2026-12-25T20:00"); m = w.take("news");
  same("then comes as one message, without the player who is fit again", m.map(x => [x.title, x.body, when(x)]), [["2 of your players are flagged", "Saka: thigh injury, expected back 9 Jan. Palmer: knock, 50% chance of playing.", "12-25T14:10"]]);
  m = await run("2026-12-26T12:00", "2026-12-26T11:55", { 10: ["Saka", 25, "25% chance of playing"], 11: ["Palmer", 50, "x"] }, "2026-12-26T21:00"); same("better news isn't sent", m.length, 0);
  m = await run("2026-12-27T02:10", "2026-12-27T02:06", { 10: ["Saka", 0, "out"], 11: ["Palmer", 50, "x"] }, "2026-12-27T12:00"); same("at night it waits for 08:00", m.map(when), ["12-27T08:00"]);
  m = await run("2026-12-29T09:00", "2026-12-29T08:06", { 10: ["Saka", 0, "out"], 11: ["Palmer", 0, "x"] }, "2026-12-31T15:00"); same("three a week at most", m.length, 0);
  m = await run("2027-01-01T09:00", "2027-01-01T08:06", { 10: ["Saka", 0, "out"], 11: ["Palmer", 0, "x"], 13: ["Rice", 0, "calf injury"] }, "2027-01-01T09:30"); same("a week after the first there's room again, and old news has gone", m.map(x => x.title), ["Rice: out"]);
  same("the others heard nothing", [b, c].flatMap(d => w.take().filter(x => x.to === d.name && x.data.k === "news")).length, 0);
  // changes to the squad while something waits
  const w2 = world(), d = await w2.join({ news: true }, [10]); await w2.run("2026-12-24T12:05"); w2.take(); w2.news = { ...w2.news, generated: "2026-12-24T22:10:00Z", out: { ...w2.news.out, 10: ["Saka", 0, "out"] } }; w2.now = t("2026-12-24T22:15"); await w2.run("2026-12-24T23:00"); same("held overnight", w2.count("held"), 1);
  await w2.call("/update", { ...d.key, prefs: { news: true }, players: [11] }); same("sold: no longer his news", w2.count("held"), 0); await w2.run("2026-12-25T09:00"); same("and nothing is sent", w2.take().length, 0);
  // files that aren't right
  const w3 = world(); await w3.join({ news: true }, [10]); await w3.run("2026-12-24T12:05"); w3.take(); const all = Object.fromEntries(Array.from({ length: 80 }, (_, i) => [i + 6, ["P" + i, 0, "x"]]));
  w3.news = { ...w3.news, generated: "2026-12-24T13:00:00Z", out: all }; await w3.run("2026-12-24T13:00"); same("80 new flags at once is a repaired file, not news", w3.take().length, 0);
  w3.news = { ...w3.news, generated: "2026-12-24T14:00:00Z", out: null }; await w3.run("2026-12-24T14:10"); w3.news = "<html>"; await w3.run("2026-12-24T14:20"); w3.siteDown = true; await w3.run("2026-12-24T14:30"); w3.siteDown = false; w3.newsStatus = 404; await w3.run("2026-12-24T14:40"); w3.newsStatus = 200;
  w3.news = { generated: "2026-12-24T15:00:00Z", season: "2026-2027", done_gw: 16, deadlines: [{ gw: 17, at: "2026-12-26T11:00:00Z" }], out: { ...all, 200: ["New", 0, "y"] } }; await w3.run("2026-12-24T15:10"); same("a missing, broken or empty file changes nothing", w3.take().length, 0);
  // a new season reuses the numbers
  w3.news = { ...w3.news, generated: "2027-08-01T08:00:00Z", season: "2027-2028", done_gw: 0, out: { 10: ["Another player", 0, "x"] } }; w3.now = t("2026-12-24T15:15"); await w3.run("2026-12-24T15:20"); same("a new season clears the old player numbers and tells nobody", [w3.take().length, w3.db.prepare("SELECT players FROM subs").get().players], [0, ""]);
}

/* ---------- 8. dead devices, refusals and busy push services ---------- */
{
  const w = world(), ds = []; for (let i = 0; i < 6; i++) ds.push(await w.join({ dl: 2, review: true })); w.take();
  const codes = { [ds[0].endpoint]: 410, [ds[1].endpoint]: 404, [ds[2].endpoint]: 429, [ds[3].endpoint]: "timeout", [ds[4].endpoint]: 403 }; w.status = u => codes[u] || 201; w.retryAfter = "900"; w.tries = 0;
  await w.run("2026-12-26T09:10"); same("gone devices are deleted", w.count("subs"), 4); same("the working one hears once", w.take().map(x => x.to), [ds[5].name]); same("one request each", w.tries, 6);
  codes[ds[2].endpoint] = 201; await w.run("2026-12-26T09:14"); await w.run("2026-12-26T12:00"); same("told to wait 15 minutes: sent then", w.take().map(x => [x.to, x.title, when(x)]), [[ds[2].name, "GW17 deadline in 2 hours", "12-26T09:15"]]);
  same("no answer: it may have arrived, so it isn't repeated", w.tries, 7);
  // refused five times running
  for (let g = 18; g < 23; g++) { w.news = { ...w.news, generated: `2027-02-${g}T07:00:00Z`, deadlines: [{ gw: g, at: `2027-02-${g}T11:00:00Z` }] }; w.now = t(`2027-02-${g}T08:55`); await w.run(`2027-02-${g}T09:05`); }
  same("refused five times in a row: deleted", w.db.prepare("SELECT COUNT(*) AS n FROM subs WHERE endpoint = ?").get(ds[4].endpoint).n, 0);
  // the push service is down for the whole window
  const w2 = world(); await w2.join({ dl: 2 }); w2.take(); w2.tries = 0; w2.status = () => 503; await w2.run("2026-12-26T13:00"); same("four tries, then it stops", w2.tries, 4); w2.status = () => 201; await w2.run("2026-12-26T14:00"); same("nothing after the deadline", [w2.take().length, w2.count("queue")], [0, 0]);
  // long unused
  const w3 = world(), old = await w3.join({ dl: 2 }), used = await w3.join({ dl: 2 }); w3.take(); w3.siteDown = true; w3.now += 100 * DAY; await w3.call("/update", { ...used.key, prefs: { dl: 2 } }); await w3.run(new Date(w3.now).toISOString()); same("100 days: both kept", w3.count("subs"), 2);
  w3.now += 21 * DAY; await w3.run(new Date(w3.now).toISOString()); same("121 days without opening: deleted, the other kept", [w3.count("subs"), w3.db.prepare("SELECT endpoint FROM subs").get().endpoint], [1, used.endpoint]);
}

/* ---------- 8b. switched off: the site has no news.json ---------- */
{
  const w = world(); await w.join({ dl: 2 }); w.take(); await w.run("2026-12-25T12:00"); w.newsStatus = 404; await w.run("2026-12-26T09:20"); same("no news.json: nothing is sent, even for a deadline it knew about", w.take().length, 0);
  w.newsStatus = 200; await w.run("2026-12-26T09:30"); same("back again: the reminder goes, once", w.take().map(x => x.title), ["GW17 deadline in 2 hours"]);
}

/* ---------- 9. many people: batches, and overlapping wake-ups ---------- */
{
  const w = world(), one = await device(), put = w.db.prepare("INSERT INTO subs (id, endpoint, p256dh, auth, seen, dl, dl_since, news, review, review_since, players) VALUES (?, ?, ?, ?, ?, 2, 0, 1, 1, 0, ',10,')");
  for (let i = 0; i < 230; i++) { const e = `https://fcm.googleapis.com/fcm/send/many${i}`; w.devices.set(e, one); put.run("id" + i, e, one.p256dh, one.auth, w.now); }
  let most = 0, asked = 0; const f = globalThis.fetch; globalThis.fetch = (...a) => { asked++; return f(...a); }; const send = w.hub.send.bind(w.hub); w.hub.send = async x => { asked = 0; const r = await send(x); most = Math.max(most, asked); return r; };
  await w.run("2026-12-26T09:00"); let m = w.take(); same("230 devices, one each", [m.length, new Set(m.map(x => x.to)).size], [230, 230]); ok("never more than 20 at a time", most <= App.BATCH && w.runs >= 11, `${most} ${w.runs}`);
  // two wake-ups at once
  w.news = { ...w.news, generated: "2026-12-28T08:03:00Z", done_gw: 17, last_gw: 17, out: { ...w.news.out, 10: ["Saka", 0, "out"] } }; w.now = t("2026-12-28T09:00"); console.log = () => {};
  await Promise.all([w.hub.tick(w.now), w.hub.tick(w.now), w.hub.alarm(), w.hub.alarm()]); while (w.alarm) { w.alarm = null; await Promise.all([w.hub.alarm(), w.hub.tick(w.now)]); } console.log = LOG;
  m = w.take(); same("four wake-ups on top of each other: still one each", [m.filter(x => x.data.k === "review").length, m.filter(x => x.data.k === "news").length, new Set(m.map(x => x.to + x.data.k)).size], [230, 230, 460]);
  // the hourly limit on new devices
  const h = Math.floor(w.now / HOUR); w.hub.set("joins", { hour: h, n: 300 }); same("a flood of new devices is turned away", (await w.join({ dl: 2 })).res.status, 429); w.now += HOUR; same("for an hour", (await w.join({ dl: 2 })).res.status, 200);
}
{ // junk sign-ups can't lock real people out, or use up the day's database work
  const w = world(); let counted = 0; const all = w.hub.all.bind(w.hub); w.hub.all = (q, ...a) => { if (/COUNT\(\*\) AS n FROM subs/.test(q)) counted++; return all(q, ...a); };
  console.log = () => {}; w.status = () => 403; for (let i = 0; i < 400; i++) await w.join({ dl: 2 }); w.status = () => 201; console.log = LOG;
  same("400 refused sign-ups: the next real one still gets in", (await w.join({ dl: 2 })).res.status, 200); same("the devices were counted once, not each time", counted, 1); same("and only the real one uses a place", w.hub.get("joins").n, 1);
  w.hub.tried.n = 2000; const before = w.tries; same("a flood of junk stops reaching the push services", [(await w.join({ dl: 2 })).res.status, w.tries], [429, before]);
  w.now += HOUR; w.hub.people = { at: w.now, n: App.MAX_DEVICES }; same("full is full", (await w.join({ dl: 2 })).res.body.code, "full"); const d = await (async () => { w.hub.people = null; return w.join({ dl: 2 }); })(); w.hub.people.n = App.MAX_DEVICES; await w.call("/unsubscribe", d.key); same("until somebody leaves", (await w.join({ dl: 2 })).res.status, 200);
}
{ // news held overnight that gets better before the morning
  const w = world({ now: t("2026-12-24T22:30") }); await w.join({ news: true }, [10, 11]); w.take(); const say = out => { w.news = { ...w.news, generated: new Date(w.now).toISOString(), out: { ...w.news.out, ...out } }; };
  await w.run("2026-12-24T22:35"); say({ 10: ["Saka", 0, "knee injury"], 11: ["Rice", 0, "ill"] }); await w.run("2026-12-24T23:00"); say({ 10: ["Saka", 75, "knee injury, 75% chance of playing"], 11: ["Rice", 100, ""] }); await w.run("2026-12-25T09:00");
  same("the morning message has the latest news, not last night's", w.take().map(x => [x.title, x.body]), [["Saka: doubt", "Knee injury, 75% chance of playing."]]);
}

/* ---------- 10. never at night, never more than a few a week, whatever happens ---------- */
{
  let seed = 7; const rnd = k => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) % k, w = world({ now: t("2026-12-20T00:00") }), ds = [];
  for (let i = 0; i < 6; i++) ds.push(await w.join({ dl: [2, 24][i % 2], news: true, review: true }, [10, 11, 12, 13, 14, 15])); w.take(); w.status = () => rnd(9) ? 201 : [429, 503, "timeout"][rnd(3)];
  const DL = [[16, "2026-12-22T18:00"], [17, "2026-12-26T11:00"], [18, "2026-12-29T18:00"], [19, "2027-01-01T18:30"], [20, "2027-01-05T18:00"], [21, "2027-01-16T11:00"]], KO = [2, 1.5, 1.5, 1.5, 2, 2]; let out = {};
  for (; w.now < t("2027-01-18T00:00"); ) { const g = DL.filter(([, d], i) => t(d) + KO[i] * DAY < w.now).map(x => x[0]).pop() || 15; for (let i = 10; i < 16; i++) if (!rnd(6)) out = { ...out, [i]: ["P" + i, [0, 25, 50, 75, 100][rnd(5)], "words"] };
    w.news = { generated: new Date(w.now).toISOString(), season: "2026-2027", done_gw: g, deadlines: DL.filter(([, d]) => t(d) > w.now).map(([gw, d]) => ({ gw, at: d + ":00Z" })), out }; await w.run(new Date(w.now + 6 * HOUR - 5 * MIN).toISOString()); }
  const m = w.take(); ok("something was sent", m.length > 60, String(m.length)); same("none between 22:00 and 08:00", m.filter(x => R.quiet(x.at)).length, 0);
  same("no message twice", m.length, new Set(m.map(x => x.to + "|" + (x.data.k === "news" ? x.at : x.data.k + x.data.gw))).size);
  const per = ds.map(d => { const l = m.filter(x => x.to === d.name), wk = k => Math.max(...l.map(a => l.filter(b => b.at >= a.at && b.at < a.at + 7 * DAY - 6 * HOUR && (!k || b.data.k === k)).length)); return [wk("news"), wk()]; });
  // (six hours short of seven days, because a message a push service put off can land late)
  ok("at most three player messages in any seven days", per.every(x => x[0] <= 3), JSON.stringify(per)); ok("and eight of any kind in the busiest festive week", per.every(x => x[1] <= 8), JSON.stringify(per));
  if (process.env.LOUD) LOG("busiest week per device [news, all]", JSON.stringify(per));
}

console.log(`${n - bad} checks passed, ${bad} failed`); process.exit(bad ? 1 : 0);
