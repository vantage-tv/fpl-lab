// FPL Lab notifications: a Cloudflare Worker that keeps the devices that asked for notifications and sends them.
//
//   GET  /key          the public key a browser needs to sign up
//   POST /subscribe    {sub, prefs, players}          sends one “Notifications are on” message, and saves only if it's accepted
//   POST /update       {endpoint, auth, prefs, players, sub?}   new choices or players; sub = the browser changed its address
//   POST /unsubscribe  {endpoint, auth}               deletes everything held about the device
//   POST /test         {endpoint, auth}               one test message
//   GET  /             what it last saw and what's next (no secrets, no numbers of people)
//
// Every 5 minutes it reads the site's news.json (made by the engine) and works out who should hear what. Everything is kept
// in one Durable Object (Hub), a small database that does one thing at a time, so no message can be picked up twice.
// push/README.md explains the choices.

import { encrypt, newVapid, vapidHeader, b64u } from "./webpush.js";
import { MIN, HOUR, DAY, allowedEndpoint, cleanSub, cleanPrefs, cleanPlayers, quiet, untilQuiet, plannedAt, dueDeadlines, parseNews, newsDiff, deadlineText, newsText, reviewText, welcomeText, payload } from "./rules.js";

export const BATCH = 20;                    // messages per run: about 0.3 ms of processor time each, inside the free plan's 10 ms (and its 50 requests)
export const MAX_DEVICES = 5000;            // see “How many people it carries” in the README
const NEW_PER_HOUR = 300;                   // sign-ups accepted in an hour, whoever they come from
const TRIES_PER_HOUR = 2000;                // sign-ups looked at in an hour, junk included, so nobody can use this to flood a push service
const KEEP = 120 * DAY;                     // deleted after this long without opening FPL Lab (longer than the summer break)
const NEWS_GAP = 20 * HOUR, NEWS_WEEK = 3, ALL_WEEK = 6;      // player news: one a day, three in any seven days, and none once six messages of any kind have gone
const HELD = 3 * DAY;                       // player news waiting longer than this is old news
const MAX_BODY = 4096, TESTS = 5;

const reply = (o, status = 200, cors = {}) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...cors } });
const no = (status, code, error) => ({ status, body: { ok: false, code, error } });
const siteUrl = env => (env.SITE_URL || "https://fpllab.co.uk/").replace(/\/?$/, "/");

function corsFor(origin, env) {
  const ok = origin && String(env.ALLOWED_ORIGINS || "").split(",").map(s => s.trim()).filter(Boolean).includes(origin);
  return ok ? { "Access-Control-Allow-Origin": origin, "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "86400", "Vary": "Origin" } : null;
}
const hub = env => env.HUB.get(env.HUB.idFromName("hub"), { locationHint: "weur" });
const ask = async (env, path, body) => { const r = await hub(env).fetch("https://hub" + path, { method: "POST", body: JSON.stringify(body || {}) }); return { status: r.status, body: await r.json() }; };

// Reads at most MAX_BODY bytes, whatever the length header says.
async function readBody(request) {
  if (!/^application\/json\b/i.test(request.headers.get("Content-Type") || "") || +(request.headers.get("Content-Length") || 0) > MAX_BODY || !request.body) return null;
  const rd = request.body.getReader(), parts = []; let n = 0;
  for (;;) { const { done, value } = await rd.read(); if (done) break; n += value.length; if (n > MAX_BODY) { rd.cancel().catch(() => {}); return null; } parts.push(value); }
  const all = new Uint8Array(n); let at = 0; for (const p of parts) { all.set(p, at); at += p.length; }
  try { const o = JSON.parse(new TextDecoder().decode(all)); return o && typeof o === "object" && !Array.isArray(o) ? o : null; } catch (e) { return null; }
}

export default {
  async scheduled(event, env, ctx) { ctx.waitUntil(ask(env, "/tick")); },
  async fetch(request, env) {
    const url = new URL(request.url), origin = request.headers.get("Origin"), cors = corsFor(origin, env), path = url.pathname;
    if (request.method === "OPTIONS") return new Response(null, { status: cors ? 204 : 403, headers: cors || {} });
    const about = request.method === "GET" && path === "/";
    const known = path === "/key" ? "GET" : ["/subscribe", "/update", "/unsubscribe", "/test"].includes(path) ? "POST" : null;
    if (!known && !about) return reply({ ok: false, error: "Not found" }, 404, cors || {});
    if (!about && request.method !== known) return reply({ ok: false, error: `Only ${known}` }, 405, cors || {});
    if (!about && !cors) return reply({ ok: false, error: "Only FPL Lab can use this" }, 403);          // no Origin header counts as somewhere else
    if (env.LIMITER) try {
      const { success } = await env.LIMITER.limit({ key: request.headers.get("CF-Connecting-IP") || "anon" });
      if (!success) return reply({ ok: false, code: "busy", error: "Too many tries just now. Wait a minute and try again." }, 429, { ...(cors || {}), "Retry-After": "60" });
    } catch (e) { /* if the limiter itself fails, let the request through */ }
    try {
      if (about) { const r = await ask(env, "/about"); return reply(r.body, r.status); }
      if (path === "/key") { const r = await ask(env, "/key"); return reply(r.body, r.status, cors); }
      const b = await readBody(request), bad = reply({ ok: false, code: "bad", error: "That request wasn’t understood." }, 400, cors);
      if (!b) return bad;
      const msg = {};
      if (path === "/subscribe" || b.sub) { msg.sub = await cleanSub(b.sub); if (!msg.sub) return bad; }
      if (path !== "/subscribe") { if (!allowedEndpoint(b.endpoint) || typeof b.auth !== "string" || b.auth.length > 40) return bad; msg.endpoint = b.endpoint; msg.auth = b.auth.replace(/=+$/, ""); }
      if (path === "/subscribe" || path === "/update") {
        if (path === "/subscribe" || b.prefs) { msg.prefs = cleanPrefs(b.prefs); if (!msg.prefs) return bad; }
        if (path === "/subscribe" || b.players) msg.players = cleanPlayers(b.players);
      }
      const r = await ask(env, path, msg);
      return reply(r.body, r.status, cors);
    } catch (e) { console.log("failed:", path, e && e.message); return reply({ ok: false, code: "down", error: "The notification service isn’t answering. Try again in a few minutes." }, 503, cors || {}); }
  },
};

/* ---------- the one database ---------- */
export class Hub {
  constructor(ctx, env) {
    this.ctx = ctx; this.env = env; this.sql = ctx.storage.sql; this.clock = () => Date.now();
    this.sql.exec(`CREATE TABLE IF NOT EXISTS subs (id TEXT PRIMARY KEY, endpoint TEXT, p256dh TEXT, auth TEXT, seen INTEGER, dl INTEGER, dl_since INTEGER, news INTEGER, review INTEGER,
      review_since INTEGER, players TEXT, news_next INTEGER DEFAULT 0, log TEXT DEFAULT '[]', fails INTEGER DEFAULT 0, tests TEXT DEFAULT '') WITHOUT ROWID`);
    // waiting to go: one row per device and message, removed before it's sent
    this.sql.exec("CREATE TABLE IF NOT EXISTS queue (sub TEXT, key TEXT, body TEXT, due INTEGER, until INTEGER, tries INTEGER DEFAULT 0, PRIMARY KEY (key, sub)) WITHOUT ROWID");
    // player news waiting for its turn: quiet hours, or one already sent today
    this.sql.exec("CREATE TABLE IF NOT EXISTS held (sub TEXT, player INTEGER, info TEXT, added INTEGER, PRIMARY KEY (sub, player)) WITHOUT ROWID");
    this.sql.exec("CREATE TABLE IF NOT EXISTS facts (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID");
    // The key pair is made once, before anything else can run, and never leaves this storage.
    ctx.blockConcurrencyWhile(async () => { if (!this.get("vapid")) this.set("vapid", await newVapid()); });
  }
  all(q, ...a) { return this.sql.exec(q, ...a).toArray(); }
  get(k) { const r = this.all("SELECT v FROM facts WHERE k = ?", k)[0]; return r ? JSON.parse(r.v) : null; }
  set(k, v) { this.sql.exec("INSERT INTO facts (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", k, JSON.stringify(v)); }
  async idOf(endpoint) { return b64u(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(endpoint))); }
  forget(id) { if (this.people) this.people.n--; for (const t of ["subs WHERE id", "queue WHERE sub", "held WHERE sub"]) this.sql.exec(`DELETE FROM ${t} = ?`, id); }
  site() { return siteUrl(this.env); }
  // how many devices there are. Counting reads every row, and the free plan limits rows read, so it's counted once an hour
  devices(now) { if (!this.people || now - this.people.at > HOUR) this.people = { at: now, n: this.all("SELECT COUNT(*) AS n FROM subs")[0].n }; return this.people.n; }

  async fetch(request) {
    const path = new URL(request.url).pathname, msg = await request.json(), now = this.clock();
    if (path === "/tick") return reply(await this.tick(now));
    if (path === "/key") return reply({ ok: true, key: this.get("vapid").pub });
    if (path === "/about") return reply(this.about(now));
    const r = path === "/subscribe" ? await this.subscribe(msg, now) : await this.known(path, msg, now);
    return reply(r.body, r.status);
  }

  about(now) {
    const n = this.get("news"), iso = t => t == null ? null : new Date(t).toISOString();
    return { ok: true, name: "FPL Lab notifications", last_check: iso(this.get("tick")), site_data_from: iso(n && n.generated), quiet_now: quiet(now),
      next_reminders: (n ? n.deadlines : []).flatMap(d => [24, 2].map(h => ({ gw: d.gw, hours_before: h, at: iso(plannedAt(d.at, h)) }))).filter(x => Date.parse(x.at) > now).slice(0, 4) };
  }

  /* ---------- requests from the app ---------- */
  save(id, sub, prefs, players, now) {
    const old = this.all("SELECT dl, dl_since, review, review_since FROM subs WHERE id = ?", id)[0];
    const dlSince = old && old.dl === prefs.dl ? old.dl_since : now, rvSince = old && old.review === prefs.review ? old.review_since : now;
    this.sql.exec(`INSERT INTO subs (id, endpoint, p256dh, auth, seen, dl, dl_since, news, review, review_since, players) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT (id) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, seen = excluded.seen, dl = excluded.dl, dl_since = excluded.dl_since, news = excluded.news,
      review = excluded.review, review_since = excluded.review_since, players = excluded.players`, id, sub.endpoint, sub.p256dh, sub.auth, now, prefs.dl, dlSince, prefs.news, prefs.review, rvSince, prefs.news ? players : "");
    // drop anything waiting that no longer fits: news about players he no longer has, kinds he has turned off
    for (const h of this.all("SELECT player FROM held WHERE sub = ?", id)) if (!prefs.news || !players.includes(`,${h.player},`)) this.sql.exec("DELETE FROM held WHERE sub = ? AND player = ?", id, h.player);
    if (!prefs.dl) this.sql.exec("DELETE FROM queue WHERE sub = ? AND key LIKE 'dl:%'", id);
    if (!prefs.news) this.sql.exec("DELETE FROM queue WHERE sub = ? AND key LIKE 'news:%'", id);
    if (!prefs.review) this.sql.exec("DELETE FROM queue WHERE sub = ? AND key LIKE 'review:%'", id);
  }
  async subscribe({ sub, prefs, players }, now) {
    const id = await this.idOf(sub.endpoint), old = this.all("SELECT auth FROM subs WHERE id = ?", id)[0], hour = Math.floor(now / HOUR);
    const joined = () => { const c = this.get("joins"); return c && c.hour === hour ? c.n : 0; };
    if (old && old.auth === sub.auth) { this.save(id, sub, prefs, players, now); return { status: 200, body: { ok: true } }; }
    if (!old) {
      // junk is counted apart, and only in memory: it mustn't use up the places of real people, or the day's database writes
      if (!this.tried || this.tried.hour !== hour) this.tried = { hour, n: 0 };
      if (joined() >= NEW_PER_HOUR || ++this.tried.n > TRIES_PER_HOUR) return no(429, "busy", "Lots of people are signing up just now. Try again in an hour.");
      if (this.devices(now) >= MAX_DEVICES) return no(503, "full", "Notifications are full for now, so no more devices can join.");
    }
    // The first message proves the address works. Nothing is saved unless the push service takes it.
    const r = await this.post(sub, payload(this.site(), "hello", welcomeText(prefs), "?n=1#settings", "hello"), { ttl: 600, topic: "hello", urgent: true }, now);
    if (!r.ok) return r.dead ? no(410, "gone", "Your browser’s sign-up had expired. Try again.") : no(502, "refused", "Your browser’s push service didn’t accept the message. Try again in a few minutes.");
    this.save(id, sub, prefs, players, now);
    if (!old) { this.set("joins", { hour, n: joined() + 1 }); this.devices(now); this.people.n++; }
    return { status: 200, body: { ok: true, sent: true } };
  }
  // for a device already here: it must show the secret its browser made when it signed up
  async known(path, msg, now) {
    const id = await this.idOf(msg.endpoint), s = this.all("SELECT * FROM subs WHERE id = ?", id)[0];
    if (!s || s.auth !== msg.auth) return path === "/unsubscribe" ? { status: 200, body: { ok: true } } : no(404, "unknown", "This device isn’t signed up.");
    if (path === "/unsubscribe") { this.forget(id); return { status: 200, body: { ok: true } }; }
    if (path === "/test") {
      const day = new Date(now).toISOString().slice(0, 10), n = s.tests.startsWith(day) ? +s.tests.slice(11) : 0;
      if (n >= TESTS) return no(429, "tests", `That’s ${TESTS} tests today. Try again tomorrow.`);
      this.sql.exec("UPDATE subs SET tests = ?, seen = ? WHERE id = ?", `${day}:${n + 1}`, now, id);
      const r = await this.post(s, payload(this.site(), "test", { title: "It works", body: "This is a test from FPL Lab. Notifications will look like this." }, "?n=1#settings", "test"), { ttl: 600, topic: "test", urgent: true }, now);
      if (r.dead) { this.forget(id); return no(404, "unknown", "This device isn’t signed up any more. Turn a switch off and on again."); }
      return r.ok ? { status: 200, body: { ok: true } } : no(502, "refused", "The test wasn’t accepted. Try again in a few minutes.");
    }
    const prefs = msg.prefs || { dl: s.dl, news: s.news, review: s.review }, players = msg.players ?? s.players;
    if (msg.sub && msg.sub.endpoint !== s.endpoint) {           // the browser gave the device a new address: carry everything over
      const to = await this.idOf(msg.sub.endpoint);
      if (!this.all("SELECT 1 FROM subs WHERE id = ?", id)[0]) return no(404, "unknown", "This device isn’t signed up.");
      this.sql.exec("DELETE FROM subs WHERE id = ?", to);
      this.sql.exec("UPDATE subs SET id = ?, endpoint = ?, fails = 0 WHERE id = ?", to, msg.sub.endpoint, id);
      for (const t of ["queue", "held"]) this.sql.exec(`UPDATE OR REPLACE ${t} SET sub = ? WHERE sub = ?`, to, id);
      this.save(to, msg.sub, prefs, players, now);
    } else this.save(id, msg.sub || s, prefs, players, now);
    return { status: 200, body: { ok: true } };
  }

  /* ---------- working out who should hear what ---------- */
  async tick(now) {
    let news = null, seen = "no answer";
    try {
      // a new address every 5 minutes, because the site's own cache keeps files that long
      const r = await fetch(`${this.site()}news.json?t=${Math.floor(now / (5 * MIN))}`, { signal: AbortSignal.timeout(8000) });
      seen = r.status; if (r.ok) news = parseNews(await r.json());
    } catch (e) { seen = e.message; }
    this.set("tick", now);
    if (news) this.absorb(news, now);
    this.sql.exec("DELETE FROM queue WHERE until <= ?", now);
    this.sql.exec("DELETE FROM held WHERE added <= ?", now - HELD);
    const day = new Date(now).toISOString().slice(0, 10);
    if (this.get("swept") !== day) this.sweep(now, day);
    if (seen === 404) { console.log("news.json isn’t on the site, so notifications are off"); return { planned: [], sent: 0, off: true }; }     // the owner has switched them off
    const planned = this.plan(now), sent = await this.send(now);
    console.log(JSON.stringify({ at: new Date(now).toISOString(), news: seen, planned, ...sent }));
    return { planned, ...sent };
  }
  async alarm() { console.log(JSON.stringify({ more: true, ...await this.send(this.clock()) })); }

  absorb(n, now) {
    const was = this.get("news");
    if (was && n.generated <= was.generated) return;                                   // the same file again, or an older copy
    const facts = { generated: n.generated, season: n.season, done: n.done, deadlines: n.deadlines };
    if (was && was.season !== n.season) {                                              // a new season: player numbers start again
      this.set("levels", null); this.sql.exec("UPDATE subs SET players = ''"); this.sql.exec("DELETE FROM held");
    } else if (was) {
      if (n.done > was.done) this.set("review", { gw: n.done, at: now });
      else facts.done = was.done;
    }
    this.set("news", facts);
    if (!n.out) return;                                                                // this run had no FPL news: keep what we knew
    const d = newsDiff(this.get("levels"), n.out);
    if (d.sudden) console.log("Too many new flags at once: treated as a repaired file, nobody told");
    for (const w of d.worse) this.sql.exec("INSERT OR REPLACE INTO held (sub, player, info, added) SELECT id, ?, ?, ? FROM subs WHERE news = 1 AND players LIKE ?", w.id, JSON.stringify({ n: w.n, level: w.level, words: w.words }), now, `%,${w.id},%`);
    for (const { player } of this.all("SELECT DISTINCT player FROM held")) {           // what's waiting must still be true when it goes
      const v = n.out[player];
      if (!v || v.level >= 100) this.sql.exec("DELETE FROM held WHERE player = ?", player);        // fit again before anyone was told
      else { const info = JSON.stringify({ n: v.n, level: v.level, words: v.words }); this.sql.exec("UPDATE held SET info = ? WHERE player = ? AND info <> ?", info, player, info); }
    }
    this.set("levels", d.levels);
  }

  // Puts each due message in the queue, once. The note that it's done and the rows are written together.
  plan(now) {
    const news = this.get("news"), made = []; if (!news || quiet(now)) return made;
    const jobs = this.get("jobs") || {}, had = JSON.stringify(jobs);
    for (const d of dueDeadlines(news.deadlines, now)) {
      const job = `dl:${news.season}:${d.gw}`; if (jobs[`${job}:${d.lead}`]) continue;
      jobs[`${job}:${d.lead}`] = now; made.push(`${job}:${d.lead}`);
      this.sql.exec("INSERT OR IGNORE INTO queue (sub, key, body, due, until) SELECT id, ?, ?, ?, ? FROM subs WHERE dl = ? AND dl_since <= ?", job, JSON.stringify({ gw: d.gw, at: d.at }), now, d.at - 15 * MIN, d.lead, d.planned);
    }
    const r = this.get("review");
    if (r && now - r.at < 3 * DAY) {
      const job = `review:${news.season}:${r.gw}`;
      if (!jobs[job]) { jobs[job] = now; made.push(job);
        this.sql.exec("INSERT OR IGNORE INTO queue (sub, key, body, due, until) SELECT id, ?, ?, ?, ? FROM subs WHERE review = 1 AND review_since <= ?", job, JSON.stringify({ gw: r.gw }), now, now + DAY, r.at); }
    }
    for (const k of Object.keys(jobs)) if (now - jobs[k] > 60 * DAY) delete jobs[k];
    if (JSON.stringify(jobs) !== had) this.set("jobs", jobs);
    return made;
  }

  // Takes up to BATCH messages out of the queue and sends them. A message is removed before it goes, so if this stops
  // half-way somebody may miss one, but nobody can get it twice.
  async send(now) {
    if (quiet(now)) return { sent: 0, waiting: 0 };
    const go = [];
    for (const q of this.all("SELECT q.sub, q.key, q.body, q.until, q.tries, s.endpoint, s.p256dh, s.auth, s.log FROM queue q JOIN subs s ON s.id = q.sub WHERE q.due <= ? ORDER BY q.key LIMIT ?", now, BATCH)) {
      this.sql.exec("DELETE FROM queue WHERE sub = ? AND key = ?", q.sub, q.key);
      if (q.until <= now) continue;
      const log = JSON.parse(q.log).filter(x => now - x[0] < 8 * DAY);
      if (!q.tries) { if (log.some(x => x[1] === q.key)) continue; log.push([now, q.key]); this.sql.exec("UPDATE subs SET log = ? WHERE id = ?", JSON.stringify(log), q.sub); }
      go.push(q);
    }
    for (const s of go.length < BATCH ? this.all("SELECT DISTINCT h.sub, s.* FROM held h JOIN subs s ON s.id = h.sub WHERE s.news_next <= ? LIMIT ?", now, BATCH - go.length) : []) {
      const log = JSON.parse(s.log).filter(x => now - x[0] < 8 * DAY), week = log.filter(x => now - x[0] < 7 * DAY), told = week.filter(x => x[1].startsWith("news:"));
      if (told.length >= NEWS_WEEK || week.length >= ALL_WEEK) {              // a full week: look again when the oldest one is a week old
        this.sql.exec("UPDATE subs SET news_next = ? WHERE id = ?", (told.length >= NEWS_WEEK ? told : week)[0][0] + 7 * DAY, s.id); continue; }
      const list = this.all("SELECT player, info FROM held WHERE sub = ? ORDER BY added DESC", s.id).map(h => ({ id: h.player, ...JSON.parse(h.info) })).sort((a, b) => a.level - b.level), key = `news:${now}`;
      this.sql.exec("DELETE FROM held WHERE sub = ?", s.id);
      log.push([now, key]); this.sql.exec("UPDATE subs SET log = ?, news_next = ? WHERE id = ?", JSON.stringify(log), now + NEWS_GAP, s.id);
      go.push({ sub: s.id, key, body: JSON.stringify({ list }), until: now + 12 * HOUR, tries: 0, endpoint: s.endpoint, p256dh: s.p256dh, auth: s.auth });
    }
    let sent = 0;
    await Promise.all(go.map(async q => {
      const kind = q.key.split(":")[0], b = JSON.parse(q.body), site = this.site();
      const m = kind === "dl" ? payload(site, kind, deadlineText(b.gw, b.at, now), "?n=1#squad", `dl-${b.gw}`, { gw: b.gw, at: new Date(b.at).toISOString() })
        : kind === "review" ? payload(site, kind, reviewText(b.gw), "?n=1#week", `review-${b.gw}`, { gw: b.gw })
        : payload(site, kind, newsText(b.list), b.list.length === 1 ? `?p=${b.list[0].id}#players` : "?n=1#squad", q.key.replace(":", "-"));
      const ttl = kind === "dl" ? q.until - now : Math.min(q.until - now, untilQuiet(now));
      const r = await this.post(q, m, { ttl: Math.floor(ttl / 1000), topic: kind === "news" ? null : `${kind}-${b.gw}`, urgent: kind === "dl" }, now);
      if (r.ok) { sent++; this.sql.exec("UPDATE subs SET fails = 0 WHERE id = ? AND fails > 0", q.sub); }
      else if (r.dead) this.forget(q.sub);
      else if (r.later != null) { const due = now + Math.max(r.later, 5 * MIN * 3 ** q.tries); if (q.tries < 3 && due < q.until) this.sql.exec("INSERT OR IGNORE INTO queue (sub, key, body, due, until, tries) SELECT id, ?, ?, ?, ?, ? FROM subs WHERE id = ?", q.key, q.body, due, q.until, q.tries + 1, q.sub); }
      else if (r.refused) { this.sql.exec("UPDATE subs SET fails = fails + 1 WHERE id = ?", q.sub); if ((this.all("SELECT fails FROM subs WHERE id = ?", q.sub)[0] || {}).fails >= 5) this.forget(q.sub); }
    }));
    const waiting = this.all("SELECT 1 FROM queue WHERE due <= ? LIMIT 1", now).length + this.all("SELECT 1 FROM held h JOIN subs s ON s.id = h.sub WHERE s.news_next <= ? LIMIT 1", now).length;
    if (waiting) await this.ctx.storage.setAlarm(this.clock() + 1000);          // the rest goes in the next run, a second later
    return { tried: go.length, sent, waiting };
  }

  sweep(now, day) {
    this.set("swept", day);
    for (const s of this.all("SELECT id FROM subs WHERE seen < ?", now - KEEP)) this.forget(s.id);
  }

  // One push request. ok = taken; dead = the device has gone; later = asked to wait (ms); refused = our request was turned
  // down. No answer at all is none of these: it may have arrived, so it isn't tried again.
  async post(sub, text, { ttl, topic, urgent }, now) {
    if (!allowedEndpoint(sub.endpoint)) return { dead: true };
    let r;                                          // (a Topic has to be base64url, and some services may insist on whole groups of four)
    try {
      const body = await encrypt(text, sub.p256dh, sub.auth);
      r = await fetch(sub.endpoint, { method: "POST", body, redirect: "manual", signal: AbortSignal.timeout(10000), headers: {
        Authorization: await this.token(sub.endpoint, now), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", TTL: String(Math.max(0, ttl)), Urgency: urgent ? "high" : "normal", ...(topic ? { Topic: topic.padEnd(Math.ceil(topic.length / 4) * 4, "_") } : {}) } });
    } catch (e) { console.log("push failed:", new URL(sub.endpoint).hostname, e.message); return {}; }
    if (r.body) r.body.cancel().catch(() => {});
    if (r.status >= 200 && r.status < 300) return { ok: true };
    if (r.status === 404 || r.status === 410) return { dead: true };
    console.log("push refused:", new URL(sub.endpoint).hostname, r.status);
    if (r.status === 429 || r.status >= 500) { const s = +(r.headers.get("Retry-After") || 0); return { later: Number.isFinite(s) && s > 0 ? Math.min(s, 21600) * 1000 : 0 }; }
    return { refused: true };
  }
  // the signed header for a push service, kept until half an hour before it runs out
  async token(endpoint, now) {
    this.tokens = this.tokens || {}; const at = new URL(endpoint).origin;
    if (!this.tokens[at] || this.tokens[at].until < now + 30 * MIN) this.tokens[at] = await vapidHeader(this.get("vapid"), endpoint, siteUrl(this.env), now);
    return this.tokens[at].header;
  }
}
