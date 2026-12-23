// Checks for the planner: free transfers, drafts, chips and the solver. Run it from anywhere, about a minute (FULL=1 adds a longer solver comparison, about seven):
//   NODE_PATH=$(npm root -g) node tests/planner.test.js        (needs Playwright with Chromium; no server, no internet)
//   node tests/planner.test.js draft                           (only the groups whose name contains “draft”)
// It opens site/index.html with saved data (tests/fixtures: GW17 of 2026/27, two real squads and 48 real transfer
// histories with every name and ID taken out) and checks each plan against FPL's rules with its own code, not the app's.
const {chromium, devices} = require("playwright"), fs = require("fs"), path = require("path"), zlib = require("zlib");
const SITE = process.env.SITE || path.join(__dirname, "..", "site"), FX = path.join(__dirname, "fixtures");
const DATA = zlib.gunzipSync(fs.readFileSync(path.join(FX, "data-gw17.json.gz"))), SQUADS = JSON.parse(fs.readFileSync(path.join(FX, "squads.json"))), HIST = JSON.parse(fs.readFileSync(path.join(FX, "histories.json")));
const TYPES = {html: "text/html; charset=utf-8", js: "text/javascript", json: "application/json", wasm: "application/wasm", css: "text/css", png: "image/png", woff2: "font/woff2"};
const only = process.argv[2] || "";
let pass = 0, fail = 0;
const check = (name, ok, detail = "") => { if (ok) pass++; else { fail++; console.log(`  FAIL ${name}${detail ? ": " + detail : ""}`); } };

// the app's own functions, reachable from here (added to the copy the browser gets, never to the file)
const HOOK = `window.__t = {get state(){ return state; }, get R(){ return RULES; }, get plans(){ return PLANS; }, get D(){ return D; }, get P(){ return P; }, get GWS(){ return GWS; }, get LONG(){ return LONG; },
  get MK(){ return MK; }, EPW, solveExact, startPoint, solveChips, replayDraft, draftState, draftIdsAt, draftMoves, draftChange, addDraftMove, pruneMoves, undoDraftChange, applyPlanToDraft, putPlanOnPitch, planOnPitch, planSig, guardPlan, setChip, chipAt, chipHalf,
  planTotal, saveRules, setRule, switchPlan, newPlan, tidyPlans, teamFromApi, sellPriceOf, ftCount, runSolve, startSure, blankPlan, planN, setAhead, applyMyTeam, newHighs, solveData, workersOff(on){ WORKERS = !on; }, get workers(){ return WORKERS; }, get jobs(){ return JOBS.size; }, stopSolve, planSaleNote,
  record(){ const j = solveJob, out = []; solveJob = async (d, lim, live) => { const r = await j(d, lim, live); out.push({d, r}); return r; }; return () => { solveJob = j; return out; }; },
  applyMyTeam, syncMyTeam, correctStoredFt, attachMine, openMade, saveMade, undoMade, moveDecision, planChip, saveSquad, render, prep, loadHighs,
  timeouts(f){ const n = newHighs, w = WORKERS; WORKERS = false; newHighs = async () => { const h = await n(); return {solve: (lp, o) => f(h, lp, o)}; }; return () => { newHighs = n; WORKERS = w; }; }};`;
const HTML = fs.readFileSync(path.join(SITE, "index.html"), "utf8").replace(/\}\)\(\);\s*<\/script>\s*<\/body>/, m => HOOK + m);

let browser;
async function open(team = 0, squad = {}, store = {}){
  const s = SQUADS[team], ctx = await browser.newContext({...devices["iPhone 13"], serviceWorkers: "block"});
  await ctx.route("**/*", r => { const u = new URL(r.request().url()); if (u.host !== "localhost:8777") return r.abort();
    const p = u.pathname === "/" ? "/index.html" : u.pathname, f = path.join(SITE, p);
    if (p === "/index.html") return r.fulfill({body: HTML, contentType: TYPES.html});
    if (p === "/data.json") return r.fulfill({body: DATA, contentType: TYPES.json});
    if (p === "/live.json" || !fs.existsSync(f)) return r.fulfill({status: 404, body: ""});
    return r.fulfill({body: fs.readFileSync(f), contentType: TYPES[f.split(".").pop()] || "application/octet-stream"}); });
  const init = {"fpllab.guide.v1": "1", "fpllab.squad.v1": JSON.stringify(Object.assign({ids: s.ids, bank: s.bank, ft: 2, chips: {wildcard: false, freehit: false, bboost: false, "3xc": false}}, squad)), ...store};
  await ctx.addInitScript(o => { if (!localStorage.getItem("fpllab.guide.v1")) Object.entries(o).forEach(([k, v]) => localStorage.setItem(k, v)); }, init);
  const pg = await ctx.newPage(); pg.errs = []; pg.on("pageerror", e => pg.errs.push(e.message));
  await pg.goto("http://localhost:8777/#squad"); await pg.waitForFunction(() => window.__t && __t.D, null, {timeout: 20000});
  await pg.evaluate(s => { __t.D.my = {id: 9, gw: 16, ids: s.ids, sell: s.sell, bank: s.bank, ft: 2, chips: {}, chips_used: [], picks: []}; __t.saveRules(); __t.render(); }, s); return pg;
}
const ALL = {wildcard: true, freehit: true, bboost: true, "3xc": true};
const solved = pg => pg.waitForFunction(() => !__t.state.solving, null, {timeout: 90000});

// FPL's rules, written out separately from the app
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
    const near = await pg.evaluate(() => { const t = __t; return [t.state.exact && t.state.exact.steps[1].chip, t.R.chips.tc, t.state.sure && t.state.exact.start].join("|"); }); check("planning a chip solves with it", near === "tc|18|0", near);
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
    const pg = await open(1, {ft: 4, chips: ALL}), wait = (f, a) => pg.waitForFunction(f, a, {timeout: 90000}), squadTab = p => p.evaluate(() => { location.hash = "#squad"; }).then(() => p.waitForSelector(".solvebar"));
    await squadTab(pg); await pg.evaluate(() => { __t.R.H = 6; __t.saveRules(); __t.render(); let last = performance.now(); window.__gap = 0; setInterval(() => { const n = performance.now(); __gap = Math.max(__gap, n - last); last = n; }, 10); __t.runSolve(); });
    await wait(() => __t.jobs > 0); const s = await pg.evaluate(() => { const b = document.querySelector("[data-solvestop]"), ok = !!b && document.querySelector(".solvebar [data-solve]").disabled; b.click(); return [ok, __t.jobs, !__t.state.solving, !document.querySelector(".solvebar [data-solve]").disabled].join(); });
    await pg.waitForTimeout(400); check("Stop ends the solve at once", s.startsWith("true") && s.endsWith("true,true") && await pg.evaluate(() => __t.jobs === 0), s);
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
    await pg.evaluate(() => { location.hash = "#squad"; }); await pg.waitForSelector(".askrow"); check("What should I do? is above the pitch", /What should I do\?.*Best plan over \d+ weeks/.test(await text(".askrow")) && await pg.evaluate(() => document.querySelector(".askrow").compareDocumentPosition(document.querySelector(".pitch")) === 4));
    await pg.evaluate(() => { __t.R.H = 6; __t.saveRules(); __t.render(); }); await tap(".askrow [data-solve]"); await solved(pg);
    const r = await pg.evaluate(() => { const x = __t.state.exact, s0 = x.steps[0]; return {cap: s0.cap.n, buys: s0.buys.map(p => p.n), later: x.steps.slice(1).flatMap(s => s.buys).length, sold: s0.buys.filter(p => x.steps.slice(1).some(s => s.sells.includes(p))).length}; });
    const card = await text(".w1card"), row = await text(".askrow"); check("this squad gives a plan with moves now and later", r.buys.length > 0 && r.later > 0, JSON.stringify(r));
    check("the card and the line above the pitch name the captain and the buys", card.includes(`Captain ${r.cap} (`) && row.includes(`Captain ${r.cap}`) && r.buys.every(n => row.includes(n) && card.includes("About " + n)), row);
    check("gameweeks under the bars, and a short stay is explained", /GW17/.test(await text(".dbars")) && (card.match(/-week move: sold/g) || []).length === r.sold, card);
    check("plain words: no rolling, no fragile, and the gains are called optimistic", !/rolling|fragile|against waiting/.test(await text(".plancard")) && /Treat these gains as optimistic/.test(card));
    check("focus moves to the answer, and it’s announced", await pg.waitForFunction(() => document.activeElement.matches(".w1card h3") && /Plan ready/.test(document.querySelector("#announce").textContent), null, {timeout: 3000}).then(() => true, () => false));
    await tap("[data-planapply=week]"); check("this week alone goes on the pitch and the card stays", await pg.evaluate(n => __t.draftMoves().length === n && !!__t.state.exact, r.buys.length) && /GW17 is on your pitch/.test(await text(".w1card")));
    await tap('[data-planapply="1"]'); await pg.evaluate(() => { document.querySelector('[data-gwstep="1"]').click(); }); const mv = await text(".moves");
    check("then the whole plan, with one neutral label", await pg.evaluate(n => __t.draftMoves().length === n, r.buys.length + r.later) && !/now|Save the transfer|Marginal/i.test(mv) && (/No transfers/.test(mv) || /From the plan/.test(mv)), mv);
    const w = await pg.evaluate(() => { const t = __t, S = t.state.squad.ids, out = t.D.players.filter(p => p.pos === 4 && !S.includes(p.id)).sort((a, b) => b.ep6 - a.ep6), c = out[0], o = out[out.length - 1]; return [t.moveDecision(o, c, 0).w, t.moveDecision(o, c, 2).w, t.moveDecision(c, c, 2).w].join(); });
    check("one set of words, and never now for a later week", w === "Worth doing,Worth doing in GW19,No gain on its own", w);
    await tap("[data-alts]"); await pg.waitForFunction(() => __t.state.alts, null, {timeout: 90000}); check("Other plans pairs each sale with its buy", await pg.evaluate(() => __t.state.alts.length === 2 && document.querySelectorAll(".draft .wkmv").length === __t.state.alts.reduce((a, x) => a + x.res.steps[0].buys.length, 0)));
    const id = await pg.evaluate(() => __t.state.exact.steps[0].sells[0].id), see = () => pg.evaluate(id => [!!__t.planSaleNote(__t.D.players.find(p => p.id === id)), /See the plan/.test(__t.planSaleNote(__t.D.players.find(p => p.id === id)))].join(), id), s1 = await see(); await pg.evaluate(() => { __t.state.exact = null; }); const s2 = await see();
    check("no See the plan link once the plan isn’t loaded", s1 === "true,true" && s2 === "true,false", s1 + " " + s2);
    check("no page errors", !pg.errs.length, pg.errs.join()); await pg.context().close();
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
    const s = await pg.evaluate(async () => { const t = __t; t.R.H = 1; t.saveRules(); t.state.squad.ft = 5; t.runSolve(); while (t.state.solving) await new Promise(r => setTimeout(r, 50)); if (t.state.exact.alt && !t.state.exact.steps[0].buys.length) t.state.exact = t.state.exact.alt; let k = 0; const off = t.timeouts((h, lp, o) => ++k <= 2 ? h.solve(lp, o) : {Status: "Time limit reached", ObjectiveValue: Infinity, Columns: {}});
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
};
(async () => {
  browser = await chromium.launch(); const t0 = Date.now();
  for (const [name, run] of Object.entries(GROUPS)){ if (!name.includes(only)) continue; const t = Date.now(), f = fail; try { await run(); } catch(e){ fail++; console.log(`  FAIL ${name} stopped: ${e.stack}`); } console.log(`${fail === f ? "ok  " : "BAD "} ${name} (${((Date.now() - t) / 1000).toFixed(1)}s)`); }
  await browser.close(); console.log(`${pass} checks passed, ${fail} failed, ${((Date.now() - t0) / 1000).toFixed(0)}s`); process.exit(fail ? 1 : 0);
})();
