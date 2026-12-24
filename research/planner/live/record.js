// The planner record: before each deadline, what the site's own planner tells 24 squads to do; afterwards, what it was worth.
//
//   node record.js check                     is there anything to do? (writes “record” and “score” for the workflow)
//   node record.js score                     points for finished gameweeks, then report.md
//   node record.js record [--minutes 8]      open site/index.html in Chromium, solve for every squad, save gwN.json
//   node record.js report                    write report.md again
//
// Options: --data <file or address> (default: the site's data.json), --status <file or address>, --out <folder>, --workers <n>,
// --now <time> (tests only). “record” needs Playwright with Chromium (NODE_PATH=$(npm root -g)); the rest is plain Node 18+.
// Nothing here is published, and nothing in it can change the site.
"use strict";
const fs = require("fs"), path = require("path"), os = require("os"), crypto = require("crypto"), L = require("./lib.js");
const [cmd, ...argv] = process.argv.slice(2), opt = {}; for (let i = 0; i < argv.length; i += 2) opt[argv[i].replace(/^--/, "")] = argv[i + 1];
const SITE = path.join(__dirname, "..", "..", "..", "site"), HOME = (process.env.SITE_URL || "https://fpllab.co.uk/").replace(/\/?$/, "/"), FPL = "https://fantasy.premierleague.com/api/";
const OUT = path.resolve(opt.out || __dirname), off = opt.now ? Date.parse(opt.now) - Date.now() : 0, now = () => Date.now() + off, iso = t => new Date(t).toISOString().slice(0, 19) + "Z";
const file = n => path.join(OUT, n), json = f => JSON.parse(fs.readFileSync(f, "utf8"));
// written to one side first, so a run that's stopped can't leave half a file
const save = (n, text) => { fs.mkdirSync(OUT, {recursive: true}); fs.writeFileSync(file(n + ".tmp"), text); fs.renameSync(file(n + ".tmp"), file(n)); };
async function get(from){
  if (!/^https?:/.test(from)) return json(from);
  for (let i = 0; ; i++) try { const r = await fetch(from, {headers: {"User-Agent": "Mozilla/5.0 (FPL Lab)"}, signal: AbortSignal.timeout(40000)}); if (!r.ok) throw new Error(`${from}: ${r.status}`); return await r.json(); }
    catch(e){ if (i >= 2) throw e; await new Promise(ok => setTimeout(ok, 4000 * (i + 1))); }
}
const numbered = re => { const o = {}; if (fs.existsSync(OUT)) for (const f of fs.readdirSync(OUT)){ const m = re.exec(f); if (m) o[+m[1]] = json(file(f)); } return o; };
const records = () => numbered(/^gw(\d+)\.json$/), actuals = () => numbered(/^actual_gw(\d+)\.json$/);

async function check(){
  const st = await get(opt.status || HOME + "status.json"), todo = L.whatToDo(st, records(), Object.keys(actuals()).map(Number), now());
  console.log(todo.record ? `Recording GW${todo.gw}: ${todo.why}` : `Nothing to record: ${todo.why}`); console.log(todo.score.length ? `To score: GW${todo.score.join(", GW")}` : "Nothing to score");
  if (process.env.GITHUB_OUTPUT) fs.appendFileSync(process.env.GITHUB_OUTPUT, `record=${todo.record}\nscore=${todo.score.length > 0}\n`);
}

async function score(){
  const have = actuals(), rec = records(), late = Object.keys(rec).map(Number).filter(g => !have[g]).sort((a, b) => a - b); let D = null, events = null, fpl = true;
  for (const g of late){
    let a = null;
    if (!opt.data && fpl) try { events = events || (await get(FPL + "bootstrap-static/")).events; const e = events.find(x => x.id === g);
      if (e && e.finished && e.data_checked) a = L.actualFromFpl(events, await get(`${FPL}event/${g}/live/`), g); } catch(e){ fpl = false; console.log(`FPL didn’t answer (${e.message}); the site’s data.json is second choice`); }
    // the site's points may come before FPL has finished checking them, and what's saved is never changed: wait a few days for FPL
    if (!a && !opt.data && !fpl && now() - Date.parse(rec[g].deadline) < 6 * 86400000){ console.log(`GW${g}: waiting for FPL`); continue; }
    if (!a && (opt.data || !fpl)){ D = D || await get(opt.data || HOME + "data.json"); a = L.actualFromSite(D, g); }
    if (!a){ console.log(`GW${g}: not finished and checked yet`); continue; }
    save(`actual_gw${g}.json`, JSON.stringify({gw: g, src: a.src, saved: iso(now()), pts: a.pts})); console.log(`GW${g}: points saved (${a.src})`);
  }
  save("report.md", L.report(records(), actuals()) + "\n"); console.log("report.md written");
}

// the app's own functions, reachable from outside: added to the copy the browser gets, never to the file
const HOOK = `window.__rec = {get D(){ return D; }, get P(){ return P; }, app: APP_VERSION, bestXI, EPW,
  solver: [bestXI, buildLP, branchBound, planSolve, solveData, readPlan, solveExact, moveImpact, profileGain, teamValueAt, fieldEO, riskEp, riskCap, ptsVar, blankPlan].map(String).join("\\n") + JSON.stringify([MIN_EDGE, MIN_MOVE, FUND_OK, MOVE_ROUNDS, GAP_PTS, SWING_W, PTS_VAR, BENCH_GK, BENCH_SLOTS]),
  async solve(s, risk, stop){
    s.ids.forEach(id => { if (!P[id]){ const g = s.gone[id]; P[id] = Object.assign({id, n: g.n, fn: g.n, pos: g.pos, t: g.t, price: g.price, st: "u", own: 0, ep: GWS.map(() => 0), ep_long: LONG.map(() => 0)}, {}); D.players.push(P[id]); } });
    const R = Object.assign(blankPlan("Record"), {risk}), was = D.my;
    D.my = {ids: s.ids, sell: s.sell};   // selling prices are read before solveExact first waits, so squads can be solved side by side
    const pr = solveExact(s.ids.map(id => P[id]), s.bank, s.ft, {rules: R, start: 0, noChips: true, live: () => Date.now() < stop}); D.my = was;
    const plan = r => { const st = r.steps[0], bench = st.bench.slice().sort((a, b) => (b.pos === 1) - (a.pos === 1) || EPW(b, 0) - EPW(a, 0)), vice = st.xi.filter(p => p !== st.cap).sort((a, b) => EPW(b, 0) - EPW(a, 0))[0];
      return {moves: pairsOf(st).map(([o, c]) => [o.id, c.id]), n: st.buys.length, hits: st.hits, xi: st.xi.map(p => p.id), cap: st.cap.id, vice: vice.id, bench: bench.map(p => p.id), pts: +st.pts.toFixed(2), total: +planTotal(r).toFixed(2)}; };
    const r = await pr; return {...plan(r), choice: r.choice || null, edge: r.edge == null ? null : +r.edge.toFixed(2), rough: !!(r.rough || r.limit), out: !!r.outOfTime, skipped: (r.skipped || []).map(x => [x.o.id, x.c.id, +x.gain.toFixed(2)]), other: r.alt ? plan(r.alt) : null};
  }};`;
async function openSite(browser, data){
  const html = fs.readFileSync(path.join(SITE, "index.html"), "utf8"), hooked = html.replace(/\}\)\(\);\s*<\/script>\s*<\/body>/, m => HOOK + m);
  if (hooked === html) throw new Error("the end of site/index.html has changed: HOOK has nowhere to go");
  const type = {html: "text/html; charset=utf-8", js: "text/javascript", json: "application/json", wasm: "application/wasm", css: "text/css", png: "image/png", woff2: "font/woff2"}, body = JSON.stringify(data);
  const ctx = await browser.newContext({serviceWorkers: "block"});   // nothing leaves this machine: every request is answered from site/ or refused
  await ctx.route("**/*", r => { const u = new URL(r.request().url()); if (u.host !== "localhost:8778") return r.abort(); const p = u.pathname === "/" ? "/index.html" : u.pathname, f = path.join(SITE, path.normalize(p));
    if (p === "/index.html") return r.fulfill({body: hooked, contentType: type.html}); if (p === "/data.json") return r.fulfill({body, contentType: type.json});
    if (p === "/live.json" || !fs.existsSync(f)) return r.fulfill({status: 404, body: ""}); return r.fulfill({body: fs.readFileSync(f), contentType: type[f.split(".").pop()] || "application/octet-stream"}); });
  await ctx.addInitScript(() => { localStorage.setItem("fpllab.guide.v1", "1"); });
  if (off) await ctx.addInitScript(o => { const R = Date; window.Date = class extends R { constructor(...a){ if (a.length) super(...a); else super(R.now() + o); } static now(){ return R.now() + o; } }; }, off);
  const pg = await ctx.newPage(); pg.on("pageerror", e => console.log("Page error:", e.message));
  await pg.goto("http://localhost:8778/#about"); await pg.waitForFunction(() => window.__rec && __rec.D && Object.keys(__rec.P).length, null, {timeout: 60000}); return pg;
}

async function record(){
  const began = now(), D = await get(opt.data || HOME + "data.json"), M = D.meta, gw = M.gws[0], dl = Date.parse((M.deadlines.find(d => d.gw === gw) || {}).at), left = (dl - began) / 60000;
  if (!(left > 5)) return console.log(`GW${gw}’s deadline ${left > 0 ? "is minutes away" : "has passed"}: nothing recorded`);
  const all = records(), old = all[gw], live = Object.fromEntries(D.players.map(p => [p.id, p])), before = Math.max(0, ...Object.keys(all).map(Number).filter(g => g < gw)), prev = all[before];
  // the panel is drawn once, from the first gameweek's numbers, and kept
  let start; if (!prev){ if (!fs.existsSync(file("panel.json"))){ const p = L.buildPanel(D.players, +opt.squads || 24, gw), n = Object.fromEntries(p.squads.flatMap(s => s.ids).map(id => [id, live[id].n])); save("panel.json", `{"gw":${gw},"seed":${p.seed},"data":"${M.generated}","squads":[\n${p.squads.map(s => JSON.stringify(s)).join(",\n")}\n],"names":${JSON.stringify(n)}}\n`); } start = json(file("panel.json")).squads; }
  const known = id => { const p = live[id]; if (p) return p; const g = prev && prev.players[id]; return {id, n: g ? g[0] : "?", pos: g ? g[1] : 0, t: g ? g[2] : 0, price: g ? g[3] : 0, st: "u", ep: [], own: 0}; };   // left FPL's list since last week: worth his last price
  const ep = id => (known(id).ep || [])[0] || 0, cap = id => { const p = known(id); return p.cap != null ? p.cap : ep(id); };
  // each team goes on from where its own moves left it
  const from = (id, t) => prev ? L.skipWeeks(prev.squads.find(s => s.id === id).tracks[t].next, gw - before - 1) : (({ids, bank, ft, paid}) => ({ids, bank, ft, paid}))(start.find(s => s.id === id));
  const names = prev ? prev.squads.map(s => s.id) : start.map(s => s.id), squads = names.map(id => ({id, from: Object.fromEntries(L.TRACKS.map(t => [t, from(id, t)])), tracks: {}}));
  const stay = s => ({moves: [], hits: 0, ...L.lineup(s.ids, known, ep, cap)}), settle = (s, x, extra) => { const {after} = L.applyMoves(s, x.moves, known); return {...x, ...extra, ids: after.ids, ft: s.ft, next: after}; };

  const {chromium} = require("playwright"), browser = await chromium.launch({args: ["--no-sandbox"]}); let site, jobs = [], solved = 0;
  try {
    const pg = await openSite(browser, D), v = await pg.evaluate(() => ({app: __rec.app, solver: __rec.solver}));
    site = {app: v.app, model: M.model_version, solver: crypto.createHash("sha1").update(v.solver).digest("hex").slice(0, 8)};
    // Balanced for every squad first, then Safe and Aggressive squad by squad while there's time
    jobs = squads.map(q => [q, "plan"]).concat(squads.flatMap(q => [[q, "safe"], [q, "aggressive"]]));
    const stop = Math.min(began + (+opt.minutes || 8) * 60000, dl - 4 * 60000) - off, todo = [...jobs], mins = () => ((now() - began) / 60000).toFixed(1);
    const one = async () => { for (let j; (j = todo.shift());){ const [q, t] = j, s = q.from[t]; if (Date.now() > stop - 5000) return;
      try {
        const x = await pg.evaluate(([s, k, stop]) => __rec.solve(s, k, stop), [{...s, sell: L.sellPrices(s, known), gone: Object.fromEntries(s.ids.filter(i => !live[i]).map(i => [i, known(i)]))}, t === "plan" ? "balanced" : t, stop + off]);
        const {after, hits} = L.applyMoves(s, x.moves, known), bad = L.squadFaults(after, known, s); if (x.n !== x.moves.length || hits !== x.hits) bad.push("moves and hits don’t add up"); if (bad.length) throw new Error("not a legal plan: " + bad.join(", "));
        q.tracks[t] = settle(s, x); if (!x.out) solved++;   // out: the time ran out, so it’s only the plan that waits
      } catch(e){ console.log(`  ${q.id} ${t}: ${/CANCELLED/.test(e.message) ? "out of time" : e.message.split("\n")[0]}`); } } };
    await Promise.all(Array.from({length: +opt.workers || Math.max(1, Math.min(4, os.cpus().length - 1))}, one)); console.log(`${solved} of ${jobs.length} plans in ${mins()} minutes`);
  } finally { await browser.close(); }

  const H = Math.min(6, M.gws.length), value = (ids, i) => L.lineup(ids, known, id => (known(id).ep || [])[i] || 0).pts;
  for (const q of squads){
    for (const t of L.SOLVED) if (!q.tracks[t]) q.tracks[t] = settle(q.from[t], stay(q.from[t]), {missed: true});
    q.tracks.simple = settle(q.from.simple, (() => { const s = q.from.simple, m = L.simpleMove(s, known, D.players, H), a = L.applyMoves(s, m, known); return {...stay(a.after), moves: m, hits: a.hits}; })());
    q.tracks.hold = settle(q.from.hold, stay(q.from.hold));
    for (const t of L.SOLVED){ const x = q.tracks[t], s = q.from[t]; delete x.n;
      // the plan that waits: the same squad this week without the moves. When the plan itself saved, “other” is the moves it turned down, if any.
      if (x.moves.length){ x.other = {...stay(s), total: x.other ? x.other.total : null}; x.add = Array.from({length: H}, (_, i) => L.r2(value(x.ids, i) - value(s.ids, i))); }
      else if (x.other){ delete x.other.n; if (!x.other.moves.length) x.other = null; }
    }
  }
  // free transfers and selling prices next week come from “next”; players: [name, position, club, price]; ep: this week's projections
  const used = new Set(squads.flatMap(q => L.TRACKS.flatMap(t => [...q.from[t].ids, ...q.tracks[t].ids, ...((q.tracks[t].other || {}).xi || []), ...((q.tracks[t].other || {}).bench || [])])));
  const rec = {gw, saved: iso(now()), deadline: iso(dl), data: M.generated, site, chips: "off", done: solved, want: jobs.length, balanced: squads.every(q => !q.tracks.plan.missed && !q.tracks.plan.out), players: Object.fromEntries([...used].sort((a, b) => a - b).map(i => { const p = known(i); return [i, [p.n, p.pos, p.t, p.price]]; })), ep: Object.fromEntries(D.players.filter(p => p.ep[0] > 0).map(p => [p.id, p.ep[0]]))};
  if (now() > dl) return console.log(`GW${gw}’s deadline passed while solving: nothing saved`);
  if (!solved) throw new Error("no plan was found for any squad: nothing saved");
  if (!L.replaces(rec, old)) return console.log(`Kept the earlier record: it finished ${old.done} plans, this one ${rec.done}`);
  save(`gw${gw}.json`, JSON.stringify(rec).slice(0, -1) + `,"squads":[\n${squads.map(q => JSON.stringify({id: q.id, tracks: q.tracks})).join(",\n")}\n]}\n`);
  save("report.md", L.report(records(), actuals()) + "\n");
  const mv = t => squads.filter(q => q.tracks[t].moves.length).length; console.log(`GW${gw} saved from the data of ${M.generated}. Teams making a move: Balanced ${mv("plan")}, Safe ${mv("safe")}, Aggressive ${mv("aggressive")}, simple ${mv("simple")} of ${squads.length}`);
}
const run = {check, score, record, report: async () => save("report.md", L.report(records(), actuals()) + "\n")}[cmd];
if (!run){ console.log("Use: node record.js check | score | record | report"); process.exit(2); }
run().then(() => process.exit(0), e => { console.error(e); process.exit(1); });
