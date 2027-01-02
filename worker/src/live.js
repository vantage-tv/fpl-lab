// Live scores for everybody: GET /live.json on the relay (worker/src/index.js).
//
// One Durable Object, LiveGame, reads FPL's two live pages (event/{gw}/live/ and fixtures/?event={gw}) and keeps the last
// good copy in memory and in its storage. It reads only when somebody asks and the copy is older than `poll` says (30
// seconds while matches are on), and everyone who asks meanwhile shares that one read. When FPL fails, the last good copy
// goes out with its own `updated` time, and FPL is left alone for 30 seconds, then 1, 2 and 5 minutes.
// Nothing about visitors is kept here: only players' points and match scores.

const FPL = "https://fantasy.premierleague.com/api/";
const SEC = 1000, MIN = 60 * SEC, HOUR = 60 * MIN;
const BACKOFF = [30 * SEC, MIN, 2 * MIN, 5 * MIN];
const BOOT_FOR = 6 * HOUR;          // bootstrap-static is big and only gives the deadlines and the clubs here
const BONUS_FROM = 20;              // minutes: FPL shows provisional bonus from here
const DOUBT_FOR = 3 * HOUR;         // how long a reply that lost most of its players is refused
const PLAY_FOR = 4 * HOUR;          // a match still “on” this long after its kick-off was abandoned: stop asking twice a minute
const WAIT = 2500;                  // ms a visitor waits for FPL when there's a saved copy to give him
// The brake: the free plan's 100,000 requests a day cover every Worker, the site's own included. Once the relay has had this
// many today (UTC), phones are told to ask less often. [requests, seconds]
const BUSY = [[70000, 300], [50000, 120], [30000, 60]];

/* ---------- working things out (no network, no storage) ---------- */

// 3, 2 and 1 for the top three on the bonus points system. Level players get the same and use up the places below them.
export function fromBps(rows) {
  const out = [], left = rows.filter(r => r[1] > 0).sort((a, b) => b[1] - a[1]);
  for (let i = 0; i < left.length && i < 3;) {
    const level = left.filter(r => r[1] === left[i][1]);
    for (const r of level) out.push([r[0], 3 - i]);
    i += level.length;
  }
  return out;
}

const listOf = (f, name) => { const s = (f.stats || []).find(x => x.identifier === name); return s ? [...(s.h || []), ...(s.a || [])].map(x => [x.element, x.value]) : []; };

// One match's bonus: FPL's own once it has given any (in the players' points, or in the match's list), otherwise ours.
export function matchBonus(f, inPoints, min) {
  const theirs = inPoints.length ? inPoints : listOf(f, "bonus").filter(r => r[1] > 0);
  if (theirs.length) return [...theirs].sort((a, b) => b[1] - a[1]);
  return f.started && min >= BONUS_FROM ? fromBps(listOf(f, "bps")) : [];
}

// FPL's own account of a player's points, one list a match: [match, code, value, points, code, value, points, ...]. Only what earned or
// cost points, and minutes. Bonus we've worked out ourselves isn't in it. The same codes as breakdown() in engine/live.py
export const CODES = { minutes: "m", goals_scored: "g", assists: "a", clean_sheets: "c", goals_conceded: "gc", own_goals: "og", penalties_saved: "ps", penalties_missed: "pm", yellow_cards: "y", red_cards: "r", saves: "s", bonus: "b", defensive_contribution: "d" };
export const breakdown = ex => ex.map(x => [x.fixture, ...(x.stats || []).filter(s => s.points || (s.identifier === "minutes" && s.value)).flatMap(s => [CODES[s.identifier] || s.identifier, s.value || 0, s.points || 0])]).filter(r => r.length > 1);

// The reply, from FPL's two pages. teams: every club's id, so a club without a match counts as finished.
export function build(gw, live, fixtures, teams, now) {
  const inPoints = {}, played = {}, had = {};                     // by match: FPL's own bonus, and the longest anyone has played. had: the bonus already in each player's points
  const told = {};
  for (const e of live.elements) {
    const ex = told[e.id] = e.explain || [], own = {}; let sum = 0;
    for (const x of ex) for (const s of x.stats || []) {
      if (s.identifier === "bonus" && s.points > 0) { own[x.fixture] = (own[x.fixture] || 0) + s.points; sum += s.points; }
      if (s.identifier === "minutes") played[x.fixture] = Math.max(played[x.fixture] || 0, s.value || 0);
    }
    had[e.id] = Math.max(sum, e.stats.bonus || 0);
    if (had[e.id] > sum && ex.length === 1) own[ex[0].fixture] = had[e.id];      // in his bonus, but not broken down by match: he has only one
    for (const f in own) (inPoints[f] = inPoints[f] || []).push([e.id, own[f]]);
  }
  const due = {}, tdone = Object.fromEntries(teams.map(t => [t, true])), matches = [];
  for (const f of [...fixtures].sort((a, b) => Date.parse(a.kickoff_time) - Date.parse(b.kickoff_time) || a.id - b.id)) {
    const over = !!(f.finished || f.finished_provisional), min = f.started || over ? Math.max(f.minutes || 0, played[f.id] || 0) : 0;
    const bonus = matchBonus(f, inPoints[f.id] || [], min);
    for (const [id, b] of bonus) due[id] = (due[id] || 0) + b;
    for (const t of [f.team_h, f.team_a]) tdone[t] = (tdone[t] ?? true) && over;
    matches.push({ id: f.id, h: f.team_h, a: f.team_a, ko: f.kickoff_time, state: over ? "done" : f.started ? "live" : "to come", min, hs: f.team_h_score ?? null, as: f.team_a_score ?? null,
      final: !!f.finished, bonus, bps: listOf(f, "bps").sort((a, b) => b[1] - a[1]).slice(0, 6) });
  }
  const players = {};
  for (const { id, stats: s } of live.elements) {
    if (!s.minutes && !s.total_points) continue;
    const extra = Math.max(0, (due[id] || 0) - had[id]);          // only what his points don't have yet, so bonus is never lost or counted twice
    const p = { pts: s.total_points + extra, mins: s.minutes };
    const more = { b: had[id] + extra, g: s.goals_scored, a: s.assists, cs: s.clean_sheets, dc: s.defensive_contribution, y: s.yellow_cards, r: s.red_cards, s: s.saves, bps: s.bps };
    for (const k in more) if (more[k]) p[k] = more[k];
    const x = breakdown(told[id]); if (x.length) p.x = x;
    players[id] = p;
  }
  const out = { v: 2, gw, updated: new Date(now).toISOString(), poll: 0, done: matches.every(m => m.state === "done"), final: matches.every(m => m.final), players, tdone, matches };
  out.poll = pollFor(out, now);
  return out;
}

// Seconds until it's worth asking again.
export function pollFor(d, now) {
  if (d.final) return 3600;
  if (d.done) return 600;
  let wait = 300;
  for (const m of d.matches) {
    const ko = Date.parse(m.ko);
    if (m.state === "live" && !(now - ko > PLAY_FOR)) return 30;
    if (m.state !== "to come" || !(ko > now - 30 * MIN)) continue;     // half an hour late and still not started: put off, look every 5 minutes
    if (ko - now <= 10 * MIN) return 30;
    wait = Math.min(wait, Math.round((ko - 5 * MIN - now) / SEC));
  }
  return wait;
}

// Why FPL's reply can't be used, or null. prev: the last good copy.
export function refuse(gw, live, fixtures, prev, now) {
  if (!live || !Array.isArray(live.elements) || !Array.isArray(fixtures)) return "not the usual reply";
  if (!fixtures.length || fixtures.some(f => f.event !== gw)) return "matches of another gameweek";
  const ids = new Set(fixtures.map(f => f.id)), seen = new Set(live.elements.flatMap(e => (e.explain || []).map(x => x.fixture)));
  if (seen.size && ![...seen].some(x => ids.has(x))) return "players of another gameweek";
  if (live.elements.length < 300 || (prev && live.elements.length < 0.8 * prev.count)) return "too few players";
  if (prev && prev.d.gw === gw && now - prev.at < DOUBT_FOR) {
    const had = Object.keys(prev.d.players).length;
    if (live.elements.filter(e => e.stats.minutes || e.stats.total_points).length < 0.7 * had) return "most players lost their minutes";
  }
  return null;
}

/* ---------- the object ---------- */

const reply = (body, status = 200) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "Content-Type": "application/json; charset=utf-8" } });

export class LiveGame {
  constructor(ctx) {
    this.ctx = ctx; this.sql = ctx.storage.sql; this.clock = () => Date.now(); this.reading = null;
    this.sql.exec("CREATE TABLE IF NOT EXISTS facts (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID");
    this.boot = this.get("boot");       // {at, events: [[gw, deadline]], teams: [id]}
    this.copy = this.get("copy");       // {at, count, d: the reply}
    this.fail = this.get("fail");       // {n, until}; stored too, because the object may be put to sleep between two visitors
    this.asks = this.get("asks");       // {day, n}: requests to the relay today, near enough
    this.kept = this.asks ? this.asks.n : 0;
  }
  get(k) { const r = this.sql.exec("SELECT v FROM facts WHERE k = ?", k).toArray()[0]; return r ? JSON.parse(r.v) : null; }
  set(k, v) {
    this[k] = v;
    try { this.sql.exec("INSERT INTO facts (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", k, JSON.stringify(v)); }
    catch (e) { console.log(`live scores: not saved (${e.message})`); }      // the copy in memory still answers
  }

  async fetch(request) {
    const now = this.clock();
    this.count(now, +(request && new URL(request.url).searchParams.get("n")) || 0);
    if (!this.reading && this.due(now)) {
      this.reading = this.read(now).finally(() => { this.reading = null; });
      if (this.ctx.waitUntil) this.ctx.waitUntil(this.reading);
    }
    // FPL slow: whoever asks gets the saved copy after a moment, and the next one gets the new scores
    if (this.reading) await (this.copy ? Promise.race([this.reading, new Promise(ok => setTimeout(ok, WAIT))]) : this.reading);
    return this.answer(this.clock());
  }

  // Cloudflare starts its own count again at midnight UTC. Saved every 500, to keep the writes down.
  count(now, n) {
    const day = Math.floor(now / (24 * HOUR));
    if (!this.asks || this.asks.day !== day) { this.asks = { day, n: 0 }; this.kept = -500; }
    this.asks.n += n;
    if (this.asks.n - this.kept >= 500) { this.kept = this.asks.n; this.set("asks", this.asks); }
  }
  pace(poll) { const b = BUSY.find(x => this.asks && this.asks.n >= x[0]); return b ? Math.max(poll, b[1]) : poll; }

  // The gameweek being played: the last one whose deadline has passed. null before the season's first.
  gameweek(now) { let gw = null; for (const [g, at] of this.boot ? this.boot.events : []) if (at <= now) gw = g; return gw; }

  due(now) {
    if (this.fail && now < this.fail.until) return false;
    if (!this.boot) return true;
    const gw = this.gameweek(now);
    if (gw == null) return now - this.boot.at >= BOOT_FOR;
    return !this.copy || this.copy.d.gw !== gw || now - this.copy.at >= pollFor(this.copy.d, now) * SEC;
  }

  answer(now) {
    if (this.copy) {
      const waiting = this.gameweek(now) !== this.copy.d.gw;       // the next gameweek has begun, but FPL hasn't opened it yet
      return reply({ ...this.copy.d, poll: this.pace(waiting ? 300 : pollFor(this.copy.d, now)) });
    }
    if (this.boot && this.gameweek(now) == null) return reply({ v: 2, gw: null, poll: 300 });
    return reply({ error: "FPL isn’t answering just now", poll: 60 }, 503);
  }

  async page(path) {
    const r = await fetch(FPL + path, { headers: { "User-Agent": "FPL Lab (fan-made FPL helper)", "Accept": "application/json" }, signal: AbortSignal.timeout(8000) });
    if (!r.ok) throw new Error(`FPL replied ${r.status}`);
    const d = await r.json();
    if (!d || typeof d !== "object") throw new Error("FPL is updating");       // "The game is being updated."
    return d;
  }

  async read(now) {
    try {
      if (!this.boot || now - this.boot.at >= BOOT_FOR) {
        try {
          const b = await this.page("bootstrap-static/"), events = b.events.map(e => [e.id, Date.parse(e.deadline_time)]).filter(e => Number.isFinite(e[1])).sort((x, y) => x[1] - y[1]);
          if (events.length < 30 || b.teams.length < 20) throw new Error("bootstrap-static looks wrong");
          this.set("boot", { at: now, events, teams: b.teams.map(t => t.id) });
        } catch (e) {
          if (!this.boot) throw e;
          this.set("boot", { ...this.boot, at: now - BOOT_FOR + 10 * MIN });   // the saved dates still do: try again in 10 minutes
        }
      }
      const gw = this.gameweek(now);
      if (gw != null) {
        const [live, fixtures] = await Promise.all([this.page(`event/${gw}/live/`), this.page(`fixtures/?event=${gw}`)]), no = refuse(gw, live, fixtures, this.copy, now);
        if (no) throw new Error(no);
        this.set("copy", { at: now, count: live.elements.length, d: build(gw, live, fixtures, this.boot.teams, now) });
      }
      if (this.fail) this.set("fail", null);
    } catch (e) {
      const n = this.fail ? this.fail.n : 0;
      this.set("fail", { n: n + 1, until: now + BACKOFF[Math.min(n, BACKOFF.length - 1)] });
      console.log(`live scores: ${e.message}`);
    }
  }
}

/* ---------- in front of it: one copy per Cloudflare location for 15 seconds, so most visitors never reach the object ---------- */
const EDGE = 15, KEY = "https://api.fpllab.co.uk/live.json", TELL = 25;
let ASKS = 0;                       // requests this copy of the Worker has had and not yet reported to the object
export const counted = () => { ASKS++; };
export async function liveReply(env, ctx) {
  const ask = () => { const n = ASKS; ASKS = 0; return env.LIVE.get(env.LIVE.idFromName("live"), { locationHint: "weur" }).fetch("https://live/?n=" + n); };   // locationHint: near London, whoever happens to ask first
  try {
    const cache = globalThis.caches && caches.default, hit = cache && await cache.match(new Request(KEY)).catch(() => null);
    if (hit) {
      if (ASKS >= TELL && env.LIVE) ctx.waitUntil(ask().catch(() => {}));
      return { status: 200, body: await hit.text() };
    }
    const r = await ask(), body = await r.text();
    if (r.status === 200 && cache) ctx.waitUntil(cache.put(new Request(KEY), new Response(body, { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${EDGE}` } })).catch(() => {}));
    return { status: r.status === 200 ? 200 : 503, body };
  } catch (e) {
    return { status: 503, body: JSON.stringify({ error: "Live scores aren’t available just now", poll: 60 }) };
  }
}
