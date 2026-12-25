// Checks for the planner: free transfers, drafts, chips and the solver. Run it from anywhere, about a minute (FULL=1 adds a longer solver comparison, about seven):
//   NODE_PATH=$(npm root -g) node tests/planner.test.js        (needs Playwright with Chromium; no server, no internet)
//   node tests/planner.test.js draft                           (only the groups whose name contains “draft”)
// It opens site/index.html with saved data (tests/fixtures: GW17 of 2026/27, two real squads and 48 real transfer
// histories with every name and ID taken out) and checks each plan against FPL's rules with its own code, not the app's.
const {chromium, devices} = require("playwright"), fs = require("fs"), path = require("path"), zlib = require("zlib");
const SITE = process.env.SITE || path.join(__dirname, "..", "site"), FX = path.join(__dirname, "fixtures");
const DATA = zlib.gunzipSync(fs.readFileSync(path.join(FX, "data-gw17.json.gz"))), SQUADS = JSON.parse(fs.readFileSync(path.join(FX, "squads.json"))), HIST = JSON.parse(fs.readFileSync(path.join(FX, "histories.json")));
const MATCHES_GW17 = zlib.gunzipSync(fs.readFileSync(path.join(FX, "matches-gw17.json.gz")));   // the engine's matches.json for the same gameweek
const TYPES = {html: "text/html; charset=utf-8", js: "text/javascript", json: "application/json", wasm: "application/wasm", css: "text/css", png: "image/png", woff2: "font/woff2"};
//   PART=1/3 node tests/planner.test.js                         (every third group, to run parts side by side)
const only = process.argv[2] || "", part = process.env.PART && process.env.PART.split("/").map(Number);
let pass = 0, fail = 0;
const check = (name, ok, detail = "") => { if (ok) pass++; else { fail++; console.log(`  FAIL ${name}${detail ? ": " + detail : ""}`); } };

// the app's own functions, reachable from here (added to the copy the browser gets, never to the file)
const HOOK = `window.__t = {forAgainst, playerOverview, playerGames, playerFixtures, playerStats, moreOnHim, playerMatches, playerTag, startTag, outTag, rowTag, dcRecord, dcReal, get MATCHES(){ return MATCHES; }, get FX(){ return FX; }, get T(){ return T; }, dropMatches(){ MATCHES = null; }, diff, xgClass, csClass, vsFplView, sendKey, teamValueAt, profSet, profRes, pickProfile, solveOthers, runWhatIf, whatIf, weekModel, weekStats, avgScore, fieldEO, planSwing, setLook, gapReasons, ptsVar, get state(){ return state; }, get R(){ return RULES; }, get plans(){ return PLANS; }, worth, ftLeft, edgeOf, lineupFor, lineupAction, wiWait, dropPlanChips, chipAsk, solveChips, openRules, stopSolve, get D(){ return D; }, get P(){ return P; }, get GWS(){ return GWS; }, get LONG(){ return LONG; },
  get MK(){ return MK; }, EPW, solveExact, mckMark, mckOwn, mckHalf, weekMins, openPlayer, play60, minCheckRows, minCheckHtml, clearOldChecks, setData, openMinCheck, captainPair, get MINS(){ return MINS; }, get MCK(){ return MCK; },  startPoint, solveChips, replayDraft, draftState, draftIdsAt, draftMoves, draftChange, addDraftMove, pruneMoves, undoDraftChange, applyPlanToDraft, putPlanOnPitch, planOnPitch, planSig, guardPlan, setChip, chipAt, chipHalf,
  planTotal, saveRules, setRule, switchPlan, newPlan, tidyPlans, teamFromApi, sellPriceOf, ftCount, runSolve, startSure, blankPlan, planN, setAhead, applyMyTeam, newHighs, solveData, workersOff(on){ WORKERS = !on; }, get workers(){ return WORKERS; }, get jobs(){ return JOBS.size; }, stopSolve, planSaleNote,
  record(){ const j = solveJob, out = []; solveJob = async (d, lim, live) => { const r = await j(d, lim, live); out.push({d, r}); return r; }; return () => { solveJob = j; return out; }; },
  chipOrder, ensureChipPlan, openChipSheet, tcLine, fhLensHtml, bbLensHtml, tcLensData, chipCall, planNow, captainNow, resultLive, sureText, confidence, minutesSecurity, buildVerdicts, showSheet, closeSheet, firstOpen, applyMyTeam, syncMyTeam, correctStoredFt, attachMine, openMade, saveMade, undoMade, moveDecision, planChip, saveSquad, render, prep, loadHighs,
  timeouts(f){ const n = newHighs, w = WORKERS; WORKERS = false; newHighs = async () => { const h = await n(); return {solve: (lp, o) => f(h, lp, o)}; }; return () => { newHighs = n; WORKERS = w; }; }};`;
const HTML = fs.readFileSync(path.join(SITE, "index.html"), "utf8").replace(/\}\)\(\);\s*<\/script>\s*<\/body>/, m => HOOK + m);

let browser;
// the saved data is from the days before GW17's deadline (26 Dec 2026, 11:00 UTC), so the app is told it's then: otherwise these
// checks would change with today's date. The clock still runs.
const BEFORE = "2026-12-24T12:00:00Z", AFTER = "2026-12-26T13:00:00Z";
const setClock = at => { const R = Date, off = R.parse(at) - R.now(); window.Date = class extends R { constructor(...a){ if (a.length) super(...a); else super(R.now() + off); } static now(){ return R.now() + off; } }; };
async function open(team = 0, squad = {}, store = {}, at = BEFORE){
  const s = SQUADS[team], ctx = await browser.newContext({...devices["iPhone 13"], serviceWorkers: "block"});
  await ctx.route("**/*", r => { const u = new URL(r.request().url()); if (u.host !== "localhost:8777") return r.abort();
    const p = u.pathname === "/" ? "/index.html" : u.pathname, f = path.join(SITE, p);
    if (p === "/index.html") return r.fulfill({body: HTML, contentType: TYPES.html});
    if (p === "/data.json") return r.fulfill({body: DATA, contentType: TYPES.json});
    if (p === "/matches.json") return r.fulfill({body: MATCHES_GW17, contentType: TYPES.json});
    if (p === "/live.json" || !fs.existsSync(f)) return r.fulfill({status: 404, body: ""});
    return r.fulfill({body: fs.readFileSync(f), contentType: TYPES[f.split(".").pop()] || "application/octet-stream"}); });
  await ctx.addInitScript(setClock, at);
  const init = {"fpllab.guide.v1": "1", "fpllab.squad.v1": JSON.stringify(Object.assign({ids: s.ids, bank: s.bank, ft: 2, chips: {wildcard: false, freehit: false, bboost: false, "3xc": false}}, squad)), ...store};
  await ctx.addInitScript(o => { if (!localStorage.getItem("fpllab.guide.v1")) Object.entries(o).forEach(([k, v]) => localStorage.setItem(k, v)); }, init);
  const pg = await ctx.newPage(); pg.errs = []; pg.on("pageerror", e => pg.errs.push(e.message));
  await pg.goto("http://localhost:8777/#squad"); await pg.waitForFunction(() => window.__t && __t.D, null, {timeout: 20000});
  await pg.evaluate(s => { __t.D.my = {id: 9, gw: 16, ids: s.ids, sell: s.sell, bank: s.bank, ft: 2, chips: {}, chips_used: [], picks: []}; __t.saveRules(); __t.render(); }, s); return pg;
}
const ALL = {wildcard: true, freehit: true, bboost: true, "3xc": true};
const solved = pg => pg.waitForFunction(() => !__t.state.solving, null, {timeout: 90000});

// FPL's rules, written out separately from the app
const squadTab = p => p.evaluate(() => { location.hash = "#squad"; }).then(() => p.waitForSelector(".solvebar"));
const legal = `(res, o) => { const t = __t, bad = [], P = t.P, own = new Set(res.sq0), paid = {}; let sq = [...res.sq0], bank = Math.round(res.bank0 * 10), ft = res.ft0, last = -1;
  const ten = x => Math.round(x * 10), used = {};
  const squadOk = (l, w) => { if (new Set(l).size !== 15) bad.push(w + ": " + new Set(l).size + " players"); const n = [0,0,0,0,0], c = {}; l.forEach(id => { n[P[id].pos]++; c[P[id].t] = (c[P[id].t] || 0) + 1; });
    if (n.slice(1).join() !== "2,5,5,3") bad.push(w + ": positions " + n.slice(1)); return c; };
  res.steps.forEach(st => { const w = "week " + (st.t + 17), free = st.chip === "wc" || st.chip === "fh", buys = st.buys.map(p => p.id), sells = st.sells.map(p => p.id);
    if (st.t !== last + 1 && last >= 0) bad.push(w + ": out of order"); last = st.t;
    const was = {}; sq.forEach(id => { was[P[id].t] = (was[P[id].t] || 0) + 1; });
    sells.forEach(id => { if (!sq.includes(id)) bad.push(w + ": sells someone not owned"); }); buys.forEach(id => { if (sq.includes(id)) bad.push(w + ": buys someone owned"); });
    if (st.chip !== "fh") sells.forEach(id => { bank += own.has(id) ? ten(t.sellPriceOf(P[id])) : ten(P[id].price); own.delete(id); }), buys.forEach(id => { bank -= ten(P[id].price); });
    sq = sq.filter(id => !sells.includes(id)).concat(buys);
    if (st.chip === "fh" && buys.length) bad.push(w + ": transfers in a Free Hit week");
    const c = squadOk(sq, w); Object.keys(c).forEach(k => { if (c[k] > 3 && c[k] > (was[k] || 0)) bad.push(w + ": more than three from one club"); });
    if (sq.slice().sort().join() !== st.squad.map(p => p.id).sort().join()) bad.push(w + ": squad doesn't follow from the transfers");
    if (bank < 0) bad.push(w + ": bank " + bank / 10); if (st.chip !== "fh" && st.bank * 10 - bank > 0.51) bad.push(w + ": bank shown too high, " + st.bank + ", really " + bank / 10);
    const team = st.chip === "fh" ? st.fhSquad.map(p => p.id) : sq; if (st.chip === "fh"){ const k = squadOk(team, w + " FH"); if (Object.values(k).some(n => n > 3)) bad.push(w + ": FH club limit"); }
    const xi = st.xi.map(p => p.id), n = [0,0,0,0,0]; xi.forEach(id => n[P[id].pos]++);
    if (xi.length !== 11 || xi.some(id => !team.includes(id))) bad.push(w + ": line-up of " + xi.length); if (n[1] !== 1 || n[2] < 3 || n[3] < 2 || n[4] < 1) bad.push(w + ": formation " + n.slice(1));
    if (!st.cap || !xi.includes(st.cap.id)) bad.push(w + ": captain not in the team");
    if (st.ft !== ft) bad.push(w + ": free transfers shown " + st.ft + ", really " + ft); const hits = free ? 0 : Math.max(0, buys.length - ft); if (st.hits !== hits) bad.push(w + ": hits shown " + st.hits + ", really " + hits);
    ft = free ? ft : Math.min(5, Math.max(0, ft - buys.length) + 1);
    if (st.chip){ const k = st.chip + (st.t + 17 > 19 ? 2 : 1); if (used[k]) bad.push(w + ": " + st.chip + " twice"); used[k] = 1; }
    if (o.hits === "off" && hits && !o.force) bad.push(w + ": hit taken"); if (o.hits === "one" && hits > 1) bad.push(w + ": " + hits + " hits"); });
  return bad; }`;

const GROUPS = {
  async "free transfers"(){
    const pg = await open();
    const r = await pg.evaluate(H => { let weeks = 0, wrong = 0;
      H.forEach(h => { const cur = h.weeks.map(([event, a, b]) => ({event, event_transfers: a, event_transfers_cost: b})), chips = h.chips.map(([name, event]) => ({name, event})), chipAt = Object.fromEntries(h.chips.map(([n, e]) => [e, n]));
        cur.forEach((w, k) => { if (!k || ["wildcard", "freehit"].includes(chipAt[w.event])) return;
          const ft = __t.teamFromApi(1, w.event, {current_event: w.event - 1}, {current: cur.slice(0, k), chips: chips.filter(c => c.event < w.event)}, {}).ft;
          weeks++; if (4 * Math.max(0, w.event_transfers - ft) !== w.event_transfers_cost) wrong++; }); });
      return {weeks, wrong}; }, HIST);
    check(`48 real histories: what FPL charged matches our count in all ${r.weeks} weeks`, r.wrong === 0 && r.weeks > 400, `${r.wrong} of ${r.weeks} wrong`);
    const z = await pg.evaluate(() => { const o = {}; __t.state.squad.ft = 0; o.zero = __t.ftCount(); o.wk = __t.draftState().weeks.map(w => w.ftBefore).join(); __t.state.squad.ft = null; o.none = __t.ftCount(); __t.state.squad.ft = 5; o.cap = __t.draftState().weeks.map(w => w.ftBefore).join(); return o; });
    check("0 free transfers stays 0", z.zero === 0 && z.wk === "0,1,2,3,4,5", JSON.stringify(z)); check("unknown counts as 1", z.none === 1); check("never more than 5", z.cap === "5,5,5,5,5,5");
    await pg.context().close();
  },
  async "draft moves"(){
    const pg = await open(0, {ft: 2});
    const r = await pg.evaluate(() => { const t = __t, P = t.P, out = {}, S = t.state.squad, bad = [];
      const by = (pos, not) => t.D.players.filter(p => p.pos === pos && !not.includes(p.id) && p.price <= 5.5).sort((a, b) => b.ep6 - a.ep6);
      // after any change: 15 different players every week, right positions, and the bank worked out from scratch
      const sound = why => { const ws = t.draftState().weeks, ms = t.draftMoves(); let own = new Set(S.ids), bank = Math.round(S.bank * 10), sq = [...S.ids], ft = t.ftCount();
        ws.forEach(w => { const mv = ms.filter(m => m.gw === w.gw), free = w.chip === "wc" || w.chip === "fh"; mv.forEach(m => { bank += Math.round(10 * (own.has(m.out) ? t.sellPriceOf(P[m.out]) : P[m.out].price)) - Math.round(10 * P[m.in].price); own.delete(m.out); sq = sq.map(x => x === m.out ? m.in : x); });
          if (new Set(w.ids).size !== 15 || w.ids.join() !== sq.join()) bad.push(`${why} GW${w.gw}: squad`); if (Math.abs(w.bank * 10 - bank) > 0.01) bad.push(`${why} GW${w.gw}: bank ${w.bank} v ${bank / 10}`);
          if (w.ftBefore !== ft || w.hits !== (free ? 0 : Math.max(0, mv.length - ft))) bad.push(`${why} GW${w.gw}: transfers`); ft = free ? ft : Math.min(5, Math.max(0, ft - mv.length) + 1); }); };
      const d = S.ids.filter(id => P[id].pos === 2), b = by(2, S.ids).filter(p => S.ids.filter(x => P[x].t === p.t).length < 2), [x, y, z] = b, go = (i, o, n) => { t.state.pitchGw = i; t.draftChange(() => { t.addDraftMove(o, n); }, "x"); sound(`move ${i}`); };
      go(0, d[0], x.id); go(1, x.id, y.id); go(2, y.id, z.id); go(2, d[1], x.id); out.n = t.draftMoves().length;
      // take the first one off: everything built on it goes too, and Undo brings it all back
      t.draftChange(() => { t.draftMoves().splice(0, 1); }, "x"); sound("first removed"); out.after = t.draftMoves().length; out.toast = document.querySelector("#toast").innerText;
      t.undoDraftChange(); sound("undo"); out.back = t.draftMoves().length;
      // a gameweek 18 purchase brought forward to gameweek 17
      t.R.moves = []; go(1, d[0], x.id); go(0, d[1], x.id); out.earlier = t.draftMoves().map(m => m.gw).join(); 
      // Wildcard and Free Hit weeks
      S.chips = {wildcard: true, freehit: true, bboost: true, "3xc": true}; t.R.moves = []; t.setChip("wc", 18); go(1, d[0], x.id); go(1, d[1], y.id); go(1, d[2], z.id);
      const w = t.draftState().weeks; out.wc = [w[1].ftBefore, w[1].hits, w[2].ftBefore].join(); 
      t.draftChange(() => { t.setChip("fh", 18); }, "x"); sound("free hit"); const f = t.draftState().weeks; out.fh = [t.draftMoves().length, f[1].ftBefore, f[2].ftBefore, t.R.chips.wc].join();
      t.undoDraftChange(); out.fhUndo = [t.draftMoves().length, t.R.chips.wc, t.R.chips.fh].join(); sound("undo free hit");
      // drafts keep to themselves, whatever order they're opened in
      const n = t.draftMoves().length; t.newPlan(false); sound("new draft"); out.fresh = t.draftMoves().length; t.switchPlan(0); out.kept = t.draftMoves().length === n; sound("back"); 
      // three-a-club: a fourth player from one club doesn't go in
      t.R.moves = []; t.R.chips.wc = "off"; const club = P[S.ids[0]].t, four = t.D.players.filter(p => !S.ids.includes(p.id));
      const per = {}; S.ids.forEach(id => (per[P[id].t] = per[P[id].t] || []).push(id)); const full = Object.keys(per).find(k => per[k].length === 3);
      if (full){ const c = four.find(p => p.t === +full && S.ids.some(id => P[id].pos === p.pos && P[id].t !== p.t)), o = S.ids.find(id => P[id].pos === c.pos && P[id].t !== c.t); t.R.moves = [{gw: t.GWS[0], out: o, in: c.id}]; out.four = t.pruneMoves().length; } else out.four = 1;
      return {out, bad}; });
    const o = r.out; check("15 different players, positions, bank and free transfers right after every edit", !r.bad.length, r.bad.slice(0, 4).join("; "));
    check("moves that needed a removed one go with it", o.n === 4 && o.after < 3 && /Also removed/.test(o.toast), JSON.stringify(o)); check("Undo restores them", o.back === 4);
    check("Wildcard week: no hits, free transfers kept", o.wc === "3,0,3", o.wc); check("a Free Hit week takes the moves off, Undo puts them and the Wildcard back", o.fh === "0,3,3,off" && o.fhUndo === "3,18,off", o.fh + " / " + o.fhUndo);
    check("a new draft starts empty and the old one is kept", o.fresh === 0 && o.kept); check("no fourth player from a club", o.four === 1);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "chips"(){
    const pg = await open(0, {ft: 2, chips: ALL});
    const r = await pg.evaluate(() => { const t = __t, R = t.R, o = {};
      t.setChip("tc", 19); t.setChip("bb", 20); o.sets = [R.chips.tc, R.chips.bb, R.chips2.bb].join(); const c = t.solveChips(R, 0, 6); o.two = JSON.stringify(c);
      o.short = JSON.stringify(t.solveChips(R, 0, 2)); o.later = JSON.stringify(t.solveChips(R, 1, 6)); R.chips.wc = "auto"; o.auto = JSON.stringify(t.solveChips(R, 0, 6).wc);
      o.clash = t.setChip("fh", 19).join() + R.chips.tc; t.state.squad.chips = {wildcard: false, freehit: false, bboost: false, "3xc": false}; o.spent = Object.keys(t.solveChips(R, 0, 6)).join();
      // weeks that have gone by
      R.chips = {tc: 16, bb: "off", fh: "auto", wc: 18}; R.buy = [{id: t.D.players.find(p => !t.state.squad.ids.includes(p.id)).id, gw: 15}]; R.sell = [{id: t.state.squad.ids[3], gw: 18}]; t.tidyPlans();
      o.past = [R.chips.tc, R.chips.fh, R.chips.wc, R.buy.length, R.sell.length].join(); o.note = t.state.tidyNote; return o; });
    const far = await pg.evaluate(() => { const t = __t; t.state.squad.chips = {wildcard: true, freehit: true, bboost: true, "3xc": true}; const H = t.R.H; t.planChip("tc", 30); return [t.R.chips2.tc, t.R.H === H, !t.state.solving, document.querySelector("#toast").innerText].join("|"); });
    check("a chip beyond the planner's reach is saved, not solved", /^30\|true\|true\|Triple Captain saved for GW30/.test(far), far); await pg.evaluate(() => { const t = __t; delete t.R.chips2.tc; t.planChip("tc", 18); }); await pg.waitForFunction(() => __t.state.solving || __t.state.exact, null, {timeout: 10000}); await solved(pg);
    const near = await pg.evaluate(() => { const t = __t; return [t.state.exact && t.state.exact.steps[1].chip, t.R.chips.tc, t.state.exact && t.state.exact.start].join("|"); }); check("planning a chip solves with it", near === "tc|18|0", near);
    check("each week's chip goes to the right set", r.sets === "19,off,20", r.sets); check("both sets reach the solver", r.two === '{"tc":{"on":[2],"free":[]},"bb":{"on":[3],"free":[]}}', r.two);
    check("chips outside the window are left out", r.short === "{}" && r.later.includes('"tc":{"on":[1]'), r.short + r.later); check("“Best week” stops at the half's end", r.auto === '{"on":[],"free":[0,1,2]}', r.auto);
    check("one chip a week", r.clash === "tcoff", r.clash); check("a spent chip isn't used, the next set's is", r.spent === "bb", r.spent);
    check("past chip weeks and rules are cleared, future ones kept", r.past === "off,auto,18,0,1" && /GW16/.test(r.note), r.past + r.note); await pg.context().close();
  },
  async "plans follow the draft"(){
    const pg = await open(0, {ft: 2, bank: 4.4, chips: ALL}); await pg.evaluate(() => { __t.R.H = 2; __t.saveRules(); __t.runSolve(); }); await solved(pg);
    const keep = async (name, change, undo, gone = true) => { const o = await pg.evaluate(([c, u]) => { const t = __t, ex = t.state.exact, R = t.R, res = R.result; new Function("t", c)(t); t.guardPlan(); const cleared = !t.state.exact; new Function("t", u)(t); t.state.exact = ex; R.result = res; t.guardPlan(); return {had: !!ex, cleared, back: !!t.state.exact}; }, [change, undo]); check(`${name} ${gone ? "clears" : "keeps"} the plan`, o.had && o.cleared === gone && o.back, JSON.stringify(o)); };
    await keep("a different number of free transfers", "t.state.squad.ft = 0", "t.state.squad.ft = 2"); await keep("a different bank", "t.state.squad.bank = 1", "t.state.squad.bank = 4.4"); await keep("a different squad", "t.state.squad.ids[14] = 1", "t.state.squad.ids[14] = 112");
    await keep("a chip choice", "t.R.chips.tc = 18", "t.R.chips.tc = 'off'"); await keep("losing a chip", "t.state.squad.chips.wildcard = false", "t.state.squad.chips.wildcard = true"); await keep("a rule", "t.R.lock.push(385)", "t.R.lock.pop()"); await keep("a longer window", "t.R.H = 4", "t.R.H = 2");
    await keep("a drafted move", "t.R.moves.push({gw: 17, out: 385, in: 1})", "t.R.moves = []"); await keep("the pitch showing another week", "t.state.pitchGw = 1", "t.state.pitchGw = 0", false); await keep("the Players page slider", "t.setAhead(3)", "t.setAhead(6)", false);
    const r = await pg.evaluate(async () => { const t = __t, o = {}, ex = t.state.exact, other = ex.alt && !ex.steps[0].buys.length ? ex.alt : ex; t.state.exact = other; const before = t.state.squad.ids.join();
      t.putPlanOnPitch(); o.kept = t.state.exact === other && !!t.R.result; o.on = t.planOnPitch(other); o.n = t.draftMoves().length; o.toast = document.querySelector("#toast").innerText; t.undoDraftChange(); o.undone = t.draftMoves().length === 0 && t.state.exact === other;
      t.newPlan(false); o.other = !t.state.exact; t.switchPlan(0); o.home = t.state.exact === other; o.same = t.state.squad.ids.join() === before; return o; });
    check("putting it on the pitch keeps the plan and Undo takes it off", r.kept && r.on && r.undone, JSON.stringify(r)); check("each draft shows its own plan", r.other && r.home && r.same);
    // change something, or open another draft, while the solver is running
    await pg.evaluate(() => { __t.runSolve(); __t.state.squad.bank = 1; }); await solved(pg); const m = await pg.evaluate(() => { const o = [!__t.state.exact, __t.state.planNote]; __t.state.squad.bank = 4.4; return o; }); check("a change during the solve drops the plan and says so", m[0] && /changed while/.test(m[1]), m.join());
    await pg.evaluate(() => { __t.runSolve(); __t.switchPlan(1); }); await solved(pg); const s = await pg.evaluate(() => { const o = [!__t.state.exact, !__t.R.result]; __t.switchPlan(0); return o.concat(!!__t.state.exact); }); check("a plan belongs to the draft it started from", s.join() === "true,true,true", s.join());
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "your own transfers"(){
    const pg = await open(0, {ft: 5, bank: 4.4, chips: ALL});
    const r = await pg.evaluate(() => { const t = __t, P = t.P, S = () => t.state.squad, o = {}, out = S().ids.filter(id => P[id].pos === 3).slice(0, 2), ins = t.D.players.filter(p => p.pos === 3 && !S().ids.includes(p.id) && p.price < 5.6 && S().ids.filter(x => P[x].t === p.t).length < 2).slice(0, 2).map(p => p.id);
      const was = JSON.stringify([S().ids, S().bank, S().ft]), want = Math.round(10 * (S().bank + t.sellPriceOf(P[out[0]]) + t.sellPriceOf(P[out[1]]) - P[ins[0]].price - P[ins[1]].price)) / 10;
      t.R.moves = [{gw: 17, out: out[0], in: ins[0]}, {gw: 18, out: ins[0], in: ins[1]}]; t.openMade([{out: out[0], in: ins[0]}, {out: out[1], in: ins[1]}]); o.asks = document.querySelector("[data-madesave]").disabled; t.MK.ft = 3; t.saveMade();
      o.squad = new Set(S().ids).size === 15 && ins.every(x => S().ids.includes(x)) && !out.some(x => S().ids.includes(x)); o.bank = [S().bank, want]; o.ft = S().ft; o.moves = t.draftMoves().length; o.buyPrice = t.sellPriceOf(P[ins[0]]) === P[ins[0]].price;
      // your team from FPL loads again before the deadline (still last gameweek's): nothing you said is lost
      Object.assign(t.D.my, {bank: 4.4, ft: 4}); S().syncedGw = 16; S().syncedId = 9; t.saveSquad(); t.syncMyTeam(); o.kept = S().ft === 3 && !!S().made;
      const during = JSON.stringify(S()); t.undoMade(true); o.undo = JSON.stringify([S().ids, S().bank, S().ft]) === was && !S().made; t.state.squad = JSON.parse(during);
      t.D.my = {...t.D.my, gw: 17, ft: 2, bank: 1.1}; t.syncMyTeam(); o.replaced = S().ft === 2 && S().bank === 1.1 && !S().made; return o; });
    check("squad and bank follow the transfers you say you've made", r.squad && r.bank[0] === r.bank[1], JSON.stringify(r)); check("it asks how many free transfers are left and keeps your number", r.asks && r.ft === 3); check("drafted moves already made come off the draft", r.moves === 0);
    check("a player just bought sells for what you paid", r.buyPrice); check("they survive a refresh before the deadline", r.kept); check("they can be undone", r.undo); check("FPL's own squad replaces them after the deadline", r.replaced);
    // counts saved by the old version, one too high after a Free Hit
    const fix = await pg.evaluate(() => { const t = __t, S = t.state.squad, o = [], go = (ft, ok) => { S.ft = ft; delete S.made; localStorage.setItem("fpllab.ftok.v1", ok ? "9:17" : ""); t.correctStoredFt({v: 1, id: 9, my: {gw: 17, ft: 5}}); o.push(S.ft + (localStorage.getItem("fpllab.ftok.v1") ? "ok" : "")); }; t.D.my.ft = 4; localStorage.setItem("fpllab.myid.v1", "9"); go(5, false); go(5, true); go(1, true); return o.join(); });
    check("old counts are corrected, confirmed ones are asked about again, your own number stays", fix === "4,5,1ok", fix); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "a Wildcard you've played"(){
    const pg = await open(0, {ft: 2, bank: 4.4, chips: ALL}); await pg.evaluate(() => { const t = __t; t.R.H = 3; t.setChip("wc", 17); t.R.chips.tc = "auto"; t.saveRules(); t.runSolve(); }); await solved(pg);
    await pg.evaluate(() => { const t = __t; t.putPlanOnPitch(true); t.openMade(t.draftMoves().filter(m => m.gw === 17), 2); }); 
    const a = await pg.evaluate(() => { const t = __t, o = {on: document.querySelector("[data-madewc]").getAttribute("aria-checked"), n: t.MK.moves.length}; t.saveMade(); const w = t.draftState().weeks; o.ft = [w[0].ftBefore, w[1].ftBefore, w[2].ftBefore].join(); o.chip = t.chipAt(17); t.runSolve(); return o; }); await solved(pg); await pg.evaluate(() => { location.hash = "squad"; }); await pg.waitForSelector(".w1card", {timeout: 5000}).catch(() => {});
    check("the week stays a Wildcard week and no extra free transfer appears", a.on === "true" && a.n > 2 && a.chip === "wc" && a.ft === "2,2,3", JSON.stringify(a));
    const b = await pg.evaluate(() => { const t = __t, e = t.state.exact; return {chip: e.steps[0].chip, tc: e.steps.filter(x => x.chip === "tc").map(x => x.t), card: (document.querySelector(".w1card h3") || {innerText: "no card: " + t.state.planNote}).innerText, home: t.planNow().title, ask: document.querySelector("#askrow").innerText}; });
    check("no second chip that week", b.chip === "wc" && !b.tc.includes(0), JSON.stringify(b)); check("the plan says it's played, not to play it", /^Your Wildcard/.test(b.card) && /^Your Wildcard/.test(b.home) && !/Play your Wildcard/.test(b.ask), JSON.stringify(b));
    // it's used up: nothing offers it again, a new draft knows about it, and no other chip can take this week
    const u = await pg.evaluate(() => { const t = __t, o = {}, S = t.state; const c = t.ensureChipPlan(), pick = t.chipOrder(c).pick; o.pick = JSON.stringify(pick); o.first = Math.min(...Object.values(pick)); S.squadView = "chips"; t.render(); o.page = document.querySelector("#view").innerText; S.squadView = "mine";
      t.openChipSheet("wc"); o.sheet = document.querySelector("#sheetBody").innerText; o.btn = !!document.querySelector("#sheetBody [data-chipplan]"); t.closeSheet(); t.newPlan(false); o.fresh = [t.chipAt(17), t.draftState().weeks[1].ftBefore].join(); t.planChip("tc", 17); o.forced = [t.chipAt(17), t.draftState().weeks[1].ftBefore].join(); t.stopSolve(); return o; });
    check("a played Wildcard isn't offered again", !/wc/.test(u.pick) && u.first >= 18 && !/Wildcard GW1|Worth it now/.test(u.page) && /You played it in GW17/.test(u.sheet) && !u.btn, JSON.stringify({...u, page: u.page.slice(0, 300)}));
    check("it holds in a new draft and against another chip", u.fresh === "wc,2" && u.forced === "wc,2", u.fresh + " / " + u.forced);
    await pg.evaluate(() => { const t = __t; t.plans.splice(1); t.switchPlan(0); t.saveRules(); });
    const both = await pg.evaluate(() => { const t = __t, S = t.state.squad, x = [...S.ids], o = [], one = () => { const x = S.ids.find(id => t.P[id].pos === 3), y = t.D.players.find(p => p.pos === 3 && !t.state.squad.ids.includes(p.id) && p.price < 5 && t.state.squad.ids.filter(i => t.P[i].t === p.t).length < 3); return [{out: x, in: y.id}]; };
      const keep = JSON.stringify(S.made && S.made.was); t.undoMade(true); t.newPlan(false); const [A, B] = t.plans; Object.assign(A.chips, {tc: 17, wc: "auto", bb: "off", fh: "off"}); Object.assign(B.chips, {bb: 17, wc: 19, tc: "off", fh: "off"}); t.switchPlan(0); const was = JSON.stringify([A.chips, B.chips]);
      t.openMade(one(), 2); t.MK.wc = true; t.saveMade(); o.push(t.chipAt(17, A) + t.chipAt(17, B)); 
      // the switch on its own: off gives the chip back, on again uses it
      const flip = () => { t.openMade([], 2); document.querySelector("[data-madewc]").click(); const ok = !document.querySelector("[data-madesave]").disabled; t.saveMade(); return [ok, t.state.squad.chips.wildcard, t.state.squad.made.moves.length].join(""); }; o.push(flip(), flip());
      t.undoMade(true); o.push(JSON.stringify([A.chips, B.chips]) === was, t.state.squad.chips.wildcard); t.openMade(one(), 2); t.MK.wc = true; t.saveMade(); t.applyMyTeam(); t.R.chips.tc = "off"; o.push(t.chipAt(17) || "none"); t.plans.splice(1); t.switchPlan(0); t.setChip("wc", 17); t.R.chips.bb = "off"; t.saveRules(); return o.join(); });
    check("undoing or resetting leaves every draft's chips alone, and the switch can be changed on its own", both === "wcwc,truetrue1,truefalse1,true,true,none", both);
    await pg.evaluate(() => { const t = __t; const x = t.state.squad.ids.find(id => t.P[id].pos === 3), y = t.D.players.find(p => p.pos === 3 && !t.state.squad.ids.includes(p.id) && p.price < 5 && t.state.squad.ids.filter(i => t.P[i].t === p.t).length < 3); t.state.squad.chips = {wildcard: true, freehit: true, bboost: true, "3xc": true}; t.openMade([{out: x, in: y.id}], 2); t.saveMade(); });
    const c = await pg.evaluate(() => { const t = __t; t.undoMade(true); const o = [t.chipAt(17), !t.state.squad.made]; const x = t.state.squad.ids.find(id => t.P[id].pos === 3), y = t.D.players.find(p => p.pos === 3 && !t.state.squad.ids.includes(p.id) && p.price < 5 && t.state.squad.ids.filter(i => t.P[i].t === p.t).length < 3);
      t.setChip("wc", "off"); t.R.moves = []; t.openMade([{out: x, in: y.id}], 2); o.push(document.querySelector("[data-madewc]").getAttribute("aria-checked")); document.querySelector("[data-madewc]").click(); t.saveMade(); o.push(t.chipAt(17), t.draftState().weeks[1].ftBefore); t.undoMade(true); o.push(t.chipAt(17) || "none"); return o.join(); });
    check("undoing keeps a planned Wildcard, and the switch in the sheet sets and clears one", c === "wc,true,false,wc,2,none", c); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "putting a plan on and taking it off"(){
    const pg = await open(0, {ft: 5, bank: 4.4, chips: ALL}); await pg.evaluate(() => { const t = __t; t.R.H = 3; t.R.chips.tc = t.R.chips.bb = "auto"; t.saveRules(); t.runSolve(); }); await solved(pg);
    const a = await pg.evaluate(() => { const t = __t, ex = t.state.exact; t.putPlanOnPitch(); const on = t.state.exact === ex; t.undoDraftChange(); return {on, kept: t.state.exact === ex, note: t.state.planNote || "", chips: t.R.chips.tc + t.R.chips.bb, moves: t.draftMoves().length, buys: ex.steps[0].buys.length}; });
    check("Undo keeps the plan when a chip was on “Best week”", a.on && a.kept && !a.note && a.chips === "autoauto" && !a.moves, JSON.stringify(a));
    // your own GW18 move that the plan makes in GW17
    await pg.evaluate(() => { const t = __t; t.R.chips.tc = t.R.chips.bb = "off"; t.saveRules(); t.runSolve(); }); await solved(pg);
    const m = await pg.evaluate(() => { const t = __t, e = t.state.exact.steps[0], b = [...e.buys].sort((x, y) => y.price - x.price)[0]; const s = b && e.sells.find(p => p.pos === b.pos); return b ? [s.id, b.id] : null; });
    if (!m) check("a plan with a move this week to test with", false); else {
      await pg.evaluate(([o, i]) => { const t = __t; t.R.moves = [{gw: 18, out: o, in: i}]; t.saveRules(); t.runSolve(); }, m); await solved(pg);
      const b = await pg.evaluate(([o, i]) => { const t = __t, ex = t.state.exact, early = ex.steps[0].buys.some(p => p.id === i); t.putPlanOnPitch(true); const r = {early, kept: t.state.exact === ex, moves: t.draftMoves().filter(x => x.in === i).length, toast: document.querySelector("#toast").innerText}; t.undoDraftChange(); r.back = t.state.exact === ex && t.draftMoves().length === 1; return r; }, m);
      check("a later move of yours that the plan makes now doesn't cost you the plan", b.early && b.kept && b.moves === 1 && !/no longer fit/.test(b.toast) && b.back, JSON.stringify(b)); }
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "waiting means waiting"(){
    const pg = await open(1, {ft: 2, chips: {...ALL, wildcard: false, bboost: false, "3xc": false}});
    const r = await pg.evaluate(async () => { const t = __t, R = Object.assign(t.blankPlan("t"), {H: 6}); R.chips.fh = "auto"; const stop = t.record(), s = t.startPoint(0), res = await t.solveExact(s.squad, s.bank, s.ft, {rules: R}), all = stop();
      const wait = all.filter(x => x.d.noBuyAt0), full = all.filter(x => !x.d.noBuyAt0)[0]; return {free: wait.map(x => (x.d.chips.fh || {free: []}).free.join()), main: full.d.chips.fh.free.join(), first: res.steps[0].chip, edge: res.edge, alt: res.alt && res.alt.steps[0].chip}; });
    check("the plan that waits keeps the Free Hit too", r.free.length === 1 && r.free[0] === "1,2" && r.main === "0,1,2" && r.alt !== "fh", JSON.stringify(r)); await pg.context().close();
  },
  async "Home, chips and players agree"(){
    const pg = await open(0, {ft: 2, bank: 4.4, chips: {...ALL, wildcard: false}}); await pg.evaluate(() => { const t = __t; t.R.H = 2; t.saveRules(); t.runSolve(); }); await solved(pg);
    const h = await pg.evaluate(() => { const t = __t, o = [t.resultLive(), !!t.planNow()], g = t.D.meta.generated; t.D.meta.generated = "2026-12-25T08:00+00:00"; o.push(t.resultLive(), !!t.planNow()); t.D.meta.generated = g; return o.join(); });
    check("newer numbers take the old plan off Home", h === "true,true,false,false", h);
    const s = await pg.evaluate(() => { const t = __t, was = t.state.sure, go = (k, n) => { t.state.sure = {counts: {b1: k}, n, N: 8, tried: 8, done: true}; return /solid/.test(t.sureText(1)); }, o = [go(5, 5), go(6, 6), go(6, 7), go(7, 8), go(6, 8), go(4, 5)].join(); t.state.sure = was; return o; });
    check("How sure goes by the share of finished re-runs", s === "true,true,true,true,false,false", s);
    const c = await pg.evaluate(() => { const t = __t, c = t.ensureChipPlan(), pick = t.chipOrder(c).pick, one = (h, re) => { const d = document.createElement("div"); d.innerHTML = h; const m = d.textContent.match(re); return m ? +m[1] : null; }, o = {pick, captain: one(t.tcLine(), /Best week: GW(\d+)/), fh: one(t.fhLensHtml(c), /(?:Best|fit in): GW(\d+)/)}; t.openChipSheet("fh"); o.btn = +document.querySelector("[data-chipplan].primary").dataset.g; t.state.tcSrc = "all"; t.openChipSheet("tc"); o.any = document.querySelector("#sheetBody").innerText; t.state.tcSrc = "squad"; t.closeSheet(); return o; });
    check("the Captain tab gives the same Triple Captain week as the Chips page", c.captain === c.pick.tc, JSON.stringify([c.pick, c.captain])); check("the Free Hit page names one best week", c.fh === c.pick.fh && c.btn === c.pick.fh, JSON.stringify([c.pick, c.fh, c.btn])); check("“Anyone” doesn't carry the note about your own squad", !/best week on its own/.test(c.any));
    const n = await pg.evaluate(() => { const t = __t, p = t.D.players.filter(p => p.st === "a" && !t.state.squad.ids.includes(p.id) && t.buildVerdicts()[p.id].word === "Buy")[0], keep = [p.st, p.av, p.ep, p.news]; Object.assign(p, {st: "n", av: [0, ...p.av.slice(1)], ep: [0, ...p.ep.slice(1)], news: "Ineligible to face his parent club"});
      const v = t.buildVerdicts()[p.id], o = [v.word, /parent club/.test(v.why), t.minutesSecurity(p).level, t.confidence(p).lv].join(); [p.st, p.av, p.ep, p.news] = keep; return o; });
    check("a player who can't play this week isn't a Buy, nailed or high confidence", n === "Watch,true,yellow,Low", n);
    const w = await pg.evaluate(() => { const t = __t, bad = [], say = p => t.confidence(p).word, p = t.D.players.find(p => p.st === "a" && say(p) === "Likely to start"), keep = [p.st, p.av, p.hand];
      t.D.players.forEach(q => { if (say(q) === "Likely to start" && t.play60(q) < 0.5) bad.push(q.n); });
      const o = [bad.length, say(Object.assign(p, {st: "d", av: [0.75, ...p.av.slice(1)]})), say(Object.assign(p, {st: "i", av: [0, ...p.av.slice(1)]}))]; [p.st, p.av, p.hand] = keep; return o.join(); });
    check("the words about starting stay true when he's flagged, out or unlikely to play an hour", w === "0,Not certain to start,Can’t play this week", w);
    // a tab tapped while the closing sheet is still stepping back
    const tab = []; for (const wait of [0, 170, 190, 210, 230, 260]){ await pg.evaluate(async w => { location.hash = "squad"; await new Promise(r => setTimeout(r, 120)); __t.openChipSheet("bb"); await new Promise(r => setTimeout(r, 60)); __t.closeSheet(); await new Promise(r => setTimeout(r, w)); document.querySelector('nav a[href="#players"]').click(); }, wait); await pg.waitForTimeout(500); tab.push(await pg.evaluate(() => location.hash)); }
    check("a tab tapped just after closing a sheet always opens", tab.every(x => x === "#players"), tab.join()); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "chips after the deadline"(){
    for (const [name, chips] of [["only the Wildcard", {...ALL, freehit: false, bboost: false, "3xc": false}], ["all four", ALL]]){
      const pg = await open(1, {ft: 2, chips}, {}, AFTER);
      const r = await pg.evaluate(() => { const t = __t, c = t.ensureChipPlan(), o = {open: t.firstOpen(), weeks: [...c.tc, ...c.bb, ...c.fh].map(x => x.g), wc: c.wcAt[0].g, pick: t.chipOrder(c).pick, left: t.chipOrder(c).left, btn: []};
        ["tc", "bb", "fh", "wc"].forEach(k => { t.openChipSheet(k); document.querySelectorAll("#sheetBody [data-chipplan]").forEach(b => o.btn.push(+b.dataset.g)); }); t.closeSheet(); location.hash = "squad"; t.state.squadView = "chips"; t.render(); o.page = document.querySelector("#view").innerText; t.state.squadView = "mine"; return o; });
      check(`${name}: the locked gameweek isn't offered`, r.open === 1 && !r.weeks.includes(17) && r.wc === 18 && r.btn.length && !r.btn.includes(17), JSON.stringify({...r, page: ""})); check(`${name}: the Wildcard gets a week`, name === "all four" || (r.pick.wc >= 18 && !r.left.length && !/Won’t fit|order: ,/.test(r.page)), r.page.slice(0, 500)); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close(); }
    // the last week of a set, once it's locked: the next set's weeks, never the locked one
    const pg = await open(1, {ft: 2, chips: ALL}, {}, AFTER); await pg.evaluate(() => { const t = __t; t.D.meta.rules = {...t.D.meta.rules, chip_half_end: 17}; t.state.chipPlan = null; t.ensureChipPlan(); ["tc", "bb", "fh", "wc"].forEach(k => t.openChipSheet(k)); t.closeSheet(); t.tcLine(); ["mine", "chips"].forEach(v => { t.state.squadView = v; t.render(); }); });
    const last = await pg.evaluate(() => { const t = __t, b = []; ["tc", "bb", "fh", "wc"].forEach(k => { t.openChipSheet(k); document.querySelectorAll("#sheetBody [data-chipplan]").forEach(x => b.push(+x.dataset.g)); }); t.closeSheet(); return {b, line: t.tcLine().replace(/<[^>]*>/g, ""), page: document.querySelector("#view").innerText}; });
    check("the set's last week, locked: later weeks are offered", last.b.length && last.b.every(g => g >= 18) && !/GW17/.test(last.line) && !/0 weeks left|order: ,/.test(last.page), JSON.stringify({b: last.b, line: last.line})); check("the set's last week, locked: no errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "solver plans are legal"(){
    const CASES = [ // [squad, free transfers, bank (null: his own), settings]
      [0, 2, null, {H: 6}], [1, 0, null, {H: 3}], [0, 5, null, {H: 2, risk: "safe"}], [1, 1, null, {H: 1, hits: "off"}], [1, 3, null, {H: 3, hits: "one", decay: 0.8, ftv: 0}],
      [0, 1, null, {H: 4, chips: {wc: 18}}], [1, 0, null, {H: 3, chips: {fh: 18}}], [0, 3, null, {H: 3, chips: {fh: 17, bb: 18}}], [1, 5, null, {H: 4, chips: {wc: 17, tc: 19}, chips2: {bb: 20}}],
      [1, 2, null, {H: 2, chips: {tc: "auto", bb: "auto"}}], [0, 2, null, {H: 5, chips2: {wc: 20, tc: 21}}], [1, 2, null, {H: 3, start: 2, chips2: {bb: 21}}], [0, 2, null, {H: 4, start: 4}],
      [1, 1, 0, {H: 3, force: 5}], [0, 2, null, {H: 3, sellAll: 4}], [1, 2, null, {H: 4, defClub: 1, gkMax: 4.5, risk: "aggressive"}] ];
    const more = process.env.FULL ? Array.from({length: 40}, (_, k) => { const r = n => Math.floor(Math.random() * n), c = {}, c2 = {}, wk = [17, 18, 19]; ["wc", "fh", "bb", "tc"].forEach(x => { if (wk.length && r(3) === 0) c[x] = r(4) ? wk.splice(r(wk.length), 1)[0] : "auto"; if (r(7) === 0) c2[x] = 20 + r(3); }); const s2 = Object.entries(c2), seen = {}; s2.forEach(([x, g]) => { if (seen[g]) delete c2[x]; seen[g] = 1; });
      return [k % 2, r(6), r(3) ? null : 0, {H: 1 + r(6), hits: ["on", "one", "off"][r(3)], risk: ["safe", "balanced", "aggressive"][r(3)], chips: c, chips2: c2, start: r(3) ? 0 : r(5), force: r(4) ? 0 : r(6), decay: [1, 0.9, 0.8][r(3)], ftv: r(3)}]; }) : [];
    const pages = [await open(0, {chips: ALL}), await open(1, {chips: ALL})]; let slow = 0;
    for (const [k, [team, ft, bank, o]] of CASES.concat(more).entries()){ const pg = pages[team], label = `squad ${team + 1}, ${ft} free, ${JSON.stringify(o)}`;
      const r = await pg.evaluate(async ([ft, bank, o, bank0, src]) => { const t = __t, S = t.state.squad, R = t.blankPlan("test"), P = t.P; S.ft = ft; S.bank = bank == null ? bank0 : bank; const s = o.start || 0;
        Object.assign(R, {hits: "on", risk: "balanced"}, o, {chips: {...R.chips, ...(o.chips || {})}, chips2: o.chips2 || {}});
        const cheap = t.D.players.filter(p => p.price <= 4.6 && !S.ids.includes(p.id)), used = {}; let n = o.force || 0; const need = {};
        S.ids.forEach(id => { need[P[id].pos] = (need[P[id].pos] || 0) + 1; }); for (const p of cheap){ if (!n) break; const c = S.ids.filter(x => P[x].t === p.t).length + (used[p.t] || 0); if (c >= 3 || need[p.pos] < 1) continue; need[p.pos]--; used[p.t] = (used[p.t] || 0) + 1; R.buy.push({id: p.id, gw: 17 + s}); n--; }
        if (o.sellAll) S.ids.filter(id => P[id].pos === 3).slice(0, o.sellAll).forEach(id => R.sell.push({id, gw: 17 + s}));
        const at = t.startPoint(s, R), t0 = Date.now(); let res; try { res = await t.solveExact(at.squad, at.bank, at.ft, {rules: R, start: s}); } catch(e){ return {err: e.message, why: e.why, ms: Date.now() - t0}; }
        const f = eval(src), bad = f(res, R); if (res.alt) bad.push(...f(res.alt, R).map(x => "other plan " + x)); if (R.sell.some(x => res.steps[0].squad.some(p => p.id === x.id)) || R.buy.some(x => !res.steps[0].squad.some(p => p.id === x.id))) if (res.steps[0].chip !== "fh") bad.push("a rule wasn't kept");
        ["chips", "chips2"].forEach(set => Object.entries(R[set]).forEach(([c, g]) => { if (+g >= 17 + s && +g < 17 + s + res.H && res.steps[+g - 17 - s].chip !== c) bad.push(`${c} not played in GW${g}`); }));
        res.steps.forEach(st => { const g = 17 + st.t, w = R.chips[st.chip], w2 = R.chips2[st.chip]; if (st.chip && !(+w === g || +w2 === g || (w === "auto" && g <= 19))) bad.push(`${st.chip} played in GW${g} without being asked`); });
        return {bad, ms: Date.now() - t0, limit: res.limit, buys: res.steps.map(x => x.buys.length).join(), obj: res.objective, skip: (res.skipped || []).length}; }, [ft, bank, o, SQUADS[team].bank, legal]);
      if (process.env.FULL) console.log(`  ${label}: ${r.err ? r.err + " " + (r.why || "") : r.buys + (r.limit ? " LIMIT" : "")} ${r.ms} ms`);
      if (k >= CASES.length && r.err === "INFEASIBLE") continue; slow += r.limit ? 1 : 0; check(label, !r.err && !r.bad.length, r.err || r.bad.slice(0, 3).join("; ")); }
    if (slow) console.log(`  (${slow} hit the time limit: a busy machine)`); for (const p of pages){ check("no page errors", !p.errs.length, p.errs.join()); await p.context().close(); }
  },
  async "the solver's answers"(){
    // the background worker, the same search on the page, and the longer first model solved by HiGHS itself: all must be worth the same
    const QUICK = [{H: 4, ft: 2}, {H: 3, ft: 0}, {H: 5, risk: "aggressive", ft: 1, start: 1}, {H: 4, ft: 2, hits: "off", defClub: 1, gkMax: 4.5}, {H: 3, ft: 2, chips: {fh: 18}}, {H: 3, ft: 2, chips: {tc: 19}, sell: 1, lock: 2}];
    const MORE = [{H: 6}, {H: 5, ft: 1}, {H: 2, ft: 5}, {H: 1, ft: 3}, {H: 6, start: 1, ft: 3}, {H: 6, start: 3, ft: 2}, {H: 5, risk: "safe", ft: 2}, {H: 6, hits: "off", ft: 1}, {H: 6, hits: "one", ft: 1}, {H: 5, decay: 0.8, ftv: 3, ft: 2}, {H: 5, decay: 1, ftv: 0, ft: 2}, {H: 4, ft: 3, chips: {wc: 17}},
      {H: 4, ft: 2, chips: {wc: 18}}, {H: 4, ft: 2, chips: {bb: 18}}, {H: 4, ft: 2, chips: {bb: "auto"}}, {H: 4, ft: 2, chips: {tc: "auto", bb: "auto"}}, {H: 3, ft: 2, chips: {wc: "auto"}}, {H: 3, ft: 2, chips: {fh: "auto"}}, {H: 4, ft: 1, exclude: true}, {H: 5, chips2: {wc: 20, tc: 21}, ft: 2}];
    const REF = fs.readFileSync(path.join(FX, "reference-model.js"), "utf8"), pages = [await open(0, {chips: ALL}), await open(1, {chips: ALL})];
    const list = process.env.FULL ? [0, 1].flatMap(t => QUICK.concat(MORE).map(o => [t, o])) : QUICK.map((o, k) => [k % 2, o]).concat([[1, {H: 4, ft: 1, exclude: true}]]);
    let same = 0, n = 0; const ms = [0, 0, 0];
    for (const [team, o] of list){ const pg = pages[team];
      const r = await pg.evaluate(async ([o, REF, full]) => { const t = __t, S = t.state.squad, R = Object.assign(t.blankPlan("t"), {hits: "on", risk: "balanced"}, o); S.ft = o.ft == null ? 4 : o.ft; R.chips = {...t.blankPlan("t").chips, ...(o.chips || {})}; R.chips2 = o.chips2 || {};
        if (o.lock) R.lock = S.ids.slice(0, o.lock); if (o.sell) R.sell = [{id: S.ids[12], gw: 18}]; const s = o.start || 0, at = t.startPoint(s, R);
        const stop = t.record(); try { await t.solveExact(at.squad, at.bank, at.ft, {rules: R, start: s, noRoll: true, exclude: o.exclude ? [{buys: []}] : []}); } catch(e){ stop(); return {err: e.message}; }
        const job = stop()[0], w1 = r => Object.keys(r.Columns).filter(k => /^s_\d+_0$/.test(k) && r.Columns[k].Primal > 0.5).map(k => r.ids[+k.split("_")[1]]).filter(id => !S.ids.includes(id)).sort().join();
        const here = t.solveData(await t.newHighs(), job.d, {time: 60, gap: 0.05, rel: 0.005}), ref = new Function(REF + "; return buildLP;")(), {lp, P} = ref(Object.assign({}, job.d, {epAt: (p, i) => p.e[i], capAt: (p, i) => p.c[i]}));
        const t0 = performance.now(), h = (await t.newHighs()).solve(lp, {time_limit: full ? 60 : 20, mip_rel_gap: 0.0002}), old = {Columns: h.Columns, ids: P.map(p => p.id)};
        return {a: job.r.ObjectiveValue, b: here.ObjectiveValue, c: h.ObjectiveValue, w: [job.r, here, old].map(w1), st: h.Status, worker: t.workers, ref: Math.round(performance.now() - t0)}; }, [o, REF, !!process.env.FULL]);
      const label = `squad ${team + 1}, ${JSON.stringify(o)}`; if (process.env.FULL) console.log(`  ${label}: ${r.err || [r.a, r.b, r.c].map(x => x.toFixed(3)).join(" ")} ${r.err ? "" : r.w[0] === r.w[2] ? "same moves" : r.w.join(" / ")} ${r.st === "Optimal" ? "" : r.st}`);
      check(`${label}: worker and page agree`, !r.err && r.worker && Math.abs(r.a - r.b) < 1e-6 && r.w[0] === r.w[1], JSON.stringify(r)); if (r.err) continue;
      if (r.st !== "Optimal"){ console.log(`  (${label}: the yardstick ran out of time)`); continue; }
      n++; if (r.w[0] === r.w[2]) same++; check(`${label}: worth the same as the longer model`, Math.abs(r.a - r.c) < 0.06, JSON.stringify(r)); }
    check("week-one moves match the longer model’s, bar near ties", same >= n - (process.env.FULL ? 6 : 1), `${same} of ${n}`);
    for (const pg of pages){ check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close(); }
  },
  async "solving in the background"(){
    const pg = await open(1, {ft: 4, chips: ALL}), wait = (f, a) => pg.waitForFunction(f, a, {timeout: 90000});
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 6; __t.saveRules(); __t.render(); let last = performance.now(); window.__gap = 0; setInterval(() => { const n = performance.now(); __gap = Math.max(__gap, n - last); last = n; }, 10); __t.runSolve(); });
    await wait(() => __t.jobs > 0); const s = await pg.evaluate(() => { const b = document.querySelector("[data-solvestop]"), solves = () => document.querySelectorAll("#view [data-solve]").length, ok = !!b && !solves(); b.click(); return [ok, __t.jobs, !__t.state.solving, solves() === 1 && !document.querySelector("#askrow [data-solve]").disabled].join(); });
    await pg.waitForTimeout(400); check("while it solves the only button is Stop, and it ends the solve at once", s.startsWith("true") && s.endsWith("true,true") && await pg.evaluate(() => __t.jobs === 0), s);
    await pg.evaluate(() => { __gap = 0; __t.runSolve(); }); await wait(() => __t.jobs > 0); await pg.evaluate(() => { __t.setRule("ban", __t.D.players.filter(p => !__t.state.squad.ids.includes(p.id)).sort((a, b) => b.ep6 - a.ep6)[0].id); __t.render(); });
    await solved(pg); const c = await pg.evaluate(() => [__t.state.exact, /changed while/.test(__t.state.planNote), __t.jobs].join()); check("changing a rule stops the solve and says so", c === ",true,0", c);
    await pg.evaluate(() => { __gap = 0; __t.runSolve(); }); await solved(pg); const g = await pg.evaluate(() => Math.round(__gap)); check("the page never freezes for long while it solves", g < 400, g + " ms");
    const sure = async () => { await wait(() => __t.state.sure && __t.state.sure.done); return pg.evaluate(() => JSON.stringify([__t.state.sure.n, Object.entries(__t.state.sure.counts).sort()])); };
    const a = await sure(), b = await pg.evaluate(() => { __t.startSure(); }).then(sure); check("How sure gives the same answer for the same plan", a === b && a.startsWith("[8"), a + " / " + b);
    await pg.evaluate(() => { __t.startSure(); }); await wait(() => __t.jobs > 0); await pg.evaluate(() => { __t.R.lock.push(__t.state.squad.ids[0]); __t.saveRules(); }); await pg.waitForTimeout(500); check("How sure stops when the plan goes", await pg.evaluate(() => __t.jobs === 0));
    // a browser that won't start workers: the page solves it instead
    const f = await pg.evaluate(async () => { const t = __t, W = window.Worker, s = t.startPoint(0), go = async () => (await t.solveExact(s.squad, s.bank, s.ft, {rules: Object.assign(t.blankPlan("t"), {H: 2})})).objective; const x = await go(); t.workersOff(true); const y = await go(); t.workersOff(false); return [Math.abs(x - y) < 1e-6, W === window.Worker].join(); }); check("the same plan without workers", f === "true,true", f);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    const p2 = await open(1, {ft: 4}); await p2.evaluate(() => { window.Worker = class { constructor(){ const w = this; setTimeout(() => w.onerror && w.onerror({}), 20); } postMessage(){} terminate(){} }; __t.R.H = 2; __t.saveRules(); __t.runSolve(); }); await solved(p2);
    check("workers blocked by the browser: it falls back by itself", await p2.evaluate(() => !!__t.state.exact && !__t.workers)); await p2.context().close();
    const p3 = await open(1, {ft: 4}); await squadTab(p3); await p3.context().route("**/vendor/**", r => r.abort()); await p3.evaluate(() => { __t.runSolve(); }); await solved(p3); const e = await p3.innerText(".solvefail"); await p3.context().unroute("**/vendor/**"); await p3.context().route("**/vendor/**", r => r.fulfill({body: fs.readFileSync(path.join(SITE, new URL(r.request().url()).pathname))}));
    await p3.evaluate(() => { __t.R.H = 2; }); await p3.click(".solvefail [data-solvefrom]"); await solved(p3); check("no connection: it says so, and Try again works", /Couldn’t download the solver/.test(e) && await p3.evaluate(() => !!__t.state.exact), e.slice(0, 80)); await p3.context().close();
  },
  async "the plan card"(){
    const pg = await open(1, {ft: 4}), text = q => pg.$eval(q, e => e.innerText.replace(/\s+/g, " ")).catch(() => ""), tap = q => pg.evaluate(q => document.querySelector(q).click(), q);
    await pg.evaluate(() => { location.hash = "#squad"; }); await pg.waitForSelector(".askrow"); check("What should I do? is above the pitch", /What should I do in GW17\?.*over \d+ weeks/.test(await text(".askrow")) && await pg.evaluate(() => document.querySelector(".askrow").compareDocumentPosition(document.querySelector(".pitch")) === 4));
    await pg.evaluate(() => { __t.R.H = 6; __t.saveRules(); __t.render(); }); await tap(".askrow [data-solve]"); await solved(pg);
    const r = await pg.evaluate(() => { const x = __t.state.exact, s0 = x.steps[0]; return {cap: s0.cap.n, buys: s0.buys.map(p => p.n), later: x.steps.slice(1).flatMap(s => s.buys).length, sold: s0.buys.filter(p => x.steps.slice(1).some(s => s.sells.includes(p))).length}; });
    await pg.evaluate(() => document.querySelectorAll(".w1card details").forEach(d => { d.open = true; }));
    const card = await text(".w1card"), row = await text(".askrow"); check("this squad gives a plan with moves now and later", r.buys.length > 0 && r.later > 0, JSON.stringify(r));
    check("the card and the line above the pitch name the captain and the buys", card.includes(`Captain ${r.cap} (`) && row.includes(`Captain ${r.cap}`) && r.buys.every(n => row.includes(n) && card.includes("About " + n)), row);
    check("gameweeks under the bars, and a short stay is explained", /GW17/.test(await text(".dbars")) && (card.match(/-week move: sold/g) || []).length === r.sold, card);
    check("plain words: no rolling, no fragile, and the gains are called optimistic", !/rolling|fragile|against waiting/.test(await text(".w1card") + await text(".plancard")) && /Treat these gains as optimistic/.test(card));
    check("focus moves to the answer, and it’s announced", await pg.waitForFunction(() => document.activeElement.matches(".plc[aria-pressed=true]") && /Plan ready/.test(document.querySelector("#announce").textContent), null, {timeout: 3000}).then(() => true, () => false));
    await tap("[data-planapply=week]"); check("this week alone goes on the pitch and the card stays", await pg.evaluate(n => __t.draftMoves().length === n && !!__t.state.exact, r.buys.length) && /GW17 is in Draft/.test(await text(".w1card")));
    await tap('[data-planapply="1"]'); const st = await pg.evaluate(() => [document.querySelector(".w1card [data-pitchsrc=draft]") !== null, __t.state.pitchGw].join());
    check("then the whole plan, and the way to change it yourself", st === "true,0" && await pg.evaluate(n => __t.draftMoves().length === n, r.buys.length + r.later), st);
    await tap(".w1card [data-pitchsrc=draft]"); check("your draft shows the moves, with one neutral label", /From the plan/.test(await text(".moves")) && !/Save the transfer|Marginal/i.test(await text(".moves")), await text(".moves"));
    const w = await pg.evaluate(() => { const t = __t, S = t.state.squad.ids, out = t.D.players.filter(p => p.pos === 4 && !S.includes(p.id)).sort((a, b) => b.ep6 - a.ep6), c = out[0], o = out[out.length - 1]; return [t.moveDecision(o, c, 0).w, t.moveDecision(o, c, 2).w, t.moveDecision(c, c, 2).w].join(); });
    check("one set of words, and never now for a later week", w === "Worth doing,Worth doing in GW19,No gain on its own", w);
    await tap("[data-alts]"); await pg.waitForFunction(() => __t.state.alts, null, {timeout: 90000}); check("Other plans pairs each sale with its buy", await pg.evaluate(() => __t.state.alts.length === 2 && document.querySelectorAll(".draft .wkmv").length === __t.state.alts.reduce((a, x) => a + x.res.steps[0].buys.length, 0)));
    const id = await pg.evaluate(() => __t.state.exact.steps[0].sells[0].id), see = () => pg.evaluate(id => [!!__t.planSaleNote(__t.D.players.find(p => p.id === id)), /See the plan/.test(__t.planSaleNote(__t.D.players.find(p => p.id === id)))].join(), id), s1 = await see(); await pg.evaluate(() => { __t.state.exact = null; }); const s2 = await see();
    check("no See the plan link once the plan isn’t loaded", s1 === "true,true" && s2 === "true,false", s1 + " " + s2);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "three plans"(){
    const pg = await open(1, {ft: 3}), tap = q => pg.evaluate(q => document.querySelector(q).click(), q), text = q => pg.$eval(q, e => e.innerText.replace(/\s+/g, " ")).catch(() => "");
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 3; __t.saveRules(); __t.runSolve(); }); await solved(pg);
    const all = () => pg.waitForFunction(() => !__t.state.solving && !__t.state.profBusy, null, {timeout: 90000}); await all();
    // points are the real projections for every plan, whatever it leans towards; Balanced can't be beaten on them (beyond the solver's own small rules)
    const r = await pg.evaluate(src => { const t = __t, set = t.profSet(), real = x => x.steps.reduce((a, st) => a + [...st.xi].reduce((s, p) => s + t.EPW(p, st.t) * (p === st.cap ? 2 : 1), 0) - 4 * st.hits, 0);
      return Object.fromEntries(["safe", "balanced", "aggressive"].map(k => [k, {tot: t.planTotal(set[k]), real: real(set[k]), swing: t.planSwing(set[k]), bad: eval(src)(set[k], {}), risk: set[k].risk || "balanced"}])); }, legal);
    check("all three plans are made and legal", ["safe", "balanced", "aggressive"].every(k => r[k] && !r[k].bad.length && r[k].risk === k), JSON.stringify(r));
    check("every plan is shown in real projected points", ["safe", "balanced", "aggressive"].every(k => Math.abs(r[k].tot - r[k].real) < 0.01), JSON.stringify(r));
    check("Safe swings least and Aggressive most", r.safe.swing <= r.balanced.swing + 0.05 && r.balanced.swing <= r.aggressive.swing + 0.05, JSON.stringify(r));
    check("Balanced isn’t beaten on points", r.balanced.tot >= Math.max(r.safe.tot, r.aggressive.tot) - 2, JSON.stringify(r));
    // picking one shows it at once, without another solve; the draft isn't touched; a rule change drops all three
    await tap("[data-risk=aggressive]"); const p = await pg.evaluate(() => [__t.state.exact === __t.profSet().aggressive, !!__t.state.solving, __t.draftMoves().length, __t.R.risk, document.querySelector(".plc[aria-pressed=true]").dataset.risk].join());
    check("tapping a card shows that plan straight away", p === "true,false,0,aggressive,aggressive", p);
    await tap("[data-risk=safe]"); await tap("[data-planapply]"); const lu = await pg.evaluate(() => { const t = __t, x = t.state.exact; return x.steps.filter(s => s.t < t.GWS.length && s.chip !== "fh").every(s => { const m = (t.state.pitchSrc = "draft", t.weekModel(s.t)); return m.cap === s.cap && s.xi.every(p => m.xi.includes(p)); }); });
    check("a plan’s own captain and line-up go into the draft with it", lu);
    await pg.evaluate(() => { __t.state.pitchSrc = "plan"; const id = __t.state.exact.steps[0].xi[0].id; __t.setRule("lock", id); __t.saveRules(); __t.render(); }); const d = await pg.evaluate(() => [__t.state.exact, ...["safe", "balanced", "aggressive"].map(k => __t.profRes(k))].filter(Boolean).length);
    check("a new rule drops all three plans", d === 0, d); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "plans and drafts keep apart"(){
    const pg = await open(1, {ft: 3}), tap = q => pg.evaluate(q => document.querySelector(q).click(), q), ready = () => pg.waitForFunction(() => !__t.state.solving && !__t.state.profBusy, null, {timeout: 90000});
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 2; __t.saveRules(); __t.runSolve(); }); await solved(pg);
    // a card that isn't ready: the plan on show stays, and the new one opens by itself; changing your mind cancels that
    const w = await pg.evaluate(() => { const t = __t, was = t.state.exact; t.pickProfile("aggressive"); return [t.state.exact === was, t.R.risk || "balanced", t.state.wantProf, !!t.state.solving].join(); }); check("a plan you’re waiting for doesn’t clear the one on show", w === "true,balanced,aggressive,false", w);
    await pg.waitForFunction(() => __t.R.risk === "aggressive" && __t.state.exact, null, {timeout: 60000}); await ready(); check("it opens when it’s ready, with all three kept", await pg.evaluate(() => ["safe", "balanced", "aggressive"].every(k => __t.profRes(k))));
    const back = await pg.evaluate(() => { const t = __t; delete t.profSet().safe; t.pickProfile("safe"); t.pickProfile("aggressive"); return [t.state.wantProf, t.R.risk].join(); }); check("going back to the current plan cancels the wait", back === ",aggressive", back); await ready(); check("and nothing switches later", await pg.evaluate(() => __t.R.risk === "aggressive"));
    // a plan that only changes the captain can be used, stays in its own draft, and survives a reload
    const cap = await pg.evaluate(() => { const t = __t, x = t.state.exact, st = x.steps[0], other = st.xi.filter(p => p !== st.cap && p !== t.lineupFor(st.squad, 0).cap)[0]; t.applyPlanToDraft(x); st.cap = other; const before = t.planOnPitch(x); t.applyPlanToDraft(x); t.render(); return {before, after: t.planOnPitch(x), id: other.id, shown: t.weekModel(0).cap.id, lu: Object.keys(t.R.lu)}; });
    check("a captain-only change isn’t “in your draft” until you use it", !cap.before && cap.after && cap.shown === cap.id, JSON.stringify(cap));
    const b = await pg.evaluate(() => { const t = __t; t.newPlan(false); const n = Object.keys(t.R.lu || {}).length; t.switchPlan(0); return n; }); check("a new draft has no line-ups from the old one", b === 0, b);
    await ready(); check("coming back to a draft keeps its plans going", await pg.evaluate(() => !!__t.state.exact && ["safe", "balanced", "aggressive"].every(k => __t.profRes(k))));
    await pg.reload(); await pg.waitForFunction(() => window.__t && __t.D); await squadTab(pg); check("the captain is still there after a reload", await pg.evaluate(id => { __t.state.pitchSrc = "draft"; return __t.weekModel(0).cap.id === id; }, cap.id));
    await pg.context().close();
    // a chip week the solver chose stays the solver's choice after the plan is used
    const p2 = await open(1, {ft: 2, chips: {wildcard: false, freehit: false, bboost: false, "3xc": true}}); await squadTab(p2); await p2.evaluate(() => { const t = __t; t.R.H = 2; t.setChip("tc", "auto"); t.saveRules(); t.runSolve(); }); await solved(p2); await p2.waitForFunction(() => !__t.state.profBusy, null, {timeout: 90000});
    const c = await p2.evaluate(() => { const t = __t, x = t.state.exact, g = x.steps.filter(s => s.chip === "tc").map(s => t.GWS[s.t])[0]; t.putPlanOnPitch(); const n = ["safe", "balanced", "aggressive"].filter(k => t.profRes(k)).length, was = t.R.chips.tc; t.dropPlanChips(); const auto = t.R.chips.tc; t.setChip("tc", 18); return {g, was, n, auto, own: t.R.chips.tc, kept: (t.dropPlanChips(), t.R.chips.tc)}; });
    check("the chip goes in the draft, the other plans stay, and only your own week is fixed", c.g && c.was === c.g && c.n === 3 && c.auto === "auto" && c.own === 18 && c.kept === 18, JSON.stringify(c)); check("no page errors", !p2.errs.length, p2.errs.join()); await p2.context().close();
  },
  async "controls on the planner work when tapped"(){
    const pg = await open(1, {ft: 2, chips: {wildcard: true, freehit: false, bboost: false, "3xc": false}}), ready = () => pg.waitForFunction(() => !__t.state.solving && !__t.state.profBusy && __t.state.exact, null, {timeout: 90000}), tap = q => pg.evaluate(q => document.querySelector(q).click(), q);
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 2; __t.saveRules(); __t.openRules(); }); await pg.waitForSelector("#sheet[open] [data-solve]");
    await pg.locator("#sheet [data-solve]").click(); await pg.waitForTimeout(600); check("Solve in the Rules sheet closes it", !(await pg.evaluate(() => document.querySelector("#sheet").open))); await ready(); await pg.waitForSelector(".plc[aria-pressed=true]"); check("and the plan shows", await pg.evaluate(() => !!document.querySelector(".w1card")));
    // the season-table slider: the page follows it even while it has the focus
    await tap('[data-planv="table"]'); await pg.locator("#profr").focus(); await pg.keyboard.press("ArrowRight"); await pg.waitForTimeout(200);
    const sl = await pg.evaluate(() => [__t.state.exact.risk, document.querySelector("#askrow").textContent.includes("Aggressive"), document.activeElement.id].join()); check("the slider changes the plan on the page and keeps the focus", sl === "aggressive,true,profr", sl);
    // What if, someone else: the pitch fills in when the case is done
    await tap('[data-planv="if"]'); await pg.waitForFunction(() => __t.whatIf().paths.every(p => p.steps || p.err), null, {timeout: 90000}); await pg.locator("#wiadd").focus(); await pg.selectOption("#wiadd", {index: 3});
    await pg.waitForFunction(() => __t.whatIf().paths.every(p => p.steps || p.err), null, {timeout: 60000}); await pg.waitForTimeout(200); check("a case you add shows on the pitch when it’s done", await pg.evaluate(() => !document.querySelector("#view").textContent.includes("Working it out")));
    // keep a player from the plan's pitch
    await tap('[data-planv="plans"]'); const id = await pg.evaluate(() => { const b = document.querySelector("[data-planp]"); b.click(); return +b.dataset.planp; }); await pg.waitForSelector("#sheet[open] [data-plankeep]"); await pg.locator("#sheet [data-plankeep]").click(); await pg.waitForTimeout(300);
    check("the Keep switch keeps him and solves again", await pg.evaluate(id => __t.R.lock.includes(id) && !document.querySelector("#sheet").open, id)); await ready();
    // a chip the plan used this week stays put when you then plan from next week
    const c = await pg.evaluate(() => { const t = __t; t.R.chips.wc = t.GWS[0]; t.R.planChips = {wc: t.GWS[0]}; const a = [t.chipAsk("wc", t.R, 0), t.chipAsk("wc", t.R, 1), JSON.stringify(t.solveChips(t.R, 1, 3))]; t.dropPlanChips(t.R, 1); a.push(t.R.chips.wc); t.dropPlanChips(t.R, 0); a.push(t.R.chips.wc); return a.join("|"); }); check("a chip already used isn’t offered again to a later plan", /^auto\|(\d+)\|\{\}\|\1\|auto$/.test(c), c);
    const e = await pg.evaluate(() => { const t = __t, x = t.state.exact; if (!x.alt) return "none"; const a = Object.assign({}, x, {risk: "balanced"}), b = Object.assign({}, x.alt, {risk: "balanced", alt: a, picked: "user"}); return Math.abs(t.edgeOf(a) - t.edgeOf(b)); }); check("the edge is the same whichever plan is on show", e === "none" || e < 1e-6, e);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "the average team and the week boxes"(){
    const pg = await open(0, {ft: 1}); await squadTab(pg);
    const r = await pg.evaluate(() => { const t = __t, avg = t.GWS.map((_, i) => t.avgScore(i)), m = t.weekModel(0), w = t.weekStats(m), eo = t.fieldEO(0), sum = Object.values(eo).reduce((a, x) => a + x, 0);
      // by hand: your points, and the points your team and the average team don't share
      const mine = m.xi.reduce((s, p) => s + t.EPW(p, 0) * (p === m.cap ? 2 : 1), 0), own = new Map(m.xi.map(p => [p.id, p === m.cap ? 2 : 1]));
      const v = t.D.players.reduce((s, p) => s + ((own.get(p.id) || 0) - (eo[p.id] || 0)) ** 2 * t.ptsVar(p, t.EPW(p, 0)), 0);
      return {avg, sum, net: w.net, mine, sd: w.dsd, byHand: 1.07 * Math.sqrt(v), gap: w.gap, o: [w.over(40), w.over(60), w.over(80)], beat: w.beat, boxes: document.querySelectorAll(".wkb").length}; });
    check("the average team scores 35 to 75 each week, from about 10 to 13 players’ worth of points", r.avg.every(x => x > 35 && x < 75) && r.sum > 9 && r.sum < 13.5, JSON.stringify(r));
    check("your points are your XI plus the captain again", Math.abs(r.net - r.mine) < 0.01, `${r.net} ${r.mine}`); check("the swing against the average team matches a sum by hand", Math.abs(r.sd - r.byHand) < 0.01, `${r.sd} ${r.byHand}`);
    check("the gap is your points minus theirs", Math.abs(r.gap - (r.net - r.avg[0])) < 0.01); check("chances fall as the score rises, and stay between 0 and 1", r.o[0] > r.o[1] && r.o[1] > r.o[2] && r.o[2] >= 0 && r.o[0] <= 1 && r.beat > 0 && r.beat < 1, JSON.stringify(r.o));
    const c = await pg.evaluate(() => { const s = document.querySelector("svg.crv"), b = s.getBoundingClientRect(); s.dispatchEvent(new PointerEvent("pointermove", {bubbles: true, clientX: b.x + b.width * 0.5, clientY: b.y + 10, pointerType: "mouse"})); return document.querySelector(".crvsay").innerText; });
    check("sliding along the curve gives the chance of a score", /\d+%/.test(c), c); check("six week boxes", r.boxes === 6, r.boxes); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "what if and the season table"(){
    const pg = await open(1, {ft: 3}), tap = q => pg.evaluate(q => document.querySelector(q).click(), q);
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 3; __t.saveRules(); __t.runSolve(); }); await solved(pg); await tap("[data-planv=if]");
    await pg.waitForFunction(() => { const w = __t.whatIf(); return w && w.paths.length === 3 && w.paths.every(p => p.steps || p.err); }, null, {timeout: 90000});
    const r = await pg.evaluate(src => { const t = __t, ex = t.state.exact, base = ex.steps.slice(1).reduce((a, s) => a + s.pts - 4 * s.hits, 0); return t.whatIf().paths.map((p, k) => { if (!p.steps) return {err: p.err || "none"}; t.state.planView = "if"; t.whatIf().sel = k; const m = t.weekModel(1), eo = t.fieldEO(1, m.out);
        return {n: t.P[p.id].n, d: t.worth(p.steps) - t.worth(ex.steps.slice(1)), cap: p.steps.some(s => s.cap.id === p.id), size: p.steps.every(s => s.squad.length === 15 && s.xi.length === 11), out: m.out === p.id && t.weekModel(5).out === p.id && !t.weekModel(5).xi.some(q => q.id === p.id) && !eo[p.id], pts: p.steps.every(s => Math.abs(s.pts - s.xi.reduce((a, q) => a + (q.id === p.id ? 0 : t.EPW(q, s.t) * (q === s.cap ? 2 : 1)), 0)) < 0.01)}; }); }, legal);
    check("losing a key player never adds points", r.every(x => !x.err && x.d < 0.06), JSON.stringify(r)); check("he’s never captain, his points count for nobody (your team or the average one), and every squad is whole", r.every(x => !x.cap && x.size && x.pts && x.out), JSON.stringify(r));
    const before = await pg.evaluate(() => JSON.stringify([__t.R.moves, __t.state.squad.ids])); await tap('[data-wipath="0"]'); check("looking at a what-if changes nothing you’ve saved", before === await pg.evaluate(() => JSON.stringify([__t.R.moves, __t.state.squad.ids])) && /What if|If /.test(await pg.innerText(".srcrow")));
    await tap("[data-planv=table]"); const s = await pg.evaluate(() => { const t = __t, rows = [...document.querySelectorAll(".ssn tbody tr")], x = t.state.exact; return {n: rows.length, want: new Set(x.steps.flatMap(s => s.squad.map(p => p.id))).size, caps: document.querySelectorAll(".ssn td.c").length, tot: [...document.querySelectorAll(".ssn tfoot tr:first-child td")].slice(0, 3).map(e => +e.innerText), real: x.steps.map(s => s.pts - 4 * s.hits)}; });
    check("the table lists everyone the plan ever holds", s.n >= s.want, JSON.stringify(s)); check("its totals are the plan’s", s.tot.every((v, i) => Math.abs(v - s.real[i]) < 0.051), JSON.stringify(s)); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "looks of the pitch"(){
    const pg = await open(0, {ft: 1}); await squadTab(pg); const out = [];
    for (const w of [320, 390]) for (const line of ["fx", "next", "ch", "own", "min"]) for (const shape of ["shirt", "tile"]){ await pg.setViewportSize({width: w, height: 800});
      const r = await pg.evaluate(([l, s]) => { __t.setLook("line", l); __t.setLook("shape", s); __t.render(); const box = document.querySelector(".pitch").getBoundingClientRect(); return {n: document.querySelectorAll(".pitch .pp2").length, wide: document.documentElement.scrollWidth, out: [...document.querySelectorAll(".pitch .pp2")].filter(e => { const b = e.getBoundingClientRect(); return b.left < box.left - 1 || b.right > box.right + 1; }).length}; }, [line, shape]);
      if (r.n !== 15 || r.wide > w || r.out) out.push([w, line, shape, JSON.stringify(r)].join(" ")); }
    check("15 players, inside the pitch, no sideways scrolling", !out.length, out.join("; "));
    await pg.evaluate(() => localStorage.setItem("fpllab.look.v1", '{"line":"nonsense","ground":7,"shape":"tile"}')); await pg.reload(); await pg.waitForFunction(() => window.__t && __t.D); await squadTab(pg); check("a spoilt setting falls back", await pg.evaluate(() => document.querySelectorAll(".pitch.night .ptile").length === 15)); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "when time runs out"(){
    const pg = await open(0, {ft: 2});
    const run = f => pg.evaluate(async ([src, legalSrc]) => { const t = __t, off = t.timeouts(new Function("h", "lp", "o", "k", src)); let n = 0; const wrap = off; try { const s = t.startPoint(0), r = await t.solveExact(s.squad, s.bank, s.ft, {rules: Object.assign(t.blankPlan("t"), {H: 2})}); return {out: !!r.outOfTime, rough: !!r.rough, buys: r.steps[0].buys.length, bad: eval(legalSrc)(r, {}), skip: (r.skipped || []).length}; } catch(e){ return {err: e.message}; } finally { off(); } }, [f, legal]);
    const EMPTY = `return {Status: "Time limit reached", ObjectiveValue: Infinity, Columns: {}, Rows: []};`, HALF = `const r = h.solve(lp, o); return Object.assign({}, r, {Status: "Time limit reached", ObjectiveValue: NAN, Columns: Object.fromEntries(Object.entries(r.Columns).map(([a, b]) => [a, Object.assign({}, b, {Primal: b.Primal * 0.4})]))});`.replace("NAN", "r.ObjectiveValue");
    const save = `window.__k = (window.__k || 0) + 1; const first = window.__k === 1;`;
    const a = await run(EMPTY); check("nothing found at all: an error, never an empty plan", a.err === "TIMEOUT", JSON.stringify(a)); const h = await run(HALF); check("a half-finished answer isn't shown as a plan", h.err === "TIMEOUT", JSON.stringify(h));
    await pg.evaluate(() => { window.__k = 0; }); const b = await run(`${save} if (first) return h.solve(lp, o); ${EMPTY}`); check("only the plan that waits was found: it's shown and marked", b.out && !b.buys && !b.bad.length, JSON.stringify(b));
    await pg.evaluate(() => { window.__k = 0; }); const c = await run(`${save} const r = h.solve(lp, o); if (first) return r; return Object.assign({}, r, {Status: "Time limit reached"});`); check("a plan cut short is marked rough and skips the small-move checks", c.rough && !c.skip && !c.bad.length, JSON.stringify(c));
    // How sure: two of eight re-runs finish
    const s = await pg.evaluate(async () => { const t = __t; t.R.H = 1; t.saveRules(); t.state.squad.ft = 5; t.runSolve(); while (t.state.solving || t.state.profBusy) await new Promise(r => setTimeout(r, 50)); if (t.state.exact.alt && !t.state.exact.steps[0].buys.length) t.state.exact = t.state.exact.alt; let k = 0; const off = t.timeouts((h, lp, o) => ++k <= 2 ? h.solve(lp, o) : {Status: "Time limit reached", ObjectiveValue: Infinity, Columns: {}});
      await t.startSure(); off(); t.render(); return {n: t.state.sure.n, tried: t.state.sure.tried, text: [...document.querySelectorAll("[data-surefor]")].map(x => x.innerText).join("|")}; });
    check("How sure counts only finished re-runs and gives no verdict on two", s.n === 2 && s.tried === 8 && (!s.text || (/only 2 of 8/.test(s.text) && !/fragile|solid/.test(s.text))), JSON.stringify(s)); await pg.context().close();
  },
  async "rules that clash"(){
    const pg = await open(1, {ft: 1, bank: 0});
    const r = await pg.evaluate(async () => { const t = __t, S = t.state.squad, go = async R => { const s = t.startPoint(0); try { await t.solveExact(s.squad, s.bank, s.ft, {rules: Object.assign(t.blankPlan("t"), {H: 1}, R)}); return "fits"; } catch(e){ return `${e.message} ${e.why || ""}`; } };
      const dear = t.D.players.filter(p => p.pos === 4 && !S.ids.includes(p.id)).sort((a, b) => b.price - a.price)[0], o = S.ids[1], c = t.D.players.find(p => p.pos === t.P[o].pos && !S.ids.includes(p.id) && p.price < 4.6 && S.ids.filter(x => t.P[x].t === p.t).length < 3);
      return [await go({buy: [{id: dear.id, gw: 17}], lock: [...S.ids]}), await go({lock: [o], moves: [{gw: 17, out: o, in: c.id}]})]; });
    check("it names a rule to change", r[0] === "INFEASIBLE your “Buy by” rules" && r[1] === "INFEASIBLE your drafted moves", r.join(" | ")); await pg.context().close();
  },
  async "transfer out"(){
    const pg = await open(0, {bank: 0});
    const r = await pg.evaluate(async () => { const t = __t, S = t.state.squad, o = {bad: []}, wait = ms => new Promise(r => setTimeout(r, ms)), one = v => (Math.round(v * 10) / 10).toFixed(1);
      const tap = a => { const b = document.createElement("button"); Object.assign(b.dataset, a); document.body.append(b); b.click(); b.remove(); }, rows = () => [...document.querySelectorAll("#tqlist .row")];
      const cnt = {}; S.ids.forEach(id => { cnt[t.P[id].t] = (cnt[t.P[id].t] || 0) + 1; });
      for (const w of [0, 2]) for (const id of [S.ids.find(x => t.P[x].pos === 1), ...[2, 3, 4].map(k => S.ids.filter(x => t.P[x].pos === k).sort((a, b) => t.P[a].price - t.P[b].price)[0])]){
        t.state.pitchGw = w; t.render(); tap({draftoutsheet: id}); await wait(30); const p = t.P[id], say = m => o.bad.push(`GW${t.GWS[w]} ${p.n}: ${m}`), money = Math.round(10 * (t.sellPriceOf(p) + S.bank));
        while (document.querySelector("[data-tqmore]")) document.querySelector("[data-tqmore]").click();
        const got = rows().map(x => t.P[+x.dataset.draftin]), clubOk = c => (cnt[c.t] || 0) - (c.t === p.t ? 1 : 0) < 3;
        const want = t.D.players.filter(c => c.pos === p.pos && c.st !== "u" && !S.ids.includes(c.id) && Math.round(10 * c.price) <= money && clubOk(c));
        if (got.length !== want.length || want.some(c => !got.includes(c))) say(`${got.length} shown, ${want.length} affordable`);
        if (got.some((c, k) => k && Math.round(10 * (c.ep[w] || 0)) > Math.round(10 * (got[k - 1].ep[w] || 0)))) say("not in order of that week's points");
        if (rows()[0].querySelector(".metric").innerText.split(/\s/)[0] !== one(got[0].ep[w])) say("wrong points shown");
        const best = t.D.players.filter(c => c.pos === p.pos && c.st !== "u" && !S.ids.includes(c.id)).sort((a, b) => Math.round(10 * b.ep[w]) - Math.round(10 * a.ep[w]) || b.ep.slice(w, w + 6).reduce((x, y) => x + y, 0) - a.ep.slice(w, w + 6).reduce((x, y) => x + y, 0))[0];
        document.querySelector("#sheetBody .seg [data-tqwho=any]").click(); const not = x => !/in your squad/.test(x.innerText), r0 = rows().filter(not)[0], first = r0.innerText; if (!first.includes(best.n)) say(`any price starts with ${first.slice(0, 20)}, not ${best.n}`);
        if (Math.round(10 * best.price) > money){ o.dear = (o.dear || 0) + 1; if (r0.dataset.draftin || !first.includes(`£${((Math.round(10 * best.price) - money) / 10).toFixed(1)}m short`)) say("doesn't say how much short"); }
        rows().filter(x => x.dataset.draftin).forEach(x => { if (!want.includes(t.P[+x.dataset.draftin])) say("offers someone who can't be bought"); }); }
      document.querySelector("#sheetBody .seg [data-tqwho=can]").click(); const b = rows()[0], inn = +b.dataset.draftin; b.click(); await wait(300); o.made = t.draftMoves().length === 1 && t.draftMoves()[0].in === inn && t.draftMoves()[0].gw === t.GWS[2]; return o; });
    check("shows everyone you can afford, best that week first, and any price says how much short", !r.bad.length && r.dear > 0, JSON.stringify(r)); check("tapping one drafts the transfer in that week", r.made); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "transfer out with a draft"(){
    for (const [team, bank, ft] of [[0, 0.5, 1], [1, 1.2, 2]]){
      const pg = await open(team, {bank, ft});
      const r = await pg.evaluate(async () => { const t = __t, S = t.state.squad, P = t.P, bad = [], done = {}; let seed = 7; const rnd = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n, wait = ms => new Promise(r => setTimeout(r, ms));
        const tap = a => { const b = document.createElement("button"); Object.assign(b.dataset, a); document.body.append(b); b.click(); b.remove(); }, rows = () => [...document.querySelectorAll("#tqlist [data-draftin]")], note = () => (document.querySelector("#tqres .hitnote") || {}).innerText || "";
        const reset = () => { t.R.moves.splice(0); t.saveRules(); }, V = () => t.draftState().weeks.map(w => w.ids.slice().sort().join()).join("|"), seen = new Set();
        for (let n = 0; n < 60; n++){ if (n % 5 === 0) reset(); const w = rnd(3), ids = t.draftIdsAt(w), thisWeek = t.draftMoves().filter(m => m.gw === t.GWS[w]).map(m => m.in), id = thisWeek.length && rnd(10) > 2 ? thisWeek[rnd(thisWeek.length)] : ids[rnd(15)];
          t.state.pitchGw = w; t.render(); tap({draftoutsheet: id}); await wait(1); const l = rows(); if (!l.length) continue; const pickRow = l[rnd(3) ? rnd(Math.min(4, l.length)) : rnd(l.length)], inn = +pickRow.dataset.draftin;
          const was = t.draftMoves().map(m => ({...m})), hits0 = t.draftState().hits, week0 = t.draftState().weeks[w].hits, text = note(), rowText = pickRow.innerText, prior = was.filter(m => m.gw <= t.GWS[w]).length, say = m => bad.push(`${n}: ${P[id].n} to ${P[inn].n}, ${m} (${JSON.stringify(was)} now ${JSON.stringify(t.draftMoves())})`);
          pickRow.click(); await wait(1); const st = t.draftState(), wk = st.weeks[w], edits = was.some(m => m.gw === t.GWS[w] && (m.in === id || m.out === inn)); done[edits ? "edits" : "new"] = (done[edits ? "edits" : "new"] || 0) + 1;
          if (!wk.ids.includes(inn) || wk.ids.includes(id)) say("not swapped"); if (wk.bank < -0.05) say("over budget by " + -wk.bank); if (t.draftMoves().filter(m => m.gw <= t.GWS[w]).length < prior - (edits ? 1 : 0)) say("another move was lost");
          if (edits && t.draftMoves().filter(m => m.gw === t.GWS[w]).length > was.filter(m => m.gw === t.GWS[w]).length) say("used another transfer"); const extra = wk.hits - week0; if (extra > 0 !== /this costs/.test(text) && !/puts him back/.test(rowText)) say(`hits up ${extra}, note: ${text}`); }
        // the points shown are what the draft gains, even when he's already leaving later
        reset(); t.state.pitchGw = 1; const a = S.ids.find(x => P[x].pos === 3), cand = t.D.players.filter(c => c.pos === 3 && !S.ids.includes(c.id) && c.price <= P[a].price - 0.6 && S.ids.filter(x => P[x].t === c.t).length < 2).sort((x, y) => y.ep6 - x.ep6); t.draftChange(() => t.addDraftMove(a, cand[0].id));
        t.state.pitchGw = 0; t.state.tqSort = "points"; t.render(); tap({draftoutsheet: a}); await wait(1); done.later = /off your draft/.test(note()); const worth = () => t.GWS.slice(0, t.planN()).reduce((s, g, j) => s + t.teamValueAt(t.draftIdsAt(j).map(x => P[x]), j, null), 0), v0 = worth(), b = rows()[3], shown = parseFloat(b.querySelector(".metric").innerText.replace("−", "-")); b.click(); await wait(1);
        done.gain = Math.abs(worth() - v0 - shown) < 0.051; done.gains = [shown, worth() - v0];
        // put him back, even though he costs more than he sold for
        reset(); S.bank = 0; const dear = S.ids.filter(x => t.sellPriceOf(P[x]) < P[x].price - 0.05)[0], cheap = t.D.players.find(c => c.pos === P[dear].pos && !S.ids.includes(c.id) && c.price <= t.sellPriceOf(P[dear]) - 0.1 && c.price > 4 && S.ids.filter(x => P[x].t === c.t).length < 2);
        t.draftChange(() => t.addDraftMove(dear, cheap.id)); t.render(); tap({draftoutsheet: cheap.id}); await wait(1); while (document.querySelector("[data-tqmore]")) document.querySelector("[data-tqmore]").click(); const bk = rows().find(x => +x.dataset.draftin === dear); done.back = !!bk && /puts him back/.test(bk.innerText); if (bk) bk.click(); await wait(1); done.backMoves = t.draftMoves().length;
        // Free Hit week: no list that can't be used
        reset(); S.chips.freehit = true; t.setChip("fh", 17); t.saveRules(); t.state.pitchGw = 0; t.render(); tap({draftoutsheet: S.ids[3]}); await wait(1); done.fh = !rows().length && /Free Hit week/.test(document.querySelector("#sheetBody").innerText);
        return {bad, done}; });
      check(`team ${team + 1}: what the list offers is what you get`, !r.bad.length && r.done.edits > 9, r.bad.slice(0, 3).join("; ") + JSON.stringify(r.done)); check(`team ${team + 1}: points allow for a later move`, r.done.gain && r.done.later, JSON.stringify(r.done));
      check(`team ${team + 1}: a player just sold can be put back`, r.done.back && r.done.backMoves === 0, JSON.stringify(r.done)); check(`team ${team + 1}: Free Hit week says so`, r.done.fh); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    }
    // search box: typing, clearing and tapping a switch
    const pg = await open(0, {bank: 0.5}); await pg.evaluate(() => { const b = document.createElement("button"); b.dataset.draftoutsheet = __t.state.squad.ids.find(x => __t.P[x].pos === 3); document.body.append(b); b.click(); }); await pg.waitForTimeout(300);
    await pg.click("#tq"); await pg.keyboard.type("b"); await pg.keyboard.press("Backspace"); await pg.keyboard.type("sa"); const v = await pg.inputValue("#tq"), n = await pg.$$eval("#tqlist .row", x => x.length); await pg.click(".tqbar [data-tqwho=any]"); await pg.waitForTimeout(80);
    const after = await pg.evaluate(() => [document.activeElement.id, document.activeElement.dataset.tqwho || ""]); check("typing keeps the cursor, and a switch doesn't bring the keyboard back", v === "sa" && n < 30 && after[0] !== "tq" && after[1] === "any", JSON.stringify([v, n, after])); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "match cards"(){
    const pg = await open(0, {ft: 2});
    const r = await pg.evaluate(() => { const t = __t, D = t.D, o = {}, f = D.fixtures.find(x => x.gw === 17), pc = v => Math.round(100 * v) + "%", one = v => (Math.round(v * 10) / 10).toFixed(1), el = () => document.querySelector(`.mxc[data-match="17:h:${f.a}"][data-mteam="${f.h}"]`);
      const mine = t.state.squad.ids.map(id => t.P[id]); t.state.fxMode = "matches"; t.state.mGw = 0; location.hash = "#fixtures"; return new Promise(res => setTimeout(() => { t.render(); const c = el(); o.all = document.querySelectorAll(".mxc").length === D.fixtures.filter(x => x.gw === 17).length;
        const b = [...c.querySelectorAll(".mxn b")].map(x => x.innerText); o.nums = b.join() === [one(f.lh), one(f.la), pc(Math.exp(-f.la)), pc(Math.exp(-f.lh))].join(); o.b = b.join();
        o.players = document.querySelectorAll(".mxy span").length === mine.filter(p => D.fixtures.some(x => x.gw === 17 && (x.h === p.t || x.a === p.t))).length;
        const keep = f.book; f.mh = 1.2; f.ma = 1.4; f.book = {lh: 2.4, la: 0.7, ph: 0.72, pd: 0.17, pa: 0.11, src: "test (9 bookmakers)"}; t.render(); o.differ = /Odds differ/.test(el().innerText); el().click(); const sh = document.querySelector("#sheetBody"); o.bars = sh.querySelectorAll(".wdl2").length; o.sheet = /average of 9/.test(sh.innerText) && /72% against our/.test(sh.innerText); t.closeSheet();
        f.book = null; t.render(); o.quiet = !/Odds differ/.test(el().innerText); f.book = keep; res(o); }, 300)); });
    check("every match has a card with the projections' own numbers", r.all && r.nums, JSON.stringify(r)); check("each of your players is on a card", r.players);
    check("the odds show only when they differ, and both sets are on the match page", r.differ && r.quiet && r.bars === 2 && r.sheet, JSON.stringify(r)); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
  async "the deadline bar"(){
    const at = "2026-12-25T12:00:00Z", where = pg => pg.evaluate(() => [location.hash, __t.state.squadView, __t.state.pitchGw]);
    let pg = await open(0, {}, {}, at); await pg.waitForSelector(".sstrip.soon"); await pg.evaluate(() => { __t.state.squadView = "chips"; __t.state.pitchGw = 3; });
    await pg.tap(".sstrip"); await pg.waitForSelector(".pitch"); check("tapping it before the deadline opens your team at this gameweek", (await where(pg)).join() === "#squad,mine,0", (await where(pg)).join());
    await pg.evaluate(() => { location.hash = "#players"; }); await pg.waitForTimeout(200); await pg.tap(".sstrip"); await pg.waitForSelector(".pitch"); check("from another page too", (await where(pg))[0] === "#squad"); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    pg = await open(0, {ids: []}, {}, at); await pg.waitForSelector(".sstrip.soon"); const say = await pg.locator(".sstrip").innerText(); await pg.tap(".sstrip"); await pg.waitForTimeout(300); check("with no team it says so and opens Squad", /Add your team/.test(say) && (await where(pg))[0] === "#squad", say); await pg.context().close();
    pg = await open(0, {}, {}, AFTER); await pg.waitForSelector(".sstrip"); check("once it has passed, it opens Home", await pg.evaluate(() => document.querySelector(".sstrip").dataset.goto === "week")); await pg.context().close();
  },
  async "the Fixtures page"(){
    const pg = await open(0); await pg.evaluate(() => { __t.state.ahead = 5; __t.state.fxMode = "split"; location.hash = "#fixtures"; }); await pg.waitForSelector(".fxteam");
    const look = () => pg.evaluate(() => { const v = document.querySelector("#view"), col = {}, key = [...v.querySelectorAll(".fxscale i")].map(x => x.innerText.split("\n"));
      v.querySelectorAll(".onec").forEach(c => (c.matches(".both") ? [...c.querySelectorAll("b")] : [c]).forEach(x => { const n = (x.matches("b") ? x : x.querySelector("b")).textContent; (col[n] = col[n] || new Set()).add(x.className.match(/d([1-5])/)[1]); }));
      return {col: Object.fromEntries(Object.entries(col).map(([k, s]) => [k, [...s]])), key, rows: v.querySelectorAll("tbody tr").length, names: [...v.querySelectorAll(".fxteam b")].map(x => x.textContent), text: v.innerText, side: document.documentElement.scrollWidth - innerWidth}; });
    // the key's own words decide which colour each number should be
    const fits = (n, r) => { const x = parseFloat(n), v = r.replace(/%/g, ""); return v.startsWith("<") ? x < +v.slice(1) : v.endsWith("+") ? x >= +v.slice(0, -1) : v.includes("–") ? x >= +v.split("–")[0] && x <= +v.split("–")[1] : x === +v; };
    for (const m of ["att", "def", "both"]){ await pg.tap(`[data-splitsort="${m}"]`); const r = await look();
      const bad = Object.entries(r.col).filter(([n, c]) => c.length !== 1 || !fits(n, r.key[c[0] - 1][m === "both" && n.includes("%") ? 2 : 1]));
      check(`${m}: every number has the colour the key gives it`, r.key.length === 5 && Object.keys(r.col).length > 10 && !bad.length, JSON.stringify([bad, r.key]));
      check(`${m}: 20 clubs by name, no sideways scrolling`, r.rows === 20 && r.names.includes("Arsenal") && new Set(r.names).size === 20 && r.side <= 0 && !/NaN|undefined/.test(r.text), JSON.stringify([r.rows, r.side])); }
    await pg.tap('[data-splitsort="att"]'); check("the weeks slider is behind its button", !await pg.locator("#wk-fx").isVisible()); await pg.tap("[data-fxwk]"); check("the button opens it and keeps the focus", await pg.locator("#wk-fx").isVisible() && await pg.evaluate(() => document.activeElement.dataset.fxwk === "1"));
    // a blank and a double gameweek: the turn names a week the club plays in, and nothing breaks
    const odd = await pg.evaluate(() => { const d = JSON.parse(JSON.stringify(__t.D)), g = d.meta.gws, id = 1, m = d.fixtures.filter(f => f.h === id || f.a === id), lam = (f, v) => { if (f.h === id) f.lh = v; else f.la = v; };
      m.forEach(f => { const k = g.indexOf(f.gw); if (k >= 0) lam(f, k < 3 ? 0.6 : 3); }); m.find(f => f.gw === g[2]).gw = g[4]; __t.setData(d); __t.state.ahead = 6; __t.state.splitSort = "att"; __t.render();
      const tr = document.querySelector(`#view td[data-team="${id}"]`).parentElement; return {under: tr.querySelector("small").textContent, blank: tr.innerText.includes("Blank"), two: tr.querySelectorAll("td:nth-child(6) .onec").length, g}; });
    check("a blank and a double show, and the turn is a week he plays in", odd.blank && odd.two === 2 && odd.under.includes(`Easier GW${odd.g[4]}+`), JSON.stringify(odd));
    // doubles: a turn never contradicts the totals, and a double isn't ranked below a single worse match on both counts
    const dbl = await pg.evaluate(() => { const g = __t.D.meta.gws, bad = [], base = JSON.stringify(__t.D);
      for (const t of __t.D.teams){ const d = JSON.parse(base), m = d.fixtures.filter(f => (f.h === t.id || f.a === t.id) && g.includes(f.gw)).sort((a, b) => a.gw - b.gw); if (m.length < 6) continue; m[4].gw = m[3].gw; __t.setData(d); __t.state.ahead = 6; __t.state.splitSort = "att"; __t.render();
        document.querySelectorAll("#view tbody tr").forEach(tr => { const s = tr.querySelector("small").textContent, w = [...tr.querySelectorAll("td")].slice(1).map(c => [...c.querySelectorAll(".onec b")].reduce((a, b) => a + +b.textContent, 0)).filter(x => x), av = a => a.reduce((x, y) => x + y, 0) / a.length, h = Math.ceil(w.length / 2), up = av(w.slice(h)) - av(w.slice(0, h)); if ((s.includes("Harder") && up > 0.05) || (s.includes("Easier") && up < -0.05)) bad.push(tr.innerText.slice(0, 40)); }); }
      const d = JSON.parse(base), b = d.teams.find(x => x.short === "BRE").id, two = d.fixtures.filter(f => (f.h === b || f.a === b) && g.includes(f.gw)).sort((x, y) => x.gw - y.gw); two[1].gw = g[0]; __t.setData(d); __t.state.ahead = 1; __t.state.fxOne = 0; __t.state.splitSort = "both"; __t.state.bothSort = "all"; __t.render(); const top = document.querySelector("#view .fxteam b").textContent; __t.setData(JSON.parse(base)); return {bad, top}; });
    check("doubles never contradict the totals", !dbl.bad.length, dbl.bad.join("; ")); check("Both counts a double twice", dbl.top === "Brentford", dbl.top);
    const same = await pg.evaluate(() => { const T0 = __t; let n = 0, bad = 0; T0.D.fixtures.filter(f => T0.D.meta.gws.includes(f.gw)).forEach(f => [[f.lf, f.la], [f.lh, f.la], [f.la, f.lh]].slice(1).forEach(([a, b]) => { n++; if (T0.diff("attack", {lf: a, la: b}) !== T0.xgClass(a) || T0.diff("defence", {lf: a, la: b}) !== T0.csClass(Math.exp(-b))) bad++; })); return {n, bad}; });
    check("player pages use the same colours", same.n > 50 && !same.bad, JSON.stringify(same));
    await pg.evaluate(() => { __t.state.ahead = 1; __t.state.splitSort = "att"; __t.render(); }); check("one week has arrows and one match column", await pg.locator("[data-fxone]").count() === 2 && await pg.locator("#view thead th").count() === 2);
    await pg.tap(".fxteam"); await pg.waitForSelector("#sheet[open]"); check("tapping a club opens it", (await pg.locator("#sheetTitle").innerText()).length > 2); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close(); },
  async "player rows and tags"(){
    const pg = await open(0); await pg.evaluate(() => { __t.state.pl.limit = 600; location.hash = "#players"; }); await pg.waitForSelector("#pllist .row");
    const rows = await pg.evaluate(() => { const t = __t, own = new Set(t.state.squad.ids), ids = [...document.querySelectorAll("#pllist .row")], bad = [];
      ids.forEach(el => { const p = t.P[+el.dataset.open], g = t.GWS[0], m = t.D.fixtures.filter(f => f.gw === g && (f.h === p.t || f.a === p.t)), box = [...el.querySelectorAll(".rowfx")], tags = el.querySelectorAll(".ptag").length;
        if (tags > 1) bad.push(p.n + " has " + tags + " tags"); if (!!el.querySelector(".ydot") !== own.has(p.id)) bad.push(p.n + " dot"); if (!el.querySelector(".vpill")) bad.push(p.n + " no verdict");
        if (p.st !== "u" && (box.length !== Math.max(1, m.length) || (m.length && box.some((b, i) => !/^[A-Z]{3} [HA], \w[\w ]* fixture$/.test(b.textContent))))) bad.push(p.n + " box " + box.map(b => b.textContent)); });
      return {n: ids.length, bad, bars: document.querySelectorAll("#view .ms, #view svg.sigb, #view .otag, #view .ptype").length, side: document.documentElement.scrollWidth - innerWidth}; });
    check("every row: a verdict, one tag at most, the next match, and the dot only on your own players", rows.n > 400 && !rows.bad.length, JSON.stringify([rows.n, rows.bad.slice(0, 5)])); check("no signal bars, minutes dots or style tags, and no sideways scrolling", !rows.bars && rows.side <= 0, JSON.stringify(rows));
    // the tag against the words his page uses for starting, for everyone
    const words = await pg.evaluate(() => { const t = __t, bad = [], n = {}; t.D.players.forEach(p => { const g = t.playerTag(p), k = t.confidence(p).key; if (!g) return; const w = g[1].replace(/^Out: .*/, "Out: part").replace(/^\d+% to/, "N% to"); n[w] = (n[w] || 0) + 1;
        if (/^(May not start|Rarely starts)$/.test(g[1]) && /likely|usual/.test(k)) bad.push(p.n + " " + g[1] + " " + k); if (g[0] === "bad" && (p.ep[0] > 3 || t.play60(p) >= 0.5)) bad.push(p.n + " red but " + p.ep[0]); if (p.st === "a" && /Out|play$|Susp/.test(g[1])) bad.push(p.n + " " + g[1]); });
      return {bad, n}; });
    check("the retired tags, bars and minutes editing are not in the app", !/Boom or bust|Safe floor|signal bars?\b|Due a return|Custom mins|minutes light|Role tab|Clean-sheet defender|Save-heavy|Bonus magnet/i.test(HTML.replace(/^\s*\/\/.*$/gm, "")));
    check("the tag never contradicts his page", !words.bad.length && words.n["May not start"] > 5 && words.n["On penalties"] > 5 && words.n["Due points"] > 2, JSON.stringify(words));
    const made = await pg.evaluate(() => { const t = __t, p = t.D.players.find(x => x.n === "Haaland"), was = {...p}, out = {}, go = (k, o) => { Object.assign(p, o); out[k] = (t.playerTag(p) || [])[1]; Object.assign(p, was); };
      const av = v => [v, ...p.av.slice(1)]; go("hamstring", {st: "i", av: av(0), news: "Hamstring injury - Expected back 10 Jan"}); go("achilles", {st: "i", av: av(0), news: "Achilles injury - Unknown return date"}); go("vague", {st: "i", av: av(0), news: "Unspecified injury"}); go("odd", {st: "i", av: av(0), news: "<b>Lack</b> of match fitness"});
      go("banned", {st: "s", av: av(0), news: "Suspended until 1 Jan"}); go("doubt", {st: "d", av: av(0.75), news: "Knock - 75% chance of playing"}); go("gone", {st: "u", av: av(0), news: "Has joined another club"}); go("fine", {}); return out; });
    check("tags: body part only when the news gives it, then the ban, the chance, or the fact", JSON.stringify(Object.values(made)) === JSON.stringify(["Out: hamstring", "Out: Achilles", "Out", "Out", "Suspended", "75% to play", "Left the club", "On penalties"]), JSON.stringify(made));
    // quick views show their own figure, but never hide a risk
    await pg.tap('[data-quick="diff"]'); const q = await pg.evaluate(() => [...document.querySelectorAll("#pllist .row")].map(e => (e.querySelector(".ptag") || {}).textContent || "")); check("Differentials says how many own him, unless there’s a risk", q.some(x => /^[\d.]+% owned$/.test(x)) && q.every(x => /owned$|start|play|Out|Susp|ban/.test(x)), JSON.stringify(q.slice(0, 8)));
    check("the quick view is called Due points", (await pg.locator('[data-quick="due"]').innerText()) === "Due points");
    // a blank and a double
    const odd = await pg.evaluate(() => { const d = JSON.parse(JSON.stringify(__t.D)), g = d.meta.gws, m = d.fixtures.filter(f => f.gw === g[0]), next = d.fixtures.find(f => f.gw === g[1] && (f.h === m[0].h || f.a === m[0].h)), one = m[0].h, blank = m[1].h; next.gw = g[0]; m[1].gw = g[1]; __t.setData(d); __t.state.pl.quick = null; __t.state.pl.limit = 600; __t.render();
      const box = t => { const e = [...document.querySelectorAll("#pllist .row")].find(e => { const p = __t.P[+e.dataset.open]; return p.t === t && p.st !== "u"; }); return [...e.querySelectorAll(".rowfx")].map(x => x.textContent); }; return {two: box(one), none: box(blank)}; });
    check("a double shows both matches and a blank says No match", odd.two.length === 2 && odd.none.join() === "No match", JSON.stringify(odd));
    // every page that lists players draws, with nothing retired left on it
    const pages = await pg.evaluate(async () => { const bad = [], wait = () => new Promise(r => setTimeout(r, 60)), look = k => { const e = document.querySelector("#sheet[open] #sheetBody") || document.querySelector("#view"), t = e.innerText; if (/undefined|NaN|Boom or bust|Safe floor|All-rounder|Goal threat|Due a return|didn’t draw|went wrong/.test(t)) bad.push(k + ": " + t.match(/undefined|NaN|Boom or bust|Safe floor|All-rounder|Goal threat|Due a return|didn’t draw|went wrong/)[0]); if (e.querySelector(".otag,.ptype,.sig")) bad.push(k + " has old tags"); if (document.documentElement.scrollWidth > innerWidth) bad.push(k + " too wide"); };
      for (const v of ["vsfpl", "bypos", "talismans", "leaders", "defcon", "prices"]){ __t.state.plView = v; __t.render(); await wait(); look(v); } __t.state.prView = "moves"; __t.state.plView = "list";
      for (const h of ["captain", "teams", "squad", "week", "settings"]){ location.hash = "#" + h; await wait(); look(h); } for (const v of ["list", "fx", "pitch"]){ location.hash = "#squad"; __t.state.sqShow = v; __t.render(); await wait(); look("squad " + v); }
      return bad; });
    check("every page with players on it draws, with nothing retired left", !pages.length, pages.join("; "));
    await pg.evaluate(() => { location.hash = "#players"; }); await pg.waitForSelector("[data-key]"); await pg.tap("[data-key]"); await pg.waitForSelector("#sheet[open]"); const key = await pg.locator("#sheetBody").innerText(); check("the colour key explains the box, the dot and the tags, not bars", /his next match/.test(key) && /In your squad/.test(key) && /May not start/.test(key) && !/Five bars|Some benchings/i.test(key), key.slice(0, 300));
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    // the pitch says it in words, and an old saved forecast with the retired tags still opens
    const hurt = JSON.parse(DATA).players.filter(p => p.st === "s" && p.av[0] === 0)[0], ids = [...SQUADS[0].ids], swap = ids.findIndex(i => JSON.parse(DATA).players.find(p => p.id === i).pos === hurt.pos); ids[swap] = hurt.id;
    const p2 = await open(0, {ids}, {"fpllab.review.v1": JSON.stringify({snaps: {15: {gw: 15, o: {[ids[0]]: ["boom", 0.1, 0.4, 1], 999999: ["ceil", 0.2, 0.3, 0]}}}})}); await p2.evaluate(ids => { __t.state.squad.ids = ids; __t.render(); }, ids); await squadTab(p2);
    check("a banned player on the pitch is marked in words", await p2.locator(".pbadge", {hasText: "Banned"}).count() === 1); await p2.evaluate(() => { location.hash = "#model"; }); await p2.waitForSelector(".acchero");
    check("the accuracy page checks Due points only", /Does “Due points” work/.test(await p2.locator("#view").evaluate(e => e.textContent)) && !p2.errs.length, p2.errs.join()); await p2.context().close(); },
  async "DEFCON over past gameweeks"(){
    const pg = await open(0), go = async p => { await p.evaluate(() => { __t.state.plView = "defcon"; location.hash = "#players"; }); await p.waitForSelector(".list .dcbox"); }; await go(pg);
    const read = () => pg.evaluate(() => [...document.querySelectorAll("#view .list .row")].map(e => ({id: +e.dataset.open, pts: +e.querySelector(".metric").firstChild.data, box: [...e.querySelectorAll(".dcbox i")].map(i => [i.className, i.textContent]), text: e.innerText.replace(/\s+/g, " ")})));
    // worked out separately, from the match rows
    const want = (n, pos = 0) => pg.evaluate(([n, pos]) => { const t = __t, last = t.D.meta.last_gw; return t.D.players.filter(p => p.st !== "u" && p.pos > 1 && (!pos || p.pos === pos)).map(p => { const m = t.playerMatches(p.id).filter(x => x.g > last - n && x.m > 0); return {id: p.id, need: p.pos === 2 ? 10 : 12, n: m.length, pts: m.reduce((s, x) => s + (x.b.defcon || 0), 0), hit: m.filter(x => x.b.defcon > 0).length, avg: m.reduce((s, x) => s + x.d, 0) / (m.length || 1), acts: Object.fromEntries(m.map(x => [x.g, x.d]))}; })
        .filter(x => x.n).sort((a, b) => b.pts - a.pts || b.avg - a.avg || t.P[b.id].ep6 - t.P[a.id].ep6); }, [n, pos]);
    const same = async (n, pos, lab) => { const [a, b] = [await read(), await want(n, pos)], last = 16, bad = []; a.forEach((x, i) => { const w = b[i]; if (w.id !== x.id || w.pts !== x.pts) bad.push(`${i}: ${x.id} ${x.pts} v ${w.id} ${w.pts}`); if (x.box.length !== n) bad.push(x.id + " has " + x.box.length + " boxes");
        x.box.forEach(([c, v], k) => { const d = w.acts[last - n + 1 + k]; if (d == null ? c !== "off" : v !== String(d) || c !== (d >= w.need ? "won" : "short")) bad.push(`${x.id} GW${last - n + 1 + k}: ${c} ${v} v ${d}`); }); if (!x.text.includes(`Earned them in ${w.hit} of ${w.n} game`)) bad.push(x.text); });
      check(`${lab}: order, points, boxes and words match the match records`, a.length === Math.min(20, b.length) && !bad.length, JSON.stringify(bad.slice(0, 4))); };
    await same(6, 0, "last 6, everyone"); const ahead = await pg.evaluate(() => __t.state.ahead);
    await pg.tap('[data-pos="4"]'); await same(6, 4, "forwards"); await pg.tap('[data-pos="0"]');
    const sl = pg.locator("#dcwin"); await sl.evaluate(e => { e.value = 3; e.dispatchEvent(new Event("input", {bubbles: true})); }); check("the label follows while dragging, before the list changes", (await pg.locator("#dcwinl").innerText()) === "Last 3 gameweeks" && (await pg.locator("#dcwinr").innerText()) === "GW14 to GW16" && (await read())[0].box.length === 6);
    await sl.evaluate(e => e.dispatchEvent(new Event("change", {bubbles: true}))); await same(3, 0, "last 3"); await sl.focus(); await pg.keyboard.press("ArrowRight"); await same(4, 0, "one more with the arrow key");
    check("the slider keeps the focus, and the app’s look-ahead is left alone", await pg.evaluate(() => document.activeElement.id) === "dcwin" && await pg.evaluate(() => __t.state.ahead) === ahead); await pg.keyboard.press("End"); await same(16, 0, "all 16"); await pg.keyboard.press("Home"); await same(1, 0, "one gameweek");
    for (const w of [320, 390]){ await pg.setViewportSize({width: w, height: 720}); await pg.locator("#dcwin").focus(); await pg.keyboard.press("End"); const f = await pg.evaluate(() => { const v = document.querySelector("#view"), b = [...v.querySelectorAll(".list .dcbox i")]; return {side: document.documentElement.scrollWidth - innerWidth, h: Math.min(...b.map(x => x.offsetHeight)), w: Math.min(...b.map(x => x.offsetWidth)), out: b.some(x => x.scrollWidth > x.offsetWidth + 1)}; });
      check(`${w} wide: 16 boxes wrap and stay readable`, f.side <= 0 && f.h >= 28 && f.w >= 28 && !f.out, JSON.stringify(f)); }
    await pg.tap("[data-dcmore]"); check("Show more adds 20 and moves on to the first new one", (await pg.locator("#view .list .row").count()) === 40 && await pg.evaluate(() => [...document.querySelectorAll("#view .list .row")].indexOf(document.activeElement)) === 20);
    // someone who can't play says so; a double is one box and two matches
    const g = await pg.evaluate(() => { const t = __t, p = t.D.players.find(x => x.pos === 3 && x.st === "a" && t.playerMatches(x.id).filter(m => m.g > 10 && m.b.defcon > 0).length > 3), raw = t.playerMatches(p.id), m = raw.find(x => x.g === 16 && x.m) || raw[raw.length - 1]; Object.assign(m, {n: 2, d: 23, m: 180, p: 9}); m.b.defcon = 2; const x = t.dcRecord(p, 11); return {pts: x.pts, sum: raw.filter(y => y.g > 10 && y.m > 0).reduce((s, y) => s + (y.b.defcon || 0), 0), dbl: x.dbl, keeps: t.playerMatches(p.id).some(y => y.n === 2), id: p.id}; });
    if (g.keeps){ await pg.evaluate(() => { __t.state.dcN = 6; __t.state.dcShow = 300; __t.render(); }); const d = await pg.evaluate(id => { const e = document.querySelector(`#view .list [data-open="${id}"]`); return {t: e.innerText.replace(/\s+/g, " "), a: e.querySelector(".dcbox").getAttribute("aria-label")}; }, g.id); check("a double is one box that says 2 matches, counted by its points", g.pts === g.sum && /23 in 2 matches/.test(d.t) && /of \d gameweeks/.test(d.t) && /23 actions in 2 matches, won 2 points/.test(d.a), JSON.stringify([g, d])); }
    else check("a double can be tested", false, JSON.stringify(g));
    const banned = await pg.evaluate(() => { const e = [...document.querySelectorAll("#view .list .row")].find(x => __t.P[+x.dataset.open].st === "s"); return e && e.innerText.replace(/\s+/g, " "); }); check("a suspended player keeps his record but isn’t given a chance", /Suspended/.test(banned) && /can’t play in GW17/.test(banned), banned);
    await pg.tap('[data-dcview="next"]'); const nx = await pg.evaluate(() => [...document.querySelectorAll("#view .list .row")].map(e => parseInt(e.querySelector(".metric").textContent))); check("Next match lists the chances, best first, and the button keeps the focus", nx.length === 20 && nx.every((x, i) => !i || x <= nx[i - 1]) && await pg.evaluate(() => document.activeElement.dataset.dcview) === "next", nx.join());
    await pg.tap("#view .list .row"); await pg.waitForSelector("#sheet[open]"); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    // no connection: a plain message, and trying again works
    const p2 = await open(0); let fail = true; await p2.context().route("**/matches.json*", r => fail ? r.fulfill({status: 500, body: ""}) : r.fulfill({body: MATCHES_GW17, contentType: TYPES.json}));
    await p2.evaluate(() => { __t.state.plView = "defcon"; location.hash = "#players"; }); await p2.waitForSelector("[data-dcretry]"); check("a failed load says so", /Couldn’t load the past matches/.test(await p2.locator("#view").innerText())); fail = false; await p2.tap("[data-dcretry]"); await p2.waitForSelector(".list .dcbox"); check("Try again works", !p2.errs.length, p2.errs.join()); await p2.context().close(); },
  async "the player page"(){
    const pg = await open(1); pg.setDefaultTimeout(8000); const body = () => pg.locator("#sheetBody").innerText(), id = n => pg.evaluate(n => __t.D.players.find(p => p.n === n).id, n);
    const show = async (i, tab) => { await pg.evaluate(i => __t.openPlayer(i), i); if (tab) await pg.tap(`[data-ptab="${tab}"]`); }, shut = async () => { await pg.locator("#sheet [data-close]").last().tap(); await pg.waitForFunction(() => !document.querySelector("#sheet").open && !(history.state && history.state.sheet)); };
    const barnes = await id("Barnes"), raya = await id("Raya"), b = JSON.parse(MATCHES_GW17).p[barnes];
    // four tabs, reached by tapping and by swiping; old saved tabs still land somewhere sensible
    await show(barnes); check("four tabs, Overview first", (await pg.locator("#sheetBody [data-ptab]").allInnerTexts()).join() === "Overview,Matches,Fixtures,Stats" && await pg.locator('[data-ptab="overview"][aria-pressed="true"]').count() === 1);
    const o = await body(), num = await pg.evaluate(i => { const p = __t.P[i]; return {ep: p.ep.map(x => x.toFixed(1)), six: p.ep6.toFixed(1)}; }, barnes); check("three tiles, six fixtures with the same points as everywhere else", o.includes(num.six) && (await pg.locator(".pz-next strong").allInnerTexts()).join() === num.ep.join(), JSON.stringify(num));
    check("For and Against both say something", /\nFor\n[\s\S]+\nAgainst\n/.test(o) && await pg.locator(".pz-fa ul").count() === 2 && await pg.locator(".pz-fa ul:empty").count() === 0);
    await pg.tap('[data-fold="pz-more"] summary'); check("the longer reading is in one fold", /Where his points come from/.test(await body())); await pg.tap('[data-pbview="six"]'); check("and stays open when something in it is tapped", await pg.locator('[data-fold="pz-more"][open] [data-pbview="six"][aria-pressed="true"]').count() === 1);
    const swipe = dx => pg.evaluate(dx => { const s = document.querySelector("#sheetBody h3"), t = (type, x) => { const T = new Touch({identifier: 1, target: s, clientX: x, clientY: 400}); s.dispatchEvent(new TouchEvent(type, {bubbles: true, cancelable: true, touches: type === "touchend" ? [] : [T], changedTouches: [T]})); }; t("touchstart", 200); t("touchmove", 200 + dx / 2); t("touchmove", 200 + dx); t("touchend", 200 + dx); }, dx), on = () => pg.locator("#sheetBody [data-ptab][aria-pressed=true]").innerText();
    await swipe(-120); check("a swipe moves to the next tab", await on() === "Matches", await on()); await pg.waitForSelector(".pz-min"); await swipe(120); check("and back", await on() === "Overview", await on());
    for (const [old, now] of [["role", "Stats"], ["nonsense", "Overview"]]){ await pg.evaluate(([i, t]) => { __t.state.ptab = t; __t.openPlayer(i); }, [barnes, old]); check(`an old “${old}” tab opens ${now}`, await on() === now); }
    // Matches: the figures are the match file's
    await pg.tap('[data-ptab="matches"]'); await pg.waitForSelector(".pz-list"); const pts = b.reduce((a, r) => a + r[7], 0), tiles = await pg.locator(".pz-tiles b").allInnerTexts(); check("season points and starts", +tiles[0] === pts && tiles[2].replace(/\s/g, "") === `${b.filter(r => r[6]).length}/${b.length}`, tiles.join());
    const src = await pg.$$eval(".pz-src b", l => l.map(x => +x.textContent.replace("−", "-"))); check("the parts add up to his points", src.reduce((a, x) => a + x, 0) === pts, src.join());
    check("one bar a gameweek, six matches to begin with, the newest open", await pg.locator(".pz-min > span").count() === b.length && await pg.locator(".pz-m").count() === 6 && await pg.locator(".pz-det").count() === 1 && /^GW16/.test(await pg.locator(".pz-m").first().innerText()));
    await pg.locator(".pz-m button").nth(1).tap(); check("tapping a match opens that one instead, and keeps the focus", await pg.locator(".pz-m").nth(1).locator(".pz-det").count() === 1 && await pg.locator(".pz-det").count() === 1 && await pg.evaluate(() => document.activeElement.getAttribute("aria-expanded") === "true"));
    await pg.locator(".pz-m button").nth(1).tap(); check("tapping it again closes it", await pg.locator(".pz-det").count() === 0); await pg.tap("[data-pzall]"); check("show all", await pg.locator(".pz-m").count() === b.length); await pg.tap("[data-pzall]"); check("and fewer again", await pg.locator(".pz-m").count() === 6);
    // Fixtures: the total and the weeks agree with the Overview; ten weeks; rules in a fold that stays open
    await pg.tap('[data-ptab="fixtures"]'); check("the same total and weeks as the Overview", (await pg.locator(".pz-tiles b").first().innerText()) === num.six && (await pg.locator(".pz-fx strong").allInnerTexts()).join() === num.ep.join()); check("it says lowest week, not hardest", /lowest week:/.test(await body()) && !/hardest/i.test(await body()));
    await pg.tap("[data-pzfar]"); check("the next ten", await pg.locator(".pz-fx .pz-m").count() === 10); await pg.tap('[data-fold="pz-rule"] summary'); await pg.tap('[data-ruletoggle="ban"]'); check("a planner rule is set from here, with the fold still open", await pg.locator('[data-fold="pz-rule"][open] [data-ruletoggle="ban"][aria-pressed="true"]').count() === 1 && await pg.evaluate(i => __t.R.ban.includes(i), barnes)); await pg.tap('[data-ruletoggle="ban"]');
    // Stats
    await pg.evaluate(i => { __t.P[i].shots = [[8, 50, 0.4, "g", 1, 0], [14, 44, 0.1, "s", 1, 0], [11, 50, 0.79, "g", 1, 1]]; }, barnes); await pg.tap('[data-ptab="stats"]'); const st = await body(); check("his role, bars and shots, no radar", /His role/.test(st) && /Against other midfielders/.test(st) && /better than \d+%/.test(st) && await pg.locator(".shotmap").count() === 1 && !await pg.locator(".radar").count(), `${await pg.locator(".shotmap").count()} maps, ${await pg.locator(".radar").count()} radars`); await pg.tap(".pz-role .term"); check("where he plays explains itself", /not his real position on the pitch/.test(await pg.locator("body").innerText()));
    await shut(); await show(raya, "stats"); await pg.waitForSelector(".pz-cmp"); const kp = await body(); check("a keeper is measured on saves, goals prevented and clean sheets, with no shot map", /Saves/.test(kp) && /Goals prevented/.test(kp) && /Clean sheets/.test(kp) && !/expected goals per 90/.test(kp) && !await pg.locator(".shotmap").count());
    // the match file fails, then works; loading keeps the tab in place
    await shut(); let broken = true; await pg.context().route(/matches\.json/, r => broken ? r.fulfill({status: 500, body: ""}) : r.fallback()); await pg.evaluate(() => __t.dropMatches()); await show(barnes, "matches"); await pg.waitForSelector("[data-pzretry]"); check("a failed download says so, with a button", /didn’t load/.test(await body())); broken = false; await pg.tap("[data-pzretry]"); await pg.waitForSelector(".pz-min"); check("Try again works", await pg.locator(".pz-m").count() === 6);
    await pg.evaluate(() => __t.dropMatches()); await show(raya); await pg.tap('[data-ptab="matches"]'); await pg.tap('[data-ptab="fixtures"]'); await pg.waitForTimeout(500); check("matches arriving late don't pull him off another tab", await on() === "Fixtures"); await pg.tap('[data-ptab="matches"]'); await pg.waitForSelector(".pz-min");
    // every player, every tab: nothing broken, nothing contradictory, never an empty card
    const all = await pg.evaluate(() => { const bad = [], bits = {a18: /\ba (8|11|18|8\d)%/, zero: /[−-]0(\.0+)?(?![\d.])/, junk: /undefined|NaN|null|Infinity|\[object/, one: /(^|[^.\d])1 (goals|matches|games|minutes|assists|starts|yellow cards)\b/, last0: /last 0\b/}, box = document.createElement("div");
      __t.D.players.forEach(p => { p.why = []; });   // the engine's sentences have their own tests
      __t.D.players.forEach(p => { __t.state.ptabFor = p.id; __t.state.pz = null; [__t.playerOverview, __t.playerGames, __t.playerFixtures, __t.playerStats].forEach((f, i) => { box.innerHTML = f(p).replace(/<\/(p|div|li|b|small|span|h3|dd|dt|i|strong)>/g, "$& "); const t = box.textContent; Object.entries(bits).forEach(([k, r]) => { const m = t.match(r); if (m) bad.push(`${p.n} tab ${i} ${k}: ${t.slice(Math.max(0, m.index - 40), m.index + 40)}`); }); });
        const o = __t.playerOverview(p), at = o.indexOf("<h3>Better options"); if (at > 0 && /Don’t buy|>Sell/.test(o.slice(at, o.indexOf("<details", at)))) bad.push(`${p.n}: a better option we wouldn't buy`);
        const r = __t.forAgainst(p), G = r.good.map(x => x[0]).join(), B = r.bad.map(x => x[0]).join(); if (!r.good.length && !r.bad.length) bad.push(`${p.n}: nothing to say`); if (/Plays every week|Regular starter(,|$)|Usually starts/.test(G) && /May not|Not certain|Few recent|Not expected|rested/.test(B)) bad.push(`${p.n}: ${G} but ${B}`); if (p.st !== "a" && p.st !== "u" && !/doubt|Suspended|play|Out|coming back/.test(B)) bad.push(`${p.n}: flagged, but not in Against`);
        if (p.cards && p.st !== "u" && p.cards.y === p.cards.need - 1 && p.cards.left > 0 && !/1 yellow from a ban/.test(B)) bad.push(`${p.n}: near a ban, but not in Against`);
        const tag = (__t.playerTag(p) || [])[1]; if (/yellow|Suspended|On penalties|Due points/.test(tag) && ![...r.good, ...r.bad].some(x => x[0] === tag)) bad.push(`${p.n}: the tag ${tag} isn’t explained on his page`);
        if (/May not start|Rarely starts/.test(tag) && !/May not start|Rarely starts|Few |No league minutes|50–50|bench/.test(B)) bad.push(`${p.n}: ${tag} but ${B}`); }); return bad; });
    check("every player's page reads properly", !all.length, `${all.length}: ${all.slice(0, 6).join(" | ")}`);
    // a blank and a double gameweek, a double already played, and no match this week
    const dbl = await pg.evaluate(i => { const p = __t.P[i], t = p.t, keep = [__t.FX[t][17], __t.FX[t][18], p.next, p.sim, [...p.ep]], T = h => { const d = document.createElement("div"); d.innerHTML = h.replace(/<\/(p|div|li|b|small|span|h3|strong|i)>/g, "$& "); return d.textContent.replace(/\s+/g, " "); }; __t.FX[t][18] = [...keep[1], __t.FX[t][21][0]]; __t.FX[t][17] = []; p.next = null; p.sim = null; p.ep[0] = 0; p.ep[1] = 9.9; __t.state.ptabFor = i; __t.state.pz = null;
      const out = {o: T(__t.playerOverview(p)), f: T(__t.playerFixtures(p)), s: T(__t.playerStats(p))}, l = __t.playerMatches(i), m = l[l.length - 2], was = {...m}; Object.assign(m, {n: 2, m: 170, p: m.p + 5}); __t.state.pz = {open: m.g}; out.m = T(__t.playerGames(p)); out.pts = l.reduce((a, x) => a + x.p, 0); Object.assign(m, was); [__t.FX[t][17], __t.FX[t][18], p.next, p.sim] = keep; p.ep = keep[4]; return out; }, barnes);
    check("no match this week and a double after it", /no match in GW17/.test(dbl.o) && /No match in GW17/.test(dbl.o) && /Two matches in GW18/.test(dbl.o) && (dbl.f.match(/GW18 /g) || []).length >= 2 && (dbl.f.match(/9\.9/g) || []).length === 1 && /Blank gameweek/.test(dbl.f), dbl.f.slice(0, 400)); check("a double already played: one row, and the extra points shown as not split", /and one more Two matches/.test(dbl.m) && /Not split from double gameweeks 5/.test(dbl.m) && dbl.m.includes(`Where his ${dbl.pts} points`), dbl.m.slice(0, 500));
    check("no sideways scrolling on any tab", await pg.evaluate(async i => { const s = document.querySelector("#sheetBody"); for (const w of ["overview", "matches", "fixtures", "stats"]){ __t.state.ptab = w; __t.openPlayer(i); if (s.scrollWidth > s.clientWidth + 1) return false; } return true; }, barnes));
    const small = await pg.evaluate(i => ["overview", "matches", "fixtures", "stats"].flatMap(w => { __t.state.ptab = w; __t.openPlayer(i); return [...document.querySelectorAll("#sheetBody *")].filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim()) && e.getClientRects().length && !e.closest("svg") && parseFloat(getComputedStyle(e).fontSize) < 11.5).map(e => w + " " + (e.className || e.tagName)); }), barnes); check("no text under 11.5px", !small.length, [...new Set(small)].join()); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    // a shared link
    const p2 = await open(1); await p2.goto(`http://localhost:8777/?p=${raya}#players`); await p2.waitForSelector("#sheetBody .pz-tiles"); check("a shared link opens his page", /Raya/.test(await p2.locator("#sheetTitle").innerText())); check("no page errors", !p2.errs.length, p2.errs.join()); await p2.context().close(); },
  async "expected table and team maps"(){
    const pg = await open(0), go = async v => { await pg.evaluate(() => { location.hash = "#teams"; }); await pg.waitForSelector("[data-teamview]"); if (!await pg.locator(`[data-teamview="${v}"]`).count()) await pg.tap('[data-moretoggle="teamview"]'); await pg.tap(`[data-teamview="${v}"]`); };
    // expected table: every row's figures, chip, line and place agree with each other and with a separate count from the results
    const rows = () => pg.evaluate(() => [...document.querySelectorAll("#view .durow")].map(b => { const q = x => b.querySelector(x), t = __t.D.teams.find(x => x.id === +b.dataset.team), r = t.results; let pts = 0, due = 0;
      const po = (l, k) => { let f = 1; for (let i = 2; i <= k; i++) f *= i; return Math.exp(-l) * l ** k / f; };
      r.forEach(m => { const got = m[5] > m[6] ? 3 : m[5] === m[6] ? 1 : 0; pts += got; if (m[3] == null) due += got; else for (let i = 0; i <= 10; i++) for (let j = 0; j <= i; j++) due += (i > j ? 3 : 1) * po(m[3], i) * po(m[4], j); });
      return {name: q(".dunm b").textContent, now: +q(".dunm small").textContent.match(/\d+/)[0], hand: /in hand/.test(q(".dunm small").textContent), due: +q(".dupts b").textContent, has: +q(".dupts small").textContent.replace(/\D/g, ""), chip: q("em").textContent, k: +q("em").className[1], rank: +q(".durk").textContent, dot: parseFloat(q(".dudot").style.left), ring: parseFloat(q(".during").style.left), pts, sum: due, h: b.offsetHeight, lab: b.getAttribute("aria-label")}; }));
    const sound = l => l.filter(r => { const g = r.has - r.due, n = Math.abs(g), want = g <= -3 ? [`▲ ${n}`, 1] : g >= 3 ? [`▼ ${n}`, 4] : ["=", 3]; return r.has !== r.pts || r.due !== Math.round(r.sum) || r.chip !== want[0] || r.k !== want[1] || (Math.abs(r.pts - r.sum) > 0.1 && (r.dot > r.ring) !== (r.sum > r.pts)) || !(r.dot >= 0 && r.dot <= 100 && r.ring >= 0 && r.ring <= 100) || r.h < 44; }).map(r => JSON.stringify(r));
    await go("xtable"); let l = await rows(); check("expected table: 20 clubs, best first", l.length === 20 && l.every((r, i) => r.rank === i + 1 && (!i || l[i - 1].sum >= r.sum - 1e-9)), l.map(r => r.name).join()); check("expected table: figures, chip, dot and ring agree with the results", !sound(l).length, sound(l)[0]);
    check("expected table: places now follow real points", new Set(l.map(r => r.now)).size === 20 && l.every(a => l.every(b => a.now >= b.now || a.has >= b.has)));
    await pg.tap('[data-xtsort="gap"]'); l = await rows(); check("Unluckiest first puts the biggest shortfall on top", l.every((r, i) => !i || l[i - 1].has - l[i - 1].due <= r.has - r.due) && l[0].k === 1 && await pg.evaluate(() => document.activeElement.dataset.xtsort === "gap"), l.slice(0, 3).map(r => r.chip).join());
    await pg.tap("[data-xthelp]"); await pg.waitForSelector("#sheet[open]"); check("expected table help opens", /win, a draw or a defeat/.test(await pg.locator("#sheetBody").innerText())); await pg.evaluate(() => __t.closeSheet()); await pg.waitForSelector("#sheet[open]", {state: "detached"});
    const base = await pg.evaluate(() => JSON.stringify(__t.D));
    await pg.evaluate(b => { const d = JSON.parse(b); d.teams[0].results.pop(); d.teams[1].results.slice(-1)[0][3] = d.teams[1].results.slice(-1)[0][4] = null; __t.setData(d); __t.render(); }, base); l = await rows();
    check("a match in hand and a match with no chances yet", !sound(l).length && l.filter(r => r.hand).length === 1 && /no chances recorded yet/.test(await pg.locator("#view").innerText()), sound(l)[0]);
    await pg.evaluate(b => { const d = JSON.parse(b); d.teams.forEach(t => { t.results = []; }); __t.setData(d); __t.render(); }, base); check("before the first gameweek it says so", /No league matches yet/.test(await pg.locator("#view").innerText()));
    // the maps: real data, then clubs bunched together, all in one zone, all identical and exactly on the lines
    const MAPS = {real: () => {}, bunched: (t, i) => { t.att_score = 48 + i % 5; t.def_score = 53 + i % 4; }, oneZone: (t, i) => { t.att_score = 60 + 2 * i; t.def_score = 98 - 2 * i; }, identical: t => { t.att_score = 100; t.def_score = 0; }, onLine: (t, i) => { t.att_score = [0, 50, 55, 100][i % 4]; t.def_score = [55, 0, 100, 54][i % 3]; },
      trends: (t, i) => { t.att_score = i < 10 ? 52 : 100; const r = [1.08, 0.92, 1.2, 0.8, 1, 3, 0][i % 7]; t.xgf = 1; t.results.slice(-4).forEach(m => { m[3] = r; }); }};
    const look = () => pg.evaluate(() => { const v = document.querySelector("#view"), box = e => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; }, hit = (a, b, e = 0.6) => Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > e && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > e, bad = [];
      const svg = v.querySelector(".zmap"), frame = box(svg), zones = [...svg.querySelectorAll(".zbg")].map(z => ({b: box(z), name: z.nextElementSibling.textContent, nb: box(z.nextElementSibling)})), clubs = [...svg.querySelectorAll("g[data-team]")].map(g => ({id: +g.dataset.team, b: box(g.querySelector("rect")), all: box(g)})), at = {};
      const inside = (a, b) => a[0] >= b[0] - 0.6 && a[1] >= b[1] - 0.6 && a[2] <= b[2] + 0.6 && a[3] <= b[3] + 0.6;
      clubs.forEach((c, i) => { const z = zones.filter(z => inside(c.b, z.b)); if (z.length !== 1) bad.push(`club ${c.id} in ${z.length} zones`); else at[c.id] = z[0].name; if (zones.some(z => hit(c.b, z.nb))) bad.push(`club ${c.id} on a zone name`); clubs.slice(i + 1).forEach(d => { if (hit(c.b, d.b)) bad.push(`clubs ${c.id} and ${d.id} overlap`); }); if (Math.min(c.b[2] - c.b[0], c.b[3] - c.b[1]) < 37) bad.push("tap area"); });
      zones.forEach(z => { if (z.nb[0] - z.b[0] < 5 || z.b[2] - z.nb[2] < 5 || z.nb[1] < z.b[1]) bad.push(`${z.name} tight`); }); const list = {}; v.querySelectorAll(".zrow").forEach(r => r.querySelectorAll("button").forEach(b => { list[b.dataset.team] = r.querySelector("h3 i").textContent; if (b.offsetHeight < 40) bad.push("list tap area"); }));
      __t.D.teams.forEach(t => { if (!at[t.id] || at[t.id] !== list[t.id]) bad.push(`${t.short}: map ${at[t.id]}, list ${list[t.id]}`); });
      // the zone each club belongs in, worked out here from the data
      const form = svg.getAttribute("aria-label").startsWith("Form"); __t.D.teams.forEach(t => { const r = t.results.slice(-4), x = t.xgf ? r.reduce((s, m) => s + m[3], 0) / (r.length || 1) / t.xgf : 1, want = form ? (t.att_score >= 50 ? x >= 1.08 ? "Strong and hot" : x > 0.92 ? "Strong, steady" : "Strong, in a dip" : x >= 1.08 ? "Weak but hot" : x > 0.92 ? "Weak, steady" : "Weak and cold") : t.att_score >= 55 ? t.def_score >= 55 ? "Pick from both" : "Attackers only" : t.def_score >= 55 ? "Defenders only" : "Mostly avoid"; if (list[t.id] !== want) bad.push(`${t.short} should be ${want}`); });
      if (svg.getAttribute("role") !== "img" || !svg.getAttribute("aria-label") || svg.querySelector("[tabindex]")) bad.push("not marked as an image"); if (document.documentElement.scrollWidth > innerWidth || frame[2] > innerWidth) bad.push("sideways"); if (/NaN|undefined/.test(svg.outerHTML)) bad.push("NaN"); return {n: clubs.length, bad}; });
    for (const [k, f] of Object.entries(MAPS)){ await pg.evaluate(([b, f]) => { const d = JSON.parse(b); d.teams.forEach(eval(f)); __t.setData(d); __t.render(); }, [base, `(${f})`]);
      for (const w of [320, 390, 604, 1280]){ await pg.setViewportSize({width: w, height: 844}); for (const v of ["quality", "map"]){ await pg.evaluate(v => { __t.state.teamView = v; __t.render(); }, v); const r = await look(); check(`${v} map, ${k}, ${w} wide: shirts apart, in their zones, same as the list`, r.n === 20 && !r.bad.length, r.bad.slice(0, 4).join("; ")); } } }
    await pg.setViewportSize({width: 390, height: 844}); await pg.waitForFunction(() => { const m = document.querySelector(".zmap"); return m && +m.dataset.w === 358; }, null, {timeout: 5000}).then(() => check("turning the phone draws the map again", true), () => check("turning the phone draws the map again", false));
    await pg.evaluate(b => { __t.setData(JSON.parse(b)); __t.render(); }, base); await go("quality");
    for (const s of ['.zmap g[data-team="1"]', '.zrow button[data-team="1"]']){ await pg.tap(s); await pg.waitForSelector("#sheet[open]"); check(`tapping ${s.slice(0, 5)} opens the club`, /Arsenal/.test(await pg.locator("#sheetTitle, #sheetBody h2").first().innerText())); await pg.evaluate(() => __t.closeSheet()); await pg.waitForSelector("#sheet[open]", {state: "detached"}); }
    await go("map"); await pg.tap("[data-maphelp]"); await pg.waitForSelector("#sheet[open]"); check("map help opens", /heating up/.test(await pg.locator("#sheetBody").innerText())); check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close(); },
  async "minutes check"(){
    const ST = "fpllab.mincheck.v1", MS = "fpllab.mins.v1", home = p => p.evaluate(() => { location.hash = "#week"; }).then(() => p.waitForSelector("[data-mckopen]"));
    // only the owner sees any of it. A team loaded: squad 2 owns Palmer, whose minutes are uncertain. Someone's minutes were set by hand in an older version
    const D0 = JSON.parse(DATA), own = D0.players.find(p => p.n === "Haaland").id, mine = {[own]: {m: 60, all: true}};
    const OW = {"fpllab.owner.v1": "1"}, pg = await open(1, {}, {...OW, [MS]: JSON.stringify(mine)}); pg.setDefaultTimeout(8000);
    check("minutes set by hand in an older version are cleared and no longer count", await pg.evaluate(([o, k]) => !__t.MINS[o] && localStorage.getItem(k) === "{}" && !__t.P[o].edited && __t.P[o].ep[0] === __t.D.players.find(p => p.id === o).ep_raw[0], [own, MS]));
    const r0 = await pg.evaluate(() => { const l = __t.minCheckRows(), S = new Set(__t.state.squad.ids); return {n: l.length, first: S.has(l[0].p.id), order: l.map(x => x.tier).join(), sure: l.filter(x => x.s < 0.05 || x.s > 0.95).length}; });
    check("a short list, your squad first, nobody whose minutes are settled", r0.n > 3 && r0.n <= 8 && r0.first && !r0.sure && !/rest.*squad|plan.*squad|rest.*plan/.test(r0.order), JSON.stringify(r0));
    check("the Squad page links to it", await pg.locator("#view [data-mckopen]").count() === 1);
    // solve first, so there's a plan to drop
    await pg.evaluate(() => __t.runSolve()); await solved(pg); const had = await pg.evaluate(() => !!__t.state.exact && !!__t.R.result);
    await home(pg); check("one card on Home within two days of the deadline", await pg.locator("#view [data-mckopen]").count() === 1);
    await pg.tap("#view [data-mckopen]"); await pg.waitForSelector(".mckl"); const row = i => pg.locator(".mckr").nth(i), id = +(await row(0).getAttribute("data-mckrow")), n = await pg.locator(".mckr").count();
    const say = () => pg.locator(".mckp b").innerText(), pts = i => pg.evaluate(i => [__t.P[i].ep[0], __t.P[i].ep[1], __t.P[i].cap], i), was = await pts(id);
    check("nothing is checked to begin with", await say() === `0 of ${n} checked`); check("it says answers count on this device, for this week", /count on this device straight away, for GW17 only/.test(await pg.locator("#sheetBody").innerText()));
    const small = await pg.$$eval("#sheetBody button", b => b.filter(x => x.offsetHeight < 44).map(x => x.innerText + x.offsetHeight)); check("every button is at least 44px tall", !small.length, small.join());
    const ownP = await pg.evaluate(i => __t.mckOwn(__t.P[i]), id), mid = Math.floor((45 + ownP[1]) / 2 + 0.5);
    for (const [a, m] of [["start", 0], ["half", mid], ["bench", 0], ["out", 0]]){
      const b = row(0).locator(`[data-mckset="${a}"]`), shown = (await b.locator("small").innerText()).split(" ")[0]; await b.tap(); await pg.waitForSelector(`.mckr.on[data-mckrow="${id}"]`); const now = await pts(id), e = await pg.evaluate(i => __t.MINS[i], id);
      check(`${a}: his points become what the button said, this week only, and his captain score follows`, now[0].toFixed(1) === shown && now[1] === was[1] && now[2] === now[0] && !e.all && e.mc === 17 && (!m || e.m === m), JSON.stringify([shown, now, was, e]));
      if (a === "start") check("the plan made before has gone, and the Squad page says why", had && await pg.evaluate(() => !__t.state.exact && !__t.R.result && /minutes/.test(__t.state.planNote)));
      if (a !== "out"){ await pg.tap(`[data-mckundo="${id}"]`); await pg.waitForSelector(`[data-mckrow="${id}"] [data-mckset]`); check(`${a}: undo puts him back`, (await pts(id)).join() === was.join() && await pg.evaluate(i => !__t.MINS[i], id)); } }
    check("out: no points, and never the captain", (await pts(id))[0] === 0 && await pg.evaluate(i => { const c = __t.captainPair(); return c.best.id !== i && c.vice.id !== i; }, id));
    const other = +(await row(1).getAttribute("data-mckrow")), o0 = await pts(other); await row(1).locator('[data-mckset="left"]').tap(); await pg.waitForSelector(`.mckr.on[data-mckrow="${other}"]`);
    check("leave as is counts as checked and changes nothing", await say() === `2 of ${n} checked` && (await pts(other)).join() === o0.join() && await pg.evaluate(i => !__t.MINS[i], other));
    check("the list stays the same after answers", await pg.locator(".mckr").count() === n && +(await row(0).getAttribute("data-mckrow")) === id); check("the focus stays on his row", await pg.evaluate(i => document.activeElement.dataset.mckundo === String(i), other));
    await pg.locator("#sheet [data-close]").tap(); await pg.waitForFunction(() => !document.querySelector("#sheet").open); check("Home shows the progress", (await pg.locator("#view [data-mckopen]").innerText()).includes(`2 of ${n} checked`));
    // reload: remembered
    const keep = await pg.evaluate(k => [localStorage.getItem(k[0]), localStorage.getItem(k[1])], [ST, MS]); await pg.reload(); await pg.waitForFunction(() => window.__t && __t.D); const r1 = await pg.evaluate(i => ({a: __t.minCheckRows().filter(x => x.done).length, ep: __t.P[i].ep[0]}), id); check("remembered after a reload", r1.a === 2 && r1.ep === 0, JSON.stringify([r1, keep]));
    // his news changes: asked again, while the correction still counts
    const r2 = await pg.evaluate(i => { const p = __t.P[i], o = [p.st, p.news, p.av[0]]; p.st = "d"; p.news = "Knock - 75% chance of playing"; p.av[0] = 0.75; __t.openMinCheck(); const el = document.querySelector(`[data-mckrow="${i}"]`), x = {txt: el.innerText, open: !el.classList.contains("on")}; [p.st, p.news, p.av[0]] = o; __t.closeSheet(); return x; }, id);
    check("news since you answered puts him back on the list", r2.open && /news has changed/.test(r2.txt) && /75% chance of playing/.test(r2.txt), JSON.stringify(r2));
    // the next gameweek's numbers arrive: the answers go
    const r3 = await pg.evaluate(([i, k]) => { const d = JSON.parse(JSON.stringify(__t.D)); d.meta.gws = d.meta.gws.map(g => g + 1); d.meta.generated = "2026-12-28T08:00+00:00"; __t.setData(d); return {mc: __t.MINS[i], st: localStorage.getItem(k), saved: localStorage.getItem("fpllab.mins.v1"), done: __t.minCheckRows().filter(x => x.done).length, edited: __t.P[i].edited}; }, [id, ST]);
    check("a new gameweek clears the answers", !r3.mc && r3.saved === "{}" && r3.done === 0 && !r3.edited, JSON.stringify(r3));
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
    // no team, nobody doubtful, more than two days out, and after the deadline
    const p2 = await open(0, {ids: []}, OW); p2.setDefaultTimeout(8000); await p2.evaluate(() => { __t.D.my = null; __t.state.squad.ids = []; __t.render(); }); await home(p2); await p2.tap("#view [data-mckopen]"); const t2 = await p2.locator("#sheetBody").innerText(); check("no team: popular players only", /Popular or high-scoring/i.test(t2) && !/your squad\n/i.test(t2) && await p2.locator(".mckr").count() === 8, t2.slice(0, 200));
    const r4 = await p2.evaluate(() => { __t.D.players.forEach(p => { p.p60 = 0.97; p.st = "a"; p.av[0] = 1; p.summary = ""; p.form = (p.form || []).map(r => { r[7] = 1; return r; }); }); __t.render(); return {card: document.querySelectorAll("#view [data-mckopen]").length, txt: (__t.openMinCheck(), document.querySelector("#sheetBody").innerText)}; }); check("nobody doubtful: no card, and the sheet says so", !r4.card && /Nobody to check for GW17/.test(r4.txt), JSON.stringify(r4)); check("no page errors", !p2.errs.length, p2.errs.join()); await p2.context().close();
    const p3 = await open(1, {}, OW, "2026-12-24T09:00:00Z"); await p3.evaluate(() => { location.hash = "#week"; }); await p3.waitForTimeout(300); check("no card on Home more than two days before", await p3.locator("#view [data-mckopen]").count() === 0);
    const r5 = await p3.evaluate(() => { __t.openMinCheck(); const D0 = Date, off = Date.parse("2026-12-26T11:05:00Z") - Date.now(); window.Date = class extends D0 { constructor(...a){ if (a.length) super(...a); else super(D0.now() + off); } static now(){ return D0.now() + off; } };
      const b = document.querySelector('[data-mckset="out"]'), id = +b.dataset.mckid, ep = __t.P[id].ep[0]; b.click(); __t.render(); return {same: __t.P[id].ep[0] === ep && !__t.MINS[id], txt: document.querySelector("#sheetBody").innerText, btn: document.querySelectorAll("[data-mckset]").length, links: document.querySelectorAll("#view [data-mckopen]").length}; });
    check("deadline passes with the list open: nothing changes and it says so", r5.same && !r5.btn && /deadline has passed/.test(r5.txt) && !r5.links, JSON.stringify(r5)); check("no page errors", !p3.errs.length, p3.errs.join()); await p3.context().close();
    // everyone else: no card, no link, no sheet, and answers left from before are cleared
    const old = {[own]: {m: 0, p: 0, mc: 17, a: "out", n: "x"}}, p4 = await open(1, {}, {[MS]: JSON.stringify(old), [ST]: JSON.stringify({gw: 17, left: {1: "x"}, plan: []})}); p4.setDefaultTimeout(8000);
    const v = await p4.evaluate(async ([o, k, s]) => { const out = {squad: document.querySelectorAll("[data-mckopen]").length, mins: Object.keys(__t.MINS).length, kept: [localStorage.getItem(k), localStorage.getItem(s)], ep: __t.P[o].ep[0] > 1 && !__t.P[o].edited}; location.hash = "#week"; await new Promise(r => setTimeout(r, 400)); out.home = document.querySelectorAll("[data-mckopen]").length; __t.openMinCheck(); out.sheet = document.querySelector("#sheet").open; return out; }, [own, MS, ST]);
    check("visitors see no Minutes check anywhere, and old answers are gone", !v.squad && !v.home && !v.sheet && !v.mins && v.kept[0] === "{}" && v.kept[1] === null && v.ep, JSON.stringify(v));
    const sheets = await p4.evaluate(async o => { location.hash = "#squad"; await new Promise(r => setTimeout(r, 400)); const id = __t.state.squad.ids[5]; document.querySelector(`[data-pitch="${id}"]`).click(); const a = document.querySelector("#sheetBody").innerText; let b = ""; for (const t of ["overview", "matches", "fixtures", "stats"]){ __t.state.ptabFor = id; __t.state.ptab = t; __t.openPlayer(id); b += document.querySelector("#sheetBody").textContent; } return [a, b, document.querySelectorAll("[data-minset],#minsr").length]; }, own);
    check("nowhere to set minutes: not on the pitch sheet, not on his page", !/Expected minutes|Custom mins/.test(sheets[0]) && !/Your minutes|Custom min/i.test(sheets[1]) && !sheets[2], sheets[0]); check("no page errors", !p4.errs.length, p4.errs.join()); await p4.context().close();
  },
  async "minutes checked by hand"(){
    // the owner's switch: #owner, off again in Settings, or five taps on the version number (an iPhone home-screen app has no address bar)
    const pg = await open(1); pg.setDefaultTimeout(8000); const sheet = () => pg.locator("#sheetBody").innerText(), openIt = () => pg.evaluate(() => __t.openMinCheck()), shut = async () => { await pg.locator("#sheet [data-close]").first().tap(); await pg.waitForFunction(() => !document.querySelector("#sheet").open && !(history.state && history.state.sheet)); };
    await openIt(); check("nothing opens without the owner's switch", !await pg.evaluate(() => document.querySelector("#sheet").open));
    await pg.evaluate(() => { location.hash = "#owner"; }); await pg.waitForSelector('[data-ownerset="0"]'); check("#owner turns it on, lands on Settings and is remembered", await pg.evaluate(() => location.hash === "#settings" && localStorage.getItem("fpllab.owner.v1") === "1"));
    await pg.tap('[data-ownerset="0"]'); check("and off again", await pg.evaluate(() => !localStorage.getItem("fpllab.owner.v1") && !document.querySelector("[data-ownerset]")));
    await pg.evaluate(() => { document.querySelector('[data-fold="set-version"]').open = true; }); for (let i = 0; i < 5; i++) await pg.tap("[data-ownertap]"); check("five taps on the version turn it on too", await pg.evaluate(() => localStorage.getItem("fpllab.owner.v1") === "1"));
    // answer two, add one by name, send
    await openIt(); check("nothing to send yet", /you can send it to everyone/.test(await sheet()) && !await pg.locator("[data-mcksent]").count());
    const ids = await pg.$$eval(".mckr", l => l.map(x => +x.dataset.mckrow)); await pg.tap(`[data-mckrow="${ids[0]}"] [data-mckset="start"]`); await pg.tap(`[data-mckrow="${ids[1]}"] [data-mckset="out"]`);
    await pg.fill("#mckq", "gross"); await pg.tap("#mckres [data-mckadd]"); const added = await pg.evaluate(() => __t.D.players.find(p => p.n === "Groß").id); await pg.tap(`[data-mckrow="${added}"] [data-mckset="bench"]`);
    const link = async () => new URL(await pg.locator("[data-mcksent]").getAttribute("href")), u = await link();
    check("the button opens a filled-in issue in the right place", u.origin + u.pathname === "https://github.com/vantage-tv/fpl-lab/issues/new" && u.searchParams.get("title") === "Minutes check: GW17 (3 players)" && u.href.length < 8000, u.href);
    // the script that reads it agrees with the app on the format, the minutes and the mark for each player's news
    const py = body => JSON.parse(require("child_process").execFileSync("python3", ["-c", `import json,sys; sys.path.insert(0, sys.argv[1]); import minutes_check as M; x = json.load(sys.stdin)
try: gw, rows = M.parse(x["body"]); print(json.dumps([gw, [[r[0], r[1], r[2], r[3] == M.minutes_for(x["pos"][str(r[0])][0], r[2]), r[4] == M.mark(*x["pos"][str(r[0])][1:])] for r in rows]]))
except M.Refused as e: print(json.dumps(str(e)))`, path.join(__dirname, "..", "engine")], {input: JSON.stringify({body, pos: Object.fromEntries(JSON.parse(DATA).players.map(p => [p.id, [p.pos, p.st, p.news]]))})}).toString());
    const got = py(u.searchParams.get("body")); check("minutes_check.py reads it back the same", got[0] === 17 && got[1].length === 3 && got[1].every(r => r[3] && r[4]) && got[1].some(r => r[0] === added && r[1] === "Groß" && r[2] === "bench"), JSON.stringify(got));
    const marks = await pg.evaluate(() => { const p = __t.D.players.filter(p => p.news).slice(0, 60); return p.map(x => [x.id, __t.mckMark(x)]); }), all = Object.fromEntries(JSON.parse(DATA).players.map(p => [p.id, p]));
    const theirs = JSON.parse(require("child_process").execFileSync("python3", ["-c", "import json,sys; sys.path.insert(0, sys.argv[1]); import minutes_check as M; print(json.dumps([M.mark(*x) for x in json.load(sys.stdin)]))", path.join(__dirname, "..", "engine")], {input: JSON.stringify(marks.map(m => [all[m[0]].st, all[m[0]].news]))}).toString());
    check("both make the same mark for every kind of news", marks.length > 20 && marks.every((m, i) => m[1] === theirs[i]));
    const half = await pg.evaluate(() => __t.D.players.filter(p => p.p60 != null && !p.hand).slice(0, 80).flatMap(p => ["start", "half", "bench", "out"].map(a => [a, p.pos, ...__t.mckOwn(p), __t.mckHalf(p, a)])));
    const eng = JSON.parse(require("child_process").execFileSync("python3", ["-c", "import json,sys; sys.path.insert(0, sys.argv[1]); import minutes_check as M; print(json.dumps([M.halfway(*x[:4]) for x in json.load(sys.stdin)]))", path.join(__dirname, "..", "engine")], {input: JSON.stringify(half)}).toString());
    check("an answer counts halfway to our own estimate, the same in the app and the engine", half.length === 320 && half.every((x, i) => x[4].m === eng[i].m && Math.abs(x[4].p - eng[i].p60) < 0.0011), JSON.stringify(half.map((x, i) => [...x, eng[i]]).filter(x => x[4].m !== x[5].m).slice(0, 5)));
    check("Starts never lowers a player we already expected to start", await pg.evaluate(() => __t.D.players.filter(p => p.p60 > 0.85 && p.st === "a").every(p => __t.mckHalf(p, "start").m >= __t.weekMins(p) && __t.mckHalf(p, "start").p >= __t.mckOwn(p)[0])));
    const small = await pg.$$eval("#sheetBody button,#sheetBody a,#sheetBody input", b => b.filter(x => x.offsetHeight && x.offsetHeight < 44).map(x => x.innerText + x.offsetHeight)); check("everything to tap is at least 44px tall", !small.length, small.join()); check("no sideways scrolling", await pg.evaluate(() => document.querySelector("#sheetBody").scrollWidth <= document.querySelector("#sheetBody").clientWidth + 1));
    await pg.evaluate(() => { const a = document.querySelector("[data-mcksent]"); a.addEventListener("click", e => e.preventDefault()); a.click(); }); await pg.waitForFunction(() => /Opened on GitHub/.test(document.querySelector("#sheetBody").innerText)); check("afterwards it says what to do on GitHub", /Once you’ve created the issue/.test(await sheet()));
    // news changes after an answer: left behind, and said so
    const st = await pg.evaluate(i => { const p = __t.P[i], o = [p.st, p.news, p.av[0]]; p.st = "d"; p.news = "Knock - 75% chance of playing"; p.av[0] = 0.75; __t.openMinCheck(); const x = [document.querySelector("#sheetBody").innerText, new URL(document.querySelector("[data-mcksent]").href).searchParams.get("body")]; [p.st, p.news, p.av[0]] = o; return x; }, added); check("an answer older than his news isn't sent", /Not sent, because the news has changed since you answered: Groß/.test(st[0]) && !/Groß/.test(st[1]), st[0]);
    // the data comes back with the answers in it
    const back = await pg.evaluate(ids => { const d = JSON.parse(JSON.stringify(__t.D)); d.players.forEach(p => { if (p.ep_orig){ p.ep = p.ep_orig; delete p.ep_orig; } const i = ids.indexOf(p.id); if (i < 0) return; const a = ["start", "out", "bench"][i], m = a === "start" ? [0, 90, 85, 80, 75][p.pos] : a === "bench" ? 15 : 0, was = p.ep[0];
      p.hand = {a, m, p60: a === "start" ? 0.95 : 0, p1: 0.05, at: "2026-12-24T12:05:00Z", model: {p60: 0.5, m: 48, ep: was}}; p.ep[0] = a === "out" ? 0 : was + 0.5; p.summary = `In plain terms: he plays. Minutes checked by hand on 24 Dec: he should start, so we count ${m} minutes.`; }); d.meta.generated = "2026-12-24T12:10+00:00"; d.meta.hand = {n: 3, off: []}; window.__d = d; __t.setData(d); __t.openMinCheck(); return document.querySelector("#sheetBody").innerText; }, [ids[0], ids[1], added]);
    check("once they're on the site it says so and there's nothing to send", /All 3 answers are on the site now/.test(back) && !await pg.locator("[data-mcksent]").count(), back.slice(0, 400));
    await pg.tap(`[data-mckundo="${added}"]`); const u2 = await link(); check("taking one off sends the list without him", py(u2.searchParams.get("body"))[1].length === 2 && /Comes off the site: Groß/.test(await sheet()) && /The site has him as “Bench” until/.test(await sheet()), await sheet());
    await pg.evaluate(() => { localStorage.setItem("fpllab.mins.v1", "{}"); }); const other = await pg.evaluate(() => { Object.keys(__t.MINS).forEach(k => delete __t.MINS[k]); __t.setData(JSON.parse(JSON.stringify(window.__d))); __t.openMinCheck(); return [document.querySelectorAll(".mckr.on").length, document.querySelector("#sheetBody").innerText]; }); check("a phone without the answers still lists what's on the site", other[0] === 2 && /on the site now/.test(other[1]), JSON.stringify(other));
    for (const i of [ids[0], ids[1]]) await pg.tap(`[data-mckundo="${i}"]`); const u3 = await link(); check("taking everyone off sends an empty list on purpose", /\nnone\n/.test(u3.searchParams.get("body")) && py(u3.searchParams.get("body"))[1].length === 0 && /Take all 3 answers off/.test(await sheet()));
    // turned off: answers on this device go with it, and everyone else sees only what's on the site
    const mine = await pg.evaluate(ids => __t.P[ids[0]].ep_orig ? __t.P[ids[0]].ep_orig[0] : __t.P[ids[0]].ep[0], ids); await pg.tap(`[data-mckrow="${ids[0]}"] [data-mckset="bench"]`); check("an answer counts here at once", await pg.evaluate(i => __t.P[i].edited, ids[0]));
    await shut(); await pg.evaluate(() => { location.hash = "#settings"; }); await pg.waitForSelector('[data-ownerset="0"]'); await pg.tap('[data-ownerset="0"]');
    check("turning it off clears the answers on this device", await pg.evaluate(([i, e]) => !Object.keys(__t.MINS).length && !__t.P[i].edited && __t.P[i].ep[0] === e && localStorage.getItem("fpllab.mins.v1") === "{}" && !localStorage.getItem("fpllab.mincheck.v1"), [ids[0], mine]));
    const v = await pg.evaluate(([a, b]) => { const out = {}; __t.openPlayer(a); out.page = document.querySelector("#sheetBody").innerText; out.play = __t.play60(__t.P[a]); out.ms = __t.minutesSecurity(__t.P[b]).level; out.links = document.querySelectorAll("[data-mckopen]").length; return out; }, ids);
    check("his page says it was checked by hand, once, and what the model alone had", /Our model alone had 48 minutes/.test(v.page) && (v.page.match(/Minutes checked by hand/gi) || []).length === 1, v.page.slice(0, 600)); check("the 60-minute chance is the checked one", v.play === 0.95 && v.ms !== "green");
    check("no Minutes check for visitors", !v.links);
    const home = await pg.evaluate(async i => { [...document.querySelectorAll("#sheet [data-close]")].pop().click(); await new Promise(r => setTimeout(r, 400)); __t.P[i].hand.a = "out"; location.hash = "#week"; await new Promise(r => setTimeout(r, 500)); return [document.querySelector("#view").innerText, __t.P[i].n]; }, ids[0]);
    check("Home warns about a player of yours checked as out", home[0].includes(`${home[1]} not expected to play`), home[1]);
    const outP = await pg.evaluate(i => { const p = __t.P[i]; p.st = "a"; p.ep[0] = 0; p.fpl_ep = 5; __t.openPlayer(i); const t = document.querySelector("#sheetBody").textContent, w = p.news, k = [__t.sendKey([{p, a: "out"}])]; p.news = "Knock"; k.push(__t.sendKey([{p, a: "out"}])); p.news = w; return [t, k, __t.vsFplView().includes(`data-open="${i}"`)]; }, ids[0]);
    check("a player checked as out: nothing about his match, and no record of ours claimed for the gap with FPL", !/This week .+ goes |This week .+ plays |0\.00 xG|typical week can miss|FPL’s figure for him|Plays every week|Good match this week/.test(outP[0]) && !outP[2], outP[0].slice(0, 900));
    check("the same answer after new news is a new list to send", outP[1][0] !== outP[1][1]);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
  },
};
(async () => {
  browser = await chromium.launch(); const t0 = Date.now();
  for (const [i, [name, run]] of Object.entries(GROUPS).entries()){ if (!name.includes(only) || (part && i % part[1] !== part[0] - 1)) continue; const t = Date.now(), f = fail; try { await run(); } catch(e){ fail++; console.log(`  FAIL ${name} stopped: ${e.stack}`); } console.log(`${fail === f ? "ok  " : "BAD "} ${name} (${((Date.now() - t) / 1000).toFixed(1)}s)`); }
  await browser.close(); console.log(`${pass} checks passed, ${fail} failed, ${((Date.now() - t0) / 1000).toFixed(0)}s`); process.exit(fail ? 1 : 0);
})();
