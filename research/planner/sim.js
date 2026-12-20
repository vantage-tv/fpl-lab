// Season simulation (run from this folder after proj6.py has written proj6.json) of the planner: each week solve, make week-one moves, score ACTUAL points. Usage: node sim.js <variant> <optsJSON> [nSquads]
const fs = require("fs");
const Factory = require(require("path").join(__dirname, "../../site/vendor/highs.js"));
const LP = require("./lp2.js");
const PJ = JSON.parse(fs.readFileSync("proj6.json"));
const variant = process.argv[2], extra = JSON.parse(process.argv[3] || "{}"), NSQ = +(process.argv[4] || 16);
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(2 * Math.PI * rnd());
// starting squad: 15 players, XI weighted 1, bench 0.1, noisy six-week values, £100m, 3 a club
function startLP(players, noise){
  const v = players.map(p => p.ep.reduce((a, b) => a + b, 0) * Math.exp(0.25 * noise[p.id]));
  const obj = [], cons = [], bins = [];
  players.forEach((p, i) => { obj.push(`+ ${v[i].toFixed(4)} x${i}`, `+ ${(0.1 * v[i]).toFixed(4)} s${i}`); bins.push(`x${i}`, `s${i}`); cons.push(`cx${i}: x${i} - s${i} <= 0`); });
  const sum = (f, n) => players.map((p, i) => f(p) ? `+ 1 ${n}${i}` : "").filter(Boolean).join(" ");
  const need = {1: 2, 2: 5, 3: 5, 4: 3}, xmin = {1: 1, 2: 3, 3: 2, 4: 1}, xmax = {1: 1, 2: 5, 3: 5, 4: 3};
  [1, 2, 3, 4].forEach(q => { cons.push(`sp${q}: ${sum(p => p.pos === q, "s")} = ${need[q]}`, `xa${q}: ${sum(p => p.pos === q, "x")} >= ${xmin[q]}`, `xb${q}: ${sum(p => p.pos === q, "x")} <= ${xmax[q]}`); });
  cons.push(`xn: ${sum(() => true, "x")} = 11`);
  cons.push(`bud: ${players.map((p, i) => `+ ${p.price} s${i}`).join(" ")} <= 100`);
  [...new Set(players.map(p => p.t))].forEach(t => cons.push(`cl${t}: ${sum(p => p.t === t, "s")} <= 3`));
  return `Maximize\n obj: ${obj.join(" ")}\nSubject To\n ${cons.join("\n ")}\nBinary\n ${bins.join(" ")}\nEnd`;
}
const USE = {gk: 0, s1: 0, s2: 0, s3: 0, weeks: 0};

const BG = 0.03, BS = [0.27, 0.08, 0.01];
function bestXI(sq, i){
  const by = pos => sq.filter(p => p.pos === pos).sort((a, b) => (b.ep[i] || 0) - (a.ep[i] || 0));
  const gk = by(1), df = by(2), md = by(3), fw = by(4);
  const xi = [...gk.slice(0, 1), ...df.slice(0, 3), ...md.slice(0, 2), ...fw.slice(0, 1)];
  const rest = [...df.slice(3), ...md.slice(2), ...fw.slice(1)].sort((a, b) => (b.ep[i] || 0) - (a.ep[i] || 0));
  const cap = {2: 5, 3: 5, 4: 3}, cnt = {2: 3, 3: 2, 4: 1};
  for (const p of rest){ if (xi.length >= 11) break; if (cnt[p.pos] < cap[p.pos]){ xi.push(p); cnt[p.pos]++; } }
  const bench = sq.filter(p => !xi.includes(p));
  const top = Math.max(...xi.map(p => p.ep[i] || 0));
  return {xi, bench, total: xi.reduce((s, p) => s + (p.ep[i] || 0), 0) + top};
}
function teamVal(sq, i){
  const b = bestXI(sq, i), out = b.bench.filter(p => p.pos !== 1).sort((x, y) => (y.ep[i] || 0) - (x.ep[i] || 0));
  return b.total + b.bench.filter(p => p.pos === 1).reduce((s, p) => s + BG * (p.ep[i] || 0), 0) + out.reduce((s, p, k) => s + (BS[k] || 0) * (p.ep[i] || 0), 0);
}
function pairsOf(st){
  const pairs = [];
  [1, 2, 3, 4].forEach(pos => { const so = st.sells.filter(p => p.pos === pos).sort((a, b) => b.price - a.price), bu = st.buys.filter(p => p.pos === pos).sort((a, b) => b.price - a.price); so.forEach((o, j) => bu[j] && pairs.push([o, bu[j]])); });
  return pairs;
}
function moveGain(plan, H, o, c){
  let g = 0;
  for (let j = 0; j < H; j++){ const sq = plan.steps[j].squad; if (!sq.includes(c) || sq.includes(o)) continue; g += teamVal(sq, j) - teamVal(sq.map(p => p === c ? o : p), j); }
  return g;
}
function score(squad, xi, cap, act){
  USE.weeks++;
  const A = id => act[id] || [0, 0];
  const bench = squad.filter(p => !xi.includes(p)).sort((a, b) => (a.pos === 1) - (b.pos === 1) || b.ep[0] - a.ep[0]);
  let team = [...xi];
  const order = bench.filter(b => b.pos !== 1);
  const cnt = () => { const c = {1: 0, 2: 0, 3: 0, 4: 0}; team.forEach(p => c[p.pos]++); return c; };
  for (const p of xi){
    if (A(p.id)[1] > 0) continue;
    if (p.pos === 1){ const g = bench.find(b => b.pos === 1 && A(b.id)[1] > 0); if (g){ team = team.map(x => x === p ? g : x); bench.splice(bench.indexOf(g), 1); USE.gk++; } continue; }
    for (const b of bench.filter(b => b.pos !== 1)){
      if (A(b.id)[1] <= 0) continue;
      const c = cnt(); c[p.pos]--; c[b.pos]++;
      if (c[2] >= 3 && c[3] >= 2 && c[4] >= 1){ team = team.map(x => x === p ? b : x); bench.splice(bench.indexOf(b), 1); USE['s' + (order.indexOf(b) + 1)]++; break; }
    }
  }
  const byEp = [...xi].sort((a, b) => b.ep[0] - a.ep[0]);
  const capP = A(cap.id)[1] > 0 ? cap : (byEp.find(p => p !== cap && A(p.id)[1] > 0) || cap);
  return team.reduce((s, p) => s + A(p.id)[0], 0) + A(capP.id)[0];
}
(async () => {
  const res = {};
  for (const season of ["this", "last"]){
    const W = PJ[season].weeks, act = PJ[season].actual, ks = Object.keys(W).map(Number).sort((a, b) => a - b);
    const k0 = ks[0], P0 = W[k0].players.filter(p => p.st !== "u");
    res[season] = [];
    for (let s = 0; s < NSQ; s++){
      seed = 1000 + s * 7919 + (season === "last" ? 17 : 0);
      const noise = {}; P0.forEach(p => noise[p.id] = gauss());
      let highs = await Factory({locateFile: f => require("path").join(__dirname, "../../site/vendor", f)});
      const sol0 = highs.solve(startLP(P0, noise), {time_limit: 30});
      let squadIds = P0.filter((p, i) => sol0.Columns[`s${i}`].Primal > 0.5).map(p => p.id);
      let bank = 100 - P0.filter(p => squadIds.includes(p.id)).reduce((a, p) => a + p.price, 0), ft = 1;
      const last = {}; let total = 0, moves = 0, hitsTot = 0, gkMoves = 0, rolled = 0, blocked = 0; const log = [];
      for (const k of ks){
        const rows = W[k].players, byId = {}; rows.forEach(p => { byId[p.id] = p; last[p.id] = p; });
        const H = W[k].gws.length;
        const players = [...rows];
        squadIds.forEach(id => { if (!byId[id]){ const o = last[id]; const stub = {...o, st: "u", ep: Array(H).fill(0)}; players.push(stub); byId[id] = stub; } });
        const solveWith = async (more) => {
          for (const pool of [16, 14, 12]){
            try {
              highs = await Factory({locateFile: f => require("path").join(__dirname, "../../site/vendor", f)});
              const epAt = (p, t) => p.ep[t] || 0;
              const {lp, P} = LP.buildLP(Object.assign({players, squadIds, bank: Math.round(bank * 10) / 10, ft, H, epAt, capAt: epAt, pool, decay: 0.9, ftValue: 1.5, chips: {}, sellPrice: {}}, extra, more));
              const sol = highs.solve(lp, {time_limit: 15, mip_rel_gap: 0.005});
              if (!/Optimal|limit/i.test(sol.Status)) throw new Error(sol.Status);
              return LP.readPlan(sol, P, H, epAt);
            } catch (e) {}
          }
          return null;
        };
        let plan = await solveWith({});
        if (plan && extra.minMove){
          const block = [];
          let cap = null;
          for (let it = 0; it < (extra.iters || (extra.capIt ? 4 : 2)) && plan && plan.steps[0].buys.length; it++){
            const small = pairsOf(plan.steps[0]).filter(([o, c]) => { const g = moveGain(plan, H, o, c); return g < extra.minMove && !(extra.fundOk && g < 0 && plan.steps[0].buys.length > 1); }).map(([o, c]) => c.id);
            if (!small.length) break;
            block.push(...small); if (extra.capIt) cap = Math.min(cap == null ? 99 : cap, plan.steps[0].buys.length - small.length);
            const p2 = await solveWith(extra.capIt ? {blockAt0: block.slice(), maxN0: cap} : {blockAt0: block.slice()}); if (!p2) break; plan = p2; blocked += small.length;
          }
        }
        if (plan && extra.minProfit && plan.steps[0].buys.length){
          const roll = await solveWith({noBuyAt0: true});
          if (roll && plan.objective - roll.objective < extra.minProfit){ plan = roll; rolled++; }
        }
        if (!plan){ // fall back: no moves, best XI by projection
          const sq = squadIds.map(id => byId[id]); const xi = sq.filter(p => p.pos === 1).sort((a, b) => b.ep[0] - a.ep[0]).slice(0, 1);
          const out = sq.filter(p => p.pos !== 1).sort((a, b) => b.ep[0] - a.ep[0]); xi.push(...out.slice(0, 10));
          const pts = score(sq, xi, xi.slice().sort((a, b) => b.ep[0] - a.ep[0])[0], act[k] || {});
          total += pts; ft = Math.min(5, ft + 1); log.push({k, pts, n: 0, fail: 1}); continue;
        }
        const st = plan.steps[0], n = st.buys.length, hits = Math.max(0, n - ft);
        bank += st.sells.reduce((a, p) => a + p.price, 0) - st.buys.reduce((a, p) => a + p.price, 0);
        squadIds = st.squad.map(p => p.id);
        const pts = score(st.squad, st.xi, st.cap, act[k] || {}) - 4 * hits;
        total += pts; moves += n; hitsTot += hits; gkMoves += st.buys.filter(p => p.pos === 1).length;
        ft = Math.min(5, ft - Math.min(n, ft) + 1);
        log.push({k, pts, n, hits});
      }
      res[season].push({s, total, moves, hits: hitsTot, gkMoves, rolled, blocked, weeks: log.length, log});
      process.stdout.write(".");
    }
  }
  res.use = USE;
  fs.writeFileSync(`sim_${variant}.json`, JSON.stringify(res));
  console.log("\ndone", variant);
})();
