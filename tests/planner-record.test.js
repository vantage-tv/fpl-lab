// Checks for the planner record (research/planner/live): when it runs, FPL's scoring, carrying each team forward, the report,
// and one short run through the real page.
//   NODE_PATH=$(npm root -g) node tests/planner-record.test.js        about 90 seconds; needs Playwright with Chromium
//   node tests/planner-record.test.js rules                           only the parts that need nothing installed (a second)
"use strict";
const fs = require("fs"), os = require("os"), path = require("path"), zlib = require("zlib"), {spawnSync} = require("child_process");
const DIR = path.join(__dirname, "..", "research", "planner", "live"), L = require(path.join(DIR, "lib.js"));
let pass = 0, fail = 0; const check = (name, ok, more = "") => { if (ok) pass++; else { fail++; console.log(`  FAIL ${name}${more !== "" ? ": " + JSON.stringify(more) : ""}`); } }, same = (name, a, b) => check(name, JSON.stringify(a) === JSON.stringify(b), {got: a, want: b});

/* ---------- when to run ---------- */
{ const st = {generated: "2026-12-26T09:33:00Z", last_gw: 16, next_gw: 17, deadlines: [{gw: 17, at: "2026-12-26T11:00:00Z"}, {gw: 18, at: "2026-12-29T18:00:00Z"}]}, at = s => Date.parse(`2026-12-${s}:00Z`), go = (have, t, more = {}) => L.whatToDo({...st, ...more}, have, [], at(t));
  const old = (data, done = 72) => ({17: {data, done, want: 72}});
  check("a day before: nothing yet", !go({}, "25T10:00").record); check("twelve hours before: the first record", go({}, "25T23:05").record && go({}, "25T23:05").gw === 17);
  check("five hours before: once is enough", !go(old("2026-12-25T23:00Z"), "26T06:10").record); check("five hours before, but the first ran short: again", go(old("2026-12-25T23:00Z", 40), "26T06:10").record);
  check("made by hand two days early: the thirteen-hour run replaces it", go(old("2026-12-24T18:03+00:00"), "26T06:10").record && !go(old("2026-12-24T18:03+00:00"), "25T10:00").record);
  check("the last 105 minutes: again with newer numbers", go(old("2026-12-26T08:00Z"), "26T09:40").record); check("the same numbers: no", !go(old("2026-12-26T09:33+00:00"), "26T09:40").record);
  check("ten minutes before: too late", !go({}, "26T10:50").record); check("after the deadline it looks to the next one", go({}, "26T11:05").gw === 18 && !go({}, "26T11:05").record);
  check("numbers for the wrong gameweek: no", !go({}, "29T10:00").record); check("the right ones: yes", go({}, "29T10:00", {next_gw: 18, last_gw: 17}).record);
  same("scores a finished week once", [go(old("x"), "29T10:00", {last_gw: 17}).score, L.whatToDo({...st, last_gw: 17}, old("x"), [17], at("29T10:00")).score, go(old("x"), "26T09:40").score], [[17], [], []]);
  check("a shorter run never replaces a fuller one", !L.replaces({done: 40}, {done: 72}) && L.replaces({done: 72}, {done: 72}) && L.replaces({done: 1}, undefined));
  check("newer numbers aren’t lost over a missing Safe plan, but are over a missing Balanced one", L.replaces({done: 70, balanced: true}, {done: 72}) && !L.replaces({done: 70, balanced: false}, {done: 72}) && !L.replaces({done: 50, balanced: true}, {done: 72})); }

/* ---------- scoring ---------- */
// ids: 1-2 keepers, 11-15 defenders, 21-25 midfielders, 31-33 forwards
const pos = id => id < 10 ? 1 : id < 20 ? 2 : id < 30 ? 3 : 4, ALL = [1, 2, 11, 12, 13, 14, 15, 21, 22, 23, 24, 25, 31, 32, 33];
const T = {xi: [1, 11, 12, 13, 21, 22, 23, 24, 31, 32, 33], bench: [2, 14, 25, 15], cap: 31, vice: 21, hits: 0};
const A = (o = {}) => { const a = {}; ALL.forEach(id => a[id] = [2, 90]); return Object.assign(a, o); }, s = (o, t = {}) => L.score({...T, ...t}, A(o), pos);
same("everyone plays: eleven twos and the captain again", s({}).pts, 24);
same("hits come off", s({}, {hits: 2}).pts, 16);
same("captain didn’t play: the vice doubles and a sub comes on", [s({31: [0, 0], 21: [9, 90], 14: [5, 90]}).pts, s({31: [0, 0], 21: [9, 90], 14: [5, 90]}).subs], [9 * 2 + 9 * 2 + 5, [[31, 14]]]);
same("neither did: nobody is doubled", s({31: [0, 0], 21: [0, 0]}).pts, 22);
same("a captain sent off early still counts double", s({31: [-2, 12]}).pts, 20 - 4);
same("minutes, not points, decide a sub: a starter on 0 points stays", s({22: [0, 60], 14: [8, 90]}).pts, 22);
same("the third defender can only be replaced by a defender", s({11: [0, 0], 14: [0, 0], 25: [9, 90], 15: [6, 90]}).subs, [[11, 15]]);
same("a forward can make way for a midfielder", s({32: [0, 0], 14: [0, 0], 25: [9, 90]}).subs, [[32, 25]]);
same("one sub isn’t used twice", s({22: [0, 0], 23: [0, 0], 14: [3, 90], 25: [4, 90]}).subs, [[22, 14], [23, 25]]);
same("keepers only swap with keepers", [s({1: [0, 0], 2: [7, 90]}).subs, s({1: [0, 0], 2: [0, 0]}).subs], [[[1, 2]], []]);
same("a player with no line at all didn’t play", L.score(T, (() => { const a = A(); delete a[22]; return a; })(), pos).subs, [[22, 14]]);
{ // the same answers as auto_subs in engine/live.py, on made-up weeks
  const rnd = L.rng(5), cases = Array.from({length: 300}, () => { const xi = [1], d = 3 + Math.floor(rnd() * 3), f = 1 + Math.floor(rnd() * 3), m = 10 - d - f; if (m < 2 || m > 5) return null; xi.push(...[11, 12, 13, 14, 15].slice(0, d), ...[21, 22, 23, 24, 25].slice(0, m), ...[31, 32, 33].slice(0, f));
    return {xi, bench: ALL.filter(i => !xi.includes(i)).map(i => [i === 2 ? -1 : rnd(), i]).sort((a, b) => a[0] - b[0]).map(x => x[1]), on: ALL.filter(() => rnd() > 0.25)}; }).filter(Boolean);
  const py = `import sys, json, ast
src = open(sys.argv[1]).read(); tree = ast.parse(src); keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in ("valid_xi", "auto_subs")) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "POS_LIMITS")]
exec(compile(ast.Module(keep, []), "live", "exec")); pos = lambda i: 1 if i < 10 else 2 if i < 20 else 3 if i < 30 else 4
ids = [1, 2, 11, 12, 13, 14, 15, 21, 22, 23, 24, 25, 31, 32, 33]; out = []
for c in json.load(sys.stdin):
    picks = [dict(element=e, position=k + 1) for k, e in enumerate(c["xi"] + c["bench"])]
    xi, subs = auto_subs(picks, {i: i in c["on"] for i in ids}, {1: True}, {i: pos(i) for i in ids}, {i: 1 for i in ids}); out.append([[x["out"], x["in"]] for x in subs])
print(json.dumps(out))`;
  const r = spawnSync("python3", ["-c", py, path.join(__dirname, "..", "engine", "live.py")], {input: JSON.stringify(cases), encoding: "utf8"}), theirs = r.status === 0 ? JSON.parse(r.stdout) : null;
  if (!theirs) check("live.py’s auto-subs could be read", false, r.stderr.slice(-300)); else { const bad = cases.filter((c, k) => JSON.stringify(L.score({xi: c.xi, bench: c.bench, cap: c.xi[5], vice: c.xi[6]}, Object.fromEntries(c.on.map(i => [i, [2, 90]])), pos).subs) !== JSON.stringify(theirs[k])); check(`same subs as live.py in ${cases.length} made-up weeks`, !bad.length, bad[0] || ""); } }

/* ---------- money, moves and the next week ---------- */
same("half the rise, rounded down; all of a fall", [L.sellAt(7.3, 7.0), L.sellAt(7.2, 7.1), L.sellAt(6.8, 7.0), L.sellAt(5, null)], [7.1, 7.1, 6.8, 5]);
{ const pl = Object.fromEntries(ALL.concat([26, 34]).map(id => [id, {id, pos: pos(id), t: id, price: 5, st: "a", ep: [2, 2]}])), look = id => pl[id]; pl[25].price = 6.4; pl[26].price = 6.5; pl[34].price = 9;
  const s0 = {ids: ALL, bank: 0.3, ft: 2, paid: Object.fromEntries(ALL.map(i => [i, i === 25 ? 6.0 : 5]))}, one = L.applyMoves(s0, [[25, 26]], look);
  same("bank uses the selling price", [one.after.bank, one.after.ft, one.hits, one.after.paid[26], one.after.paid[25]], [0, 2, 0, 6.5, undefined]); check("the first squad isn’t touched", s0.ids.includes(25) && s0.bank === 0.3);
  check("a legal squad has no faults, an overspent one does", !L.squadFaults(one.after, look).length && L.squadFaults(L.applyMoves(s0, [[33, 34]], look).after, look).join().includes("over budget"));
  same("saving a transfer, capped at five", [L.applyMoves(s0, [], look).after.ft, L.applyMoves({...s0, ft: 5}, [], look).after.ft, L.skipWeeks(s0, 2).ft, L.skipWeeks(s0, 9).ft], [3, 5, 4, 5]);
  same("two moves on one free transfer cost a hit and leave one", (() => { const x = L.applyMoves({...s0, ft: 1, bank: 9}, [[25, 26], [33, 34]], look); return [x.hits, x.after.ft]; })(), [1, 1]);
  let threw = 0; try { L.applyMoves(s0, [[26, 25]], look); } catch(e){ threw = 1; } check("selling someone not owned is refused", threw);
  pl[14].t = pl[15].t = pl[13].t = pl[12].t = 99; check("four from a club is a fault, unless they were already there", L.squadFaults(s0, look).length === 1 && !L.squadFaults(s0, look, s0).length);
  // the simple twin: the affordable swap that adds most, or nothing
  const q = Object.values(pl); q.forEach(p => p.t = p.id); pl[26].ep = [4, 4]; pl[34].ep = [9, 9]; same("best single move: affordable only", L.simpleMove(s0, look, q, 2), [[25, 26]]);
  same("nothing better: no move; no free transfer: no move", [L.simpleMove({...s0, bank: 0}, look, q, 2), L.simpleMove({...s0, ft: 0}, look, q, 2)], [[], []]); }

/* ---------- points files ---------- */
{ const live = {elements: Array.from({length: 200}, (_, i) => ({id: i + 1, stats: {minutes: i % 2 ? 90 : 0, total_points: i % 2 ? 3 : 0}})).concat({id: 900, stats: {minutes: 90, total_points: 0}}, ...Array.from({length: 120}, (_, i) => ({id: 300 + i, stats: {minutes: 5, total_points: 1}})))}, ev = o => [{id: 17, finished: true, data_checked: true, ...o}];
  const a = L.actualFromFpl(ev(), live, 17); check("FPL’s points: players who did nothing are left out", a && !a.pts[1] && a.pts[2][0] === 3 && a.pts[900][1] === 90 && a.pts[900][0] === 0);
  check("not until FPL has checked them", !L.actualFromFpl(ev({data_checked: false}), live, 17) && !L.actualFromFpl(ev(), live, 18) && !L.actualFromFpl(ev(), {elements: []}, 17));
  check("a week with only four matches still counts", L.actualFromFpl(ev(), {elements: Array.from({length: 118}, (_, i) => ({id: i + 1, stats: {minutes: 70, total_points: 2}}))}, 17)); }

/* ---------- the report ---------- */
// made-up season: the planner's teams have a better captain, so they should win by exactly that
function season(weeks, gain, noise = 0){
  const recs = {}, acts = {}, rnd = L.rng(3), players = Object.fromEntries(ALL.map(i => [i, ["P" + i, pos(i), i, 5]]));
  for (let w = 0; w < weeks; w++){ const g = 17 + w, up = gain + noise * (rnd() - 0.5);
    recs[g] = {gw: g, site: {app: "1", model: w > 3 ? "b" : "a", solver: "x"}, players, ep: Object.fromEntries(ALL.map(i => [i, 2])), squads: ["s1", "s2", "s3"].map(id => ({id, tracks: Object.fromEntries(L.TRACKS.map(t => [t, {...T, cap: t === "plan" ? 32 : 31, moves: [], ids: ALL, pts: 24, next: {}, ...(t === "safe" && w === 1 ? {missed: true} : {})}]))}))};
    acts[g] = {pts: A({32: [2 + up, 90]})}; }
  return [recs, acts];
}
{ const [r, a] = season(2, 5); r[18].squads[0].tracks.plan.out = true; same("a plan the clock cut short is counted as a gap", L.results(r, a).miss, {plan: 1, safe: 3}); }
{ const [r, a] = season(8, 5), R = L.results(r, a), p = R.pairs[0];
  check("eight weeks, five points each", Math.abs(p.tot - 40) < 1e-9 && p.ahead === 8 && p.se < 1e-6, p); same("missed plans are counted", R.miss, {safe: 3});
  const text = L.report(r, a); check("the report says when the model changed", text.includes("From GW17: app 1, model a") && text.includes("From GW21: app 1, model b"));
  check("and that eight weeks can still be luck", text.includes("8 gameweeks are in. A difference smaller than") && text.includes("| Planner, Balanced against best single move | +40.0 | ± 0.0 | 8 of 8 |"), text.slice(0, 900));
  const n = L.results(...season(12, 0, 20)).pairs[0]; check("the ± follows the gameweeks, not the squads that share them", n.se > 8 && n.se < 40, n.se);
  const [r1, a1] = season(3, 5), few = L.report(r1, a1); check("three weeks: too early, and no ±", few.includes("Too early to say anything.** Only 3 gameweeks are in") && few.includes("too few weeks"));
  check("seven weeks: still early", L.report(...season(7, 5)).includes("Still early.")); delete a1[19]; check("a week without points waits", L.report(r1, a1).includes("waiting for points: GW19"));
  check("nothing in yet", L.report({17: r1[17]}, {}).includes("No gameweek is in yet")); }

/* ---------- one run through the real page, two gameweeks long ---------- */
if (process.argv[2] !== "rules"){
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "planner-record-")), D = JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(__dirname, "fixtures", "data-gw17.json.gz")))), f = n => path.join(out, n), read = n => JSON.parse(fs.readFileSync(f(n)));
  let said = ""; const rec = (cmd, data, at, ...more) => { fs.writeFileSync(f("d.json"), JSON.stringify(data)); const r = spawnSync(process.execPath, [path.join(DIR, "record.js"), cmd, "--data", f("d.json"), "--out", out, "--now", at, "--squads", "2", "--workers", "2", ...more], {encoding: "utf8", timeout: 400000}); said += r.stdout + r.stderr; if (r.status) console.log(r.stdout + r.stderr); return r; };
  // the saved file is older than meta.deadlines
  D.meta.deadlines = D.meta.deadlines || [{gw: 17, at: "2026-12-26T11:00:00Z"}, {gw: 18, at: "2026-12-29T18:00:00Z"}];
  const dl = D.meta.deadlines.map(d => Date.parse(d.at)), at = (i, h) => new Date(dl[i] - h * 3600000).toISOString();
  check("too late: nothing is saved", rec("record", D, at(0, -1)).status === 0 && !fs.existsSync(f("gw17.json")));
  check("GW17 is recorded", rec("record", D, at(0, 1), "--minutes", "6").status === 0); const a = read("gw17.json"), P = Object.fromEntries(D.players.map(p => [p.id, p])), look = i => P[i];
  check("all six plans were found", a.done === 6 && a.want === 6, a.done); const panel = read("panel.json");
  for (const q of a.squads) for (const t of L.TRACKS){ const x = q.tracks[t], s0 = panel.squads.find(z => z.id === q.id), again = L.applyMoves(s0, x.moves, look);
    check(`${q.id} ${t}: legal, and what’s carried forward follows from its moves`, !L.squadFaults(x.next, look, s0).length && JSON.stringify(again.after) === JSON.stringify(x.next) && again.hits === x.hits);
    check(`${q.id} ${t}: eleven, a bench, a captain and a vice`, x.xi.length === 11 && x.bench.length === 4 && new Set([...x.xi, ...x.bench]).size === 15 && P[x.bench[0]].pos === 1 && x.xi.includes(x.cap) && x.xi.includes(x.vice) && x.cap !== x.vice && [...x.xi, ...x.bench].every(i => x.next.ids.includes(i)));
    if (t === "plan"){ const own = L.lineup(x.next.ids, look, i => P[i].ep[0], i => P[i].cap != null ? P[i].cap : P[i].ep[0]); check(`${q.id}: our line-up rule agrees with the app’s`, Math.abs(own.pts - x.pts) < 0.02 && own.cap === x.cap && own.vice === x.vice, [own.pts, x.pts]); }
    if (x.moves.length && L.SOLVED.includes(t)) check(`${q.id} ${t}: the plan that waits is saved too`, x.other && !x.other.moves.length && x.other.xi.length === 11 && x.add.length === 6); }
  check("the hold twin did nothing", a.squads.every(q => !q.tracks.hold.moves.length));
  // GW18: the same file moved on a week, every price up £0.2m, and one owned player gone from FPL's list
  const N = JSON.parse(JSON.stringify(D)); N.meta.gws = N.meta.gws.slice(1); N.meta.long_gws = N.meta.long_gws.slice(1); N.meta.last_gw = 17; N.meta.generated = "2026-12-29T16:30+00:00"; const lost = a.squads[0].tracks.hold.next.ids.find(i => P[i].pos === 3);
  N.players = N.players.filter(p => p.id !== lost); N.players.forEach(p => { p.ep = p.ep.slice(1); if (p.ep_long) p.ep_long = p.ep_long.slice(1); if (p.cap != null) p.cap = p.ep[0]; p.price = L.r1(p.price + 0.2); (p.form = p.form || []).push([17, "X", 1, p.ep[0] > 2 ? 90 : 0, 0, 0, 2]); });
  N.players.forEach(p => { const l = N.season_hist.pts[p.id] = (N.season_hist.pts[p.id] || Array(16).fill(0)).slice(0, 16); l.push(p.ep[0] > 2 ? p.id % 7 : 0); });
  check("GW17 is scored from the site’s file", rec("score", N, at(1, 20)).status === 0 && fs.existsSync(f("actual_gw17.json"))); const act = read("actual_gw17.json").pts;
  const h = a.squads[0].tracks.hold, byHand = L.score(h, act, i => P[i].pos).pts; check("the report has the week", fs.readFileSync(f("report.md"), "utf8").includes("## So far: 1 gameweek, 2 squads") && Number.isFinite(byHand));
  check("GW18 carries on", rec("record", N, at(1, 1), "--minutes", "6").status === 0); const b = read("gw18.json"), NP = Object.fromEntries(N.players.map(p => [p.id, p])), look2 = i => NP[i] || {...P[i], price: P[i].price, st: "u", ep: []};
  for (const q of b.squads) for (const t of L.TRACKS){ const x = q.tracks[t], was = a.squads.find(z => z.id === q.id).tracks[t].next, again = L.applyMoves(was, x.moves, look2); check(`${q.id} ${t}: GW18 starts from where GW17 left it`, JSON.stringify(again.after) === JSON.stringify(x.next) && x.ft === was.ft, [again.after, x.next]); }
  check("a player who left FPL is still held by the twin that never transfers", b.squads[0].tracks.hold.next.ids.includes(lost) && b.players[lost][3] === P[lost].price);
  check("the page raised no errors", !/Page error/.test(said)); fs.rmSync(out, {recursive: true});
}
console.log(`${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0);
