// Live scores (worker/src/live.js) and the relay in front of them, with a pretend FPL, clock, cache and storage: bonus points,
// one read for many visitors, FPL down or wrong, how often to ask, who may ask.
//   node tests/live.test.mjs        (needs Node 22.13 or later for its built-in SQLite; no internet)
import { readFileSync, readdirSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const warn = process.emitWarning; process.emitWarning = (m, ...a) => { if (!/SQLite/.test(String(m))) warn.call(process, m, ...a); };
const { DatabaseSync } = await import("node:sqlite");
const root = join(dirname(fileURLToPath(import.meta.url)), ".."), tmp = mkdtempSync(join(tmpdir(), "live-"));
writeFileSync(join(tmp, "package.json"), '{"type":"module"}');
for (const f of readdirSync(join(root, "worker/src"))) writeFileSync(join(tmp, f), readFileSync(join(root, "worker/src", f)));
const [L, App] = await Promise.all(["live.js", "index.js"].map(f => import(pathToFileURL(join(tmp, f)))));
rmSync(tmp, { recursive: true });

let bad = 0, n = 0; const LOG = console.log;
const ok = (name, pass, extra = "") => { n++; if (!pass) bad++; if (!pass || process.env.LOUD) LOG(`${pass ? "ok  " : "FAIL"} ${name}${pass ? "" : " " + extra}`); };
const same = (name, a, b) => ok(name, JSON.stringify(a) === JSON.stringify(b), `got ${JSON.stringify(a)}, want ${JSON.stringify(b)}`);
const SEC = 1000, MIN = 60 * SEC, HOUR = 60 * MIN, t = s => Date.parse(s + "Z");
const quiet = async f => { console.log = () => {}; try { return await f(); } finally { console.log = LOG; } };

/* ---------- a pretend FPL ---------- */
const KO = t("2026-12-26T15:00");
const el = (id, stats = {}, explain = []) => ({ id, stats: { minutes: 0, total_points: 0, bonus: 0, bps: 0, goals_scored: 0, assists: 0, clean_sheets: 0, saves: 0, yellow_cards: 0, red_cards: 0, defensive_contribution: 0, ...stats }, explain });
const part = (fixture, minutes, bonus) => ({ fixture, stats: [{ identifier: "minutes", points: 2, value: minutes }, ...(bonus ? [{ identifier: "bonus", points: bonus, value: bonus }] : [])] });
const match = (id, h, a, o = {}) => ({ id, event: 17, team_h: h, team_a: a, kickoff_time: "2026-12-26T15:00:00Z", started: false, finished: false, finished_provisional: false, minutes: 0, team_h_score: null, team_a_score: null, stats: [], ...o });
const bps = (h, a = []) => ({ identifier: "bps", h: h.map(([element, value]) => ({ element, value })), a: a.map(([element, value]) => ({ element, value })) });
const on = (minutes, stats, o = {}) => ({ started: true, minutes, team_h_score: 1, team_a_score: 0, stats, ...o });
const TEAMS = [1, 2, 3, 4, 5];
const crowd = (els, count = 600) => ({ elements: [...els, ...Array.from({ length: count - els.length }, (_, i) => el(1000 + i))] });
const make = (els, fx, now = KO + 50 * MIN) => L.build(17, crowd(els), fx, TEAMS, now);

/* ---------- 1. bonus ---------- */
same("3, 2, 1", L.fromBps([[1, 30], [2, 25], [3, 20], [4, 10]]), [[1, 3], [2, 2], [3, 1]]);
same("level at the top", L.fromBps([[1, 30], [2, 30], [3, 20], [4, 10]]), [[1, 3], [2, 3], [3, 1]]);
same("three level at the top", L.fromBps([[1, 30], [2, 30], [3, 30], [4, 10]]), [[1, 3], [2, 3], [3, 3]]);
same("level second", L.fromBps([[1, 30], [2, 20], [3, 20], [4, 10]]), [[1, 3], [2, 2], [3, 2]]);
same("level third", L.fromBps([[1, 30], [2, 25], [3, 20], [4, 20]]), [[1, 3], [2, 2], [3, 1], [4, 1]]);
{
  const els = [el(1, { minutes: 50, total_points: 7, goals_scored: 1, bps: 30 }, [part(1, 50)]), el(2, { minutes: 50, total_points: 2, bps: 12 }, [part(1, 50)]), el(3, { minutes: 50, total_points: 1, bps: 9 }, [part(1, 50)]), el(4, { minutes: 50, total_points: 1, bps: 3 }, [part(1, 50)])];
  const s = [bps([[1, 30], [4, 3]], [[2, 12], [3, 9]])], d = make(els, [match(1, 1, 2, on(50, s)), match(2, 3, 4, { kickoff_time: "2026-12-26T17:30:00Z" })]);
  same("ours are added and counted in his points", d.players[1], { pts: 10, mins: 50, b: 3, g: 1, bps: 30, x: [[1, "m", 50, 2]] });
  ok("nobody who hasn't played is listed", Object.keys(d.players).length === 4); same("top of the match", d.matches[0].bonus, [[1, 3], [2, 2], [3, 1]]); same("and the bonus table", d.matches[0].bps, [[1, 30], [2, 12], [3, 9], [4, 3]]);
  same("the match", { ...d.matches[0], bonus: 0, bps: 0 }, { id: 1, h: 1, a: 2, ko: "2026-12-26T15:00:00Z", state: "live", min: 50, hs: 1, as: 0, final: false, bonus: 0, bps: 0 });
  same("no club is finished, except one without a match", d.tdone, { 1: false, 2: false, 3: false, 4: false, 5: true }); same("contract", [d.v, d.gw, d.poll, d.done, d.final, d.matches[1].state], [2, 17, 30, false, false, "to come"]);
  const early = make(els.map(e => ({ ...e, explain: [part(1, 19)] })), [match(1, 1, 2, on(19, s))]); same("no bonus before 20 minutes", [early.players[1].pts, early.players[1].b, early.matches[0].bonus], [7, undefined, []]);
  same("from 20 minutes", make(els.map(e => ({ ...e, explain: [part(1, 20)] })), [match(1, 1, 2, on(20, s))]).players[1].b, 3);
  // FPL adds its own: in the players' points first, or in the match's list
  const theirs = els.map((e, i) => i < 2 ? el(e.id, { ...e.stats, total_points: e.stats.total_points + 3 - i, bonus: 3 - i }, [part(1, 90, 3 - i)]) : e);
  const f = make(theirs, [match(1, 1, 2, on(90, s, { finished_provisional: true }))]); same("FPL's own bonus isn't added twice", [f.players[1], f.players[3].b, f.matches[0].bonus], [{ pts: 10, mins: 50, b: 3, g: 1, bps: 30, x: [[1, "m", 90, 2, "b", 3, 3]] }, undefined, [[1, 3], [2, 2]]]);
  const list = make(els, [match(1, 1, 2, on(90, [...s, { identifier: "bonus", h: [{ element: 1, value: 3 }], a: [{ element: 2, value: 2 }] }], { finished_provisional: true }))]);
  same("in the match's list but not in his points yet: added", [list.players[1].pts, list.players[1].b, list.players[3].b, list.matches[0].bonus], [10, 3, undefined, [[1, 3], [2, 2]]]);
  const quiet = make(els.map((e, i) => i < 2 ? el(e.id, { ...e.stats, total_points: e.stats.total_points + 3 - i, bonus: 3 - i }, [part(1, 90)]) : e), [match(1, 1, 2, on(90, s, { finished_provisional: true }))]);
  same("in his points and his bonus, but not broken down: not added again", [quiet.players[1].pts, quiet.players[1].b, quiet.players[3].b, quiet.matches[0].bonus], [10, 3, undefined, [[1, 3], [2, 2]]]);
  ok("over but not final", list.done && !list.final && list.poll === 600);
}
{ // FPL's own account of his points, for the breakdown on the live page
  const st = (identifier, value, points) => ({ identifier, value, points });
  same("the breakdown: what earned or cost points, and minutes", L.breakdown([{ fixture: 1, stats: [st("minutes", 90, 2), st("goals_scored", 1, 6), st("goals_conceded", 3, -1), st("saves", 2, 0), st("defensive_contribution", 11, 2), st("something_new", 1, 1)] }]), [[1, "m", 90, 2, "g", 1, 6, "gc", 3, -1, "d", 11, 2, "something_new", 1, 1]]);
  same("a double is two lists, and a match he wasn't in isn't listed", L.breakdown([{ fixture: 1, stats: [st("minutes", 0, 0)] }, { fixture: 2, stats: [st("minutes", 30, 1)] }, { fixture: 3 }]), [[2, "m", 30, 1]]);
}
{ // a double: the first match has FPL's bonus, the second is being played
  const e = el(1, { minutes: 150, total_points: 12, bonus: 3, bps: 70 }, [part(1, 90, 3), part(2, 60)]), o = [el(2, { minutes: 90, total_points: 4, bonus: 2 }, [part(1, 90, 2)]), el(3, { minutes: 60, total_points: 2 }, [part(2, 60)])];
  const fx = [match(1, 1, 2, on(90, [bps([[1, 40]], [[2, 30]])], { finished: true, finished_provisional: true, kickoff_time: "2026-12-26T12:30:00Z" })), match(2, 3, 1, on(60, [bps([[3, 33]], [[1, 30]])]))];
  const d = make([e, ...o], fx); same("a double keeps FPL's 3 and adds our 2", [d.players[1].pts, d.players[1].b], [14, 5]); same("the club isn't done until both are", [d.tdone[1], d.tdone[2]], [false, true]);
  const both = make([el(1, { minutes: 120, total_points: 4 }, [part(1, 90), part(2, 30)])], [match(1, 1, 2, on(90, [bps([[1, 40]])], { finished_provisional: true })), match(2, 3, 1, on(30, [bps([], [[1, 30]])]))]); same("two provisional ones add up", [both.players[1].pts, both.players[1].b], [10, 6]);
  const half = make([el(1, { minutes: 120, total_points: 7, bonus: 3 }, [part(1, 90), part(2, 30)])], [match(1, 1, 2, on(90, [bps([[1, 40]])], { finished_provisional: true })), match(2, 3, 1, on(30, [bps([], [[1, 30]])]))]); same("a double with the first match's bonus in his points but not broken down", [half.players[1].pts, half.players[1].b], [10, 6]);
}

/* ---------- 2. how often to ask ---------- */
{
  const p = (now, ...m) => L.pollFor({ done: m.every(x => x[0] === "done"), final: m.every(x => x[2]), matches: m.map(([state, ko, final]) => ({ state, ko: new Date(ko).toISOString(), final: !!final })) }, now);
  same("two hours before", p(KO - 2 * HOUR, ["to come", KO]), 300); same("11 minutes before", p(KO - 11 * MIN, ["to come", KO]), 300); same("10 minutes before", p(KO - 10 * MIN, ["to come", KO]), 30);
  same("live", p(KO + HOUR, ["live", KO], ["to come", KO + 3 * HOUR]), 30); same("abandoned: four hours on it stops asking twice a minute", [p(KO + 4 * HOUR, ["live", KO]), p(KO + 5 * HOUR, ["live", KO]), p(KO + 48 * HOUR, ["live", KO])], [30, 300, 300]); same("just past kick-off", p(KO + 5 * MIN, ["to come", KO]), 30); same("put off", p(KO + 40 * MIN, ["to come", KO]), 300);
  same("between matches", p(KO + 3 * HOUR, ["done", KO], ["to come", KO + 24 * HOUR]), 300); same("all over", p(KO + 3 * HOUR, ["done", KO]), 600); same("final", p(KO + 9 * HOUR, ["done", KO, true]), 3600);
}

/* ---------- 3. the object ---------- */
const store = () => { const db = new DatabaseSync(":memory:"); return { storage: { sql: { exec: (q, ...a) => { const s = db.prepare(q); const rows = /^\s*SELECT/i.test(q) ? s.all(...a) : (s.run(...a), []); return { toArray: () => rows }; } } } }; };
const events = Array.from({ length: 38 }, (_, i) => ({ id: i + 1, deadline_time: new Date(KO - 90 * MIN + (i - 16) * 7 * 24 * HOUR).toISOString() }));
const world = (o = {}) => { const w = { now: KO + 30 * MIN, asked: [], boot: { events, teams: TEAMS.concat([...Array(15).keys()].map(i => i + 6)).map(id => ({ id })) }, live: crowd(Array.from({ length: 30 }, (_, i) => el(i + 1, { minutes: 30, total_points: 1 }, [part(1, 30)]))), fx: [match(1, 1, 2, on(30, []))], fail: null, ...o };
  globalThis.fetch = async url => { const p = String(url).split("/api/")[1]; w.asked.push(p); await 0; if (w.fail) { const r = w.fail(p); if (r) return r; } return Response.json(p.startsWith("boot") ? w.boot : p.startsWith("fixtures") ? w.fx : w.live); };
  w.ctx = store(); w.wake = () => { w.g = new L.LiveGame(w.ctx, {}); w.g.clock = () => w.now; return w; };
  w.ask = async () => { const r = await w.g.fetch(new Request("https://live/")); return { status: r.status, ...await r.json() }; };
  return w.wake(); };
const text = (s, status = 200) => () => new Response(s, { status });
await quiet(async () => {
  let w = world(), all = await Promise.all(Array.from({ length: 50 }, () => w.ask()));
  same("50 people at once: one read of each page", w.asked, ["bootstrap-static/", "event/17/live/", "fixtures/?event=17"]); ok("and all get it", all.every(d => d.gw === 17 && d.players[1].pts === 1 && d.updated === new Date(w.now).toISOString()));
  w.now += 29 * SEC; await w.ask(); same("not again within 30 seconds", w.asked.length, 3); w.now += SEC; await w.ask(); same("then the two live pages only", w.asked.slice(3), ["event/17/live/", "fixtures/?event=17"]);
  w.wake(); w.now += 10 * SEC; const d = await w.ask(); ok("a restart remembers the copy", d.gw === 17 && w.asked.length === 5);

  // FPL down: the last good copy with its true time, and 30 s, 1, 2, 5, 5 minutes apart
  const good = d.updated; w.fail = text("Bad gateway", 502); w.asked = []; const at = [], t0 = w.now;
  for (let s = 0; s < 1200; s += 5) { w.now = t0 + s * SEC; if (s === 300) w.wake(); const k = w.asked.length, x = await w.ask(); if (w.asked.length > k) at.push(s); if (x.status !== 200 || x.updated !== good) ok("FPL down: the last good copy stays", false, JSON.stringify([s, x.status, x.updated])); }
  same("FPL down: it waits longer each time, even across a restart", at.map((s, i) => i ? s - at[i - 1] : s), [20, 30, 60, 120, 300, 300, 300]);
  w.fail = null; w.now += 5 * MIN; ok("and picks up again", (await w.ask()).updated === new Date(w.now).toISOString());
  for (const [name, change] of [["“The game is being updated.”", w => { w.fail = text('"The game is being updated."'); }], ["another gameweek's matches", w => { w.fx = [match(1, 1, 2, { event: 18 })]; }], ["another gameweek's players", w => { w.live = crowd(Array.from({ length: 30 }, (_, i) => el(i + 1, { minutes: 90 }, [part(99, 90)]))); }],
    ["far fewer players", w => { w.live = { elements: w.live.elements.slice(0, 400) }; }], ["everyone back to nothing", w => { w.live = crowd([]); }], ["no matches", w => { w.fx = []; }], ["odd reply", w => { w.live = {}; }]]) {
    const w = world(), a = await w.ask(); change(w); w.now += 31 * SEC; const b = await w.ask(); ok(`refused: ${name}`, w.asked.length === 5 && b.status === 200 && b.updated === a.updated && b.players[1].pts === 1, JSON.stringify([w.asked.length, b.updated]));
  }
  w = world({ fail: text("", 503) }); same("never had a copy: 503", [(await w.ask()).status, w.asked.length], [503, 1]);
  // the next gameweek: the old copy stays until FPL opens the new one
  w = world({ fx: [match(1, 1, 2, on(90, [], { finished: true, finished_provisional: true }))] }); let e = await w.ask(); ok("final", e.final && e.poll === 3600);
  w.now = KO + 7 * 24 * HOUR - 80 * MIN; w.fail = p => p.startsWith("boot") ? null : new Response("", { status: 503 }); e = await w.ask(); same("deadline passed, FPL closed: last week's, ask again in 5 minutes", [e.gw, e.poll], [17, 300]);
  w.fail = null; w.live = crowd([]); w.fx = [match(9, 1, 2, { event: 18, kickoff_time: new Date(KO + 7 * 24 * HOUR).toISOString() })]; w.now += MIN; e = await w.ask(); same("then the new one", [e.gw, e.poll, e.players, e.matches[0].state], [18, 300, {}, "to come"]);
  // FPL hangs: with a good copy nobody waits for it
  w = world(); await w.ask(); const usual = globalThis.fetch; let let_go; const held = new Promise(ok => { let_go = ok; }); globalThis.fetch = async u => { await held; return usual(u); }; w.now += 31 * SEC;
  let t1 = Date.now(), slow = await Promise.all([w.ask(), w.ask()]); ok("FPL hangs: the saved copy after a moment", Date.now() - t1 < 3500 && slow.every(d => d.status === 200 && d.players[1].pts === 1), Date.now() - t1); let_go(); await w.g.reading; ok("and the new scores once they're in", (await w.ask()).updated === new Date(w.now).toISOString());
  // the brake: busy days ask for less, and the next day starts again
  w = world(); const poll = async n => (await (await w.g.fetch(new Request("https://live/?n=" + n))).json()).poll; same("a busy day slows the phones down", [await poll(29000), await poll(1000), await poll(20000), await poll(20000)], [30, 60, 120, 300]); w.wake(); same("even across a restart", await poll(0), 300);
  w.now += 24 * HOUR; w.fx = [match(1, 1, 2, on(30, [], { kickoff_time: new Date(w.now - 30 * MIN).toISOString() }))]; same("and starts again at midnight UTC", await poll(1), 30);
  w = world(); w.now = t("2026-07-20T12:00"); e = await w.ask(); same("before the season", e, { status: 200, v: 2, gw: null, poll: 300 }); same("with no live reads", w.asked, ["bootstrap-static/"]);
});

/* ---------- 4. the relay ---------- */
await quiet(async () => {
  const w = world(), saved = new Map(), waits = [], ctx = { waitUntil: p => waits.push(p) }; let objects = 0, limited = 0, told = 0;
  globalThis.caches = { default: { match: async r => { const x = saved.get(r.url); return x && x.until > w.now ? new Response(x.body) : undefined; }, put: async (r, res) => { saved.set(r.url, { body: await res.text(), until: w.now + 1000 * +res.headers.get("Cache-Control").match(/max-age=(\d+)/)[1] }); } } };
  const env = { ALLOWED_ORIGINS: "https://fpllab.co.uk", LIMITER: { limit: async () => { limited++; return { success: false }; } }, LIVE: { idFromName: x => x, get: () => ({ fetch: u => { objects++; told += +new URL(u).searchParams.get("n"); return w.g.fetch(new Request(u)); } }) } };
  const get = async (path, e = env, origin = "https://fpllab.co.uk", method = "GET") => { const r = await App.default.fetch(new Request("https://api.fpllab.co.uk" + path, { method, headers: origin ? { Origin: origin } : {} }), e, ctx); await Promise.all(waits); return r; };
  let r = await get("/live.json"), d = await r.json();
  same("the site may read it", [r.status, d.gw, r.headers.get("Access-Control-Allow-Origin"), r.headers.get("Content-Type"), r.headers.get("Cache-Control")], [200, 17, "https://fpllab.co.uk", "application/json; charset=utf-8", "no-store"]);
  for (let i = 0; i < 80; i++) r = await get("/live.json?x=" + i, env, i % 2 ? "https://fpllab.co.uk" : "http://localhost:8000");
  ok("80 more in the same 15 seconds: only three short reports to the object, no limit", objects === 4 && told >= 75 && limited === 0 && r.status === 200, JSON.stringify([objects, told])); same("each site gets its own header", (await get("/live.json", env, "http://localhost:8000")).headers.get("Access-Control-Allow-Origin"), "http://localhost:8000");
  w.now += 16 * SEC; await get("/live.json"); same("after 15 seconds it asks the object, and every request has been counted", [objects, told], [5, 83]);
  same("another site may not", (await get("/live.json", env, "https://example.com")).status, 403); same("the browser's check first", (await get("/live.json", env, "https://fpllab.co.uk", "OPTIONS")).status, 204); same("only GET", (await get("/live.json", env, "https://fpllab.co.uk", "POST")).status, 405);
  saved.clear(); const without = { ALLOWED_ORIGINS: "https://fpllab.co.uk" };
  r = await get("/live.json", without); same("no binding: 503 in JSON, readable by the app", [r.status, typeof (await r.json()).error, r.headers.get("Access-Control-Allow-Origin")], [503, "string", "https://fpllab.co.uk"]);
  same("the object throws: 503", (await get("/live.json", { ...env, LIVE: { idFromName: () => { throw new Error("x"); } } })).status, 503); same("the rest of the relay is still limited", (await get("/api/entry/1/", env)).status, 429);
  // the relay itself, as before
  let reply = () => Response.json({ ok: 1 }); globalThis.fetch = async url => { w.asked.push(String(url).split("/api/")[1]); return reply(); }; const seen = async path => { w.asked = []; const r = await get(path, without); return [r.status, w.asked.length]; };
  same("relay works", await seen("/api/entry/1/event/17/picks/"), [200, 1]); w.now += 29 * MIN; same("picks are kept half an hour", await seen("/api/entry/1/event/17/picks/"), [200, 0]); w.now += 2 * MIN; same("and no longer", await seen("/api/entry/1/event/17/picks/"), [200, 1]);
  await seen("/api/entry/1/"); w.now += 6 * MIN; same("the rest five minutes", await seen("/api/entry/1/"), [200, 1]);
  reply = () => new Response("{}", { status: 404 }); same("errors aren't kept", [await seen("/api/entry/2/event/17/picks/"), await seen("/api/entry/2/event/17/picks/")], [[404, 1], [404, 1]]); reply = () => new Response('"The game is being updated."'); await seen("/api/entry/3/event/17/picks/"); same("nor “being updated”", (await seen("/api/entry/3/event/17/picks/"))[1], 1);
  reply = () => Response.json({ ok: 1 }); await seen("/api/leagues-classic/314/standings/?page_standings=227824"); same("six-figure pages", w.asked, ["leagues-classic/314/standings/?page_standings=227824"]); same("nothing else is let through", (await seen("/api/event/17/live/"))[0], 404);
  r = await get("/batch?p=entry/8/&p=entry/8/history/", without); same("batch", Object.keys(await r.json()), ["entry/8/", "entry/8/history/"]);
});
console.log(`${n - bad} of ${n} live score checks passed`); process.exit(bad ? 1 : 0);
