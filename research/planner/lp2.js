function buildLP(opts){
  const {players, squadIds, bank, ft, H, epAt, capAt = epAt, decay = 0.9, benchW = 0.1, ftValue = 1.5, maxTransfersPerGW = 3, hitCost = 4, pool = 22,
    banned = [], forced = [], buyBy = [], sellBy = [], maxTransfers = null, maxHits = null,
    chips = {}, sellPrice = {}, exclude = [], defClub = null, gkMax = null, benchGK = null, ftUsePenalty = 0, noGkRotation = false, ftValueWeekly = 0, moveMin = 0, noGkBuy = false, gkMovePen = 0, ftMode = "end", ftList = {1: 3.0, 2: 5.0, 3: 6.6, 4: 7.9, 5: 9.0}, noTransferLast = 0, noBuyAt0 = false, benchSlots = null, blockAt0 = [], maxN0 = null} = opts;
  // banned: never in the squad (owned players are sold in week one); forced: in the squad every week;
  // buyBy / sellBy: [{id, t}] in the squad, or gone, from week t onwards;
  // chips: {wc|fh|bb|tc: "auto" | week index | undefined}; sellPrice: {id: £m} for players already owned;
  // exclude: first-week move sets to rule out, for finding alternative plans
  const inSquad = new Set(squadIds);
  const val = p => { let s = 0; for (let t = 0; t < H; t++) s += epAt(p, t); return s; };
  const byPos = {1:[],2:[],3:[],4:[]};
  players.forEach(p => { if (p.pos && byPos[p.pos]) byPos[p.pos].push(p); });
  const keep = new Set(squadIds);
  const extra = (chips.wc != null || chips.fh != null) ? 6 : 0;
  for (const pos of [1,2,3,4]) byPos[pos].filter(p => p.st !== "u" && !banned.includes(p.id)).sort((a,b) => val(b) - val(a)).slice(0, pos === 1 ? 8 : pool + extra).forEach(p => keep.add(p.id));
  forced.forEach(id => keep.add(id)); buyBy.forEach(r => keep.add(r.id));
  const P = players.filter(p => keep.has(p.id));
  const teams = [...new Set(P.map(p => p.t))];
  const v = (n, i, t) => `${n}_${i}_${t}`;
  const obj = [], cons = [], bins = [], gens = [], bounds = [];
  let ci = 0; const C = s => cons.push(` c${ci++}: ${s}`);
  const T = H;
  const use = k => chips[k] != null;
  const fixedAt = k => typeof chips[k] === "number" ? chips[k] : null;
  const sp = p => (inSquad.has(p.id) && sellPrice[p.id] != null) ? sellPrice[p.id] : p.price;
  P.forEach((p, i) => {
    for (let t = 0; t < T; t++){
      const w = Math.pow(decay, t), ep = epAt(p, t);
      // each variable appears once in the objective (the LP reader does not add up repeats)
      const bw = (p.pos === 1 && benchGK != null) ? benchGK : (benchSlots && p.pos !== 1 ? 0 : benchW);
      obj.push(`+ ${(w * ep * (1 - bw)).toFixed(4)} ${v("x", i, t)}`, `+ ${(w * capAt(p, t)).toFixed(4)} ${v("c", i, t)}`, `+ ${(w * ep * bw).toFixed(4)} ${v("s", i, t)}`);
      ["s","x","c","b","q"].forEach(n => bins.push(v(n, i, t)));
      if (use("fh")){ C(`${v("x", i, t)} - ${v("s", i, t)} - fh_${t} <= 0`); C(`${v("x", i, t)} - ${v("f", i, t)} + fh_${t} <= 1`); C(`${v("f", i, t)} - fh_${t} <= 0`); bins.push(v("f", i, t));
        C(`${v("b", i, t)} + fh_${t} <= 1`); C(`${v("q", i, t)} + fh_${t} <= 1`); }
      else C(`${v("x", i, t)} - ${v("s", i, t)} <= 0`);
      C(`${v("c", i, t)} - ${v("x", i, t)} <= 0`);
      if (use("tc")){ obj.push(`+ ${(w * ep).toFixed(4)} ${v("k", i, t)}`); bins.push(v("k", i, t)); C(`${v("k", i, t)} - ${v("c", i, t)} <= 0`); C(`${v("k", i, t)} - tc_${t} <= 0`); }
      if (use("bb")){ obj.push(`+ ${(w * ep * (1 - benchW)).toFixed(4)} ${v("y", i, t)}`); bins.push(v("y", i, t)); C(`${v("y", i, t)} - ${v("s", i, t)} <= 0`); C(`${v("y", i, t)} + ${v("x", i, t)} <= 1`); C(`${v("y", i, t)} - bb_${t} <= 0`); }
      const prev = t === 0 ? (inSquad.has(p.id) ? 1 : 0) : null;
      if (t === 0) C(`${v("s", i, t)} - ${v("b", i, t)} + ${v("q", i, t)} = ${prev}`);
      else C(`${v("s", i, t)} - ${v("s", i, t - 1)} - ${v("b", i, t)} + ${v("q", i, t)} = 0`);
      if (banned.includes(p.id)){ C(`${v("s", i, t)} = 0`); if (use("fh")) C(`${v("f", i, t)} = 0`); }
      if (forced.includes(p.id)) C(`${v("s", i, t)} = 1`);
      if (buyBy.some(r => r.id === p.id && t >= r.t)) C(`${v("s", i, t)} = 1`);
      if (sellBy.some(r => r.id === p.id && t >= r.t)) C(`${v("s", i, t)} = 0`);
      if (p.st === "u") C(`${v("b", i, t)} = 0`);
      if (noGkBuy && p.pos === 1 && !inSquad.has(p.id)) C(`${v("b", i, t)} = 0`);
      // draft limit: no keeper above the draft's price cap, unless he's already in the squad
      if (gkMax != null && p.pos === 1 && p.price > gkMax + 1e-9 && !inSquad.has(p.id)){ C(`${v("s", i, t)} = 0`); if (use("fh")) C(`${v("f", i, t)} = 0`); }
      C(`${v("b", i, t)} + ${v("q", i, t)} <= 1`);
    }
  });
  if (benchSlots){
    // outfield subs in order: slot k counts benchSlots[k-1] of his points. h_i_t_k = 'among the first k subs' (continuous;
    // the objective fills the best k), weighted by the step between slot weights.
    const W = [...benchSlots, 0];
    for (let t = 0; t < H; t++) for (let k = 1; k <= benchSlots.length; k++){
      const dw = W[k - 1] - W[k], rows = [];
      P.forEach((p, i) => { if (p.pos === 1) return; const h = `h_${i}_${t}_${k}`, ep = epAt(p, t);
        if (dw > 0 && ep > 0) obj.push(`+ ${(Math.pow(decay, t) * ep * dw).toFixed(5)} ${h}`);
        C(`${h} - ${v("s", i, t)} + ${v("x", i, t)} ${use("fh") ? `- fh_${t}` : ""} <= 0`);
        if (use("fh")) C(`${h} + fh_${t} <= 1`);
        if (use("bb")) C(`${h} + ${v("y", i, t)} <= 1`);
        bounds.push(`0 <= ${h} <= 1`); rows.push(`+ 1 ${h}`); });
      C(`${rows.join(" ")} <= ${k}`);
    }
  }
  const sum = (t, n, f = () => true, coef = () => 1) => P.map((p, i) => f(p) ? `+ ${coef(p)} ${v(n, i, t)}` : "").filter(Boolean).join(" ");
  const lim = {1:2,2:5,3:5,4:3};
  for (let t = 0; t < T; t++){
    C(`${sum(t, "s")} = 15`);
    for (const pos of [1,2,3,4]) C(`${sum(t, "s", p => p.pos === pos)} = ${lim[pos]}`);
    C(`${sum(t, "x")} = 11`);
    C(`${sum(t, "x", p => p.pos === 1)} = 1`);
    C(`${sum(t, "x", p => p.pos === 2)} >= 3`); C(`${sum(t, "x", p => p.pos === 2)} <= 5`);
    C(`${sum(t, "x", p => p.pos === 3)} >= 2`); C(`${sum(t, "x", p => p.pos === 3)} <= 5`);
    C(`${sum(t, "x", p => p.pos === 4)} >= 1`); C(`${sum(t, "x", p => p.pos === 4)} <= 3`);
    C(`${sum(t, "c")} = 1`);
    for (const tm of teams) C(`${sum(t, "s", p => p.t === tm)} <= 3`);
    // draft limit: keeper plus defenders from one club; a club already above it can't go higher
    if (defClub != null) for (const tm of teams){ const now = squadIds.filter(id => { const q = players.find(x => x.id === id); return q && q.t === tm && q.pos <= 2; }).length;
      C(`${sum(t, "s", p => p.t === tm && p.pos <= 2)} <= ${Math.max(defClub, now)}`); if (use("fh")) C(`${sum(t, "f", p => p.t === tm && p.pos <= 2)} <= ${defClub}`); }
    if (use("fh")){
      C(`${sum(t, "f")} - 15 fh_${t} = 0`);
      for (const pos of [1,2,3,4]) C(`${sum(t, "f", p => p.pos === pos)} - ${lim[pos]} fh_${t} = 0`);
      for (const tm of teams) C(`${sum(t, "f", p => p.t === tm)} <= 3`);
      // a one-week squad can cost no more than the current squad's value plus the bank
      C(`${sum(t, "f", () => true, p => p.price)} ${P.map((p, i) => `- ${sp(p)} ${v("s", i, t)}`).join(" ")} - bank_${t} + 300 fh_${t} <= 300`);
    }
    // bank: money in minus money out, never negative
    const flows = P.map((p, i) => `- ${sp(p)} ${v("q", i, t)} + ${p.price} ${v("b", i, t)}`).join(" ");
    if (t === 0) C(`bank_${t} ${flows} = ${bank}`);
    else C(`bank_${t} - bank_${t - 1} ${flows} = 0`);
    bounds.push(`bank_${t} >= 0`);
    // transfers, free transfers, hits and the transfer chips
    C(`n_${t} ${sum(t, "b").replace(/\+ 1 /g, "- ")} = 0`);
    C(`n_${t} ${use("wc") ? `- 12 wc_${t}` : ""} <= ${maxTransfersPerGW}`);
    C(`u_${t} - n_${t} <= 0`); C(`u_${t} - ft_${t} <= 0`);
    if (use("wc") || use("fh")) C(`u_${t} ${use("wc") ? `+ 5 wc_${t}` : ""} ${use("fh") ? `+ 5 fh_${t}` : ""} <= 5`);
    C(`h_${t} - n_${t} + u_${t} ${use("wc") ? `+ 15 wc_${t}` : ""} >= 0`);
    C(`h_${t} - 15 z_${t} <= 0`); C(`u_${t} - ft_${t} - 5 z_${t} >= -5`);
    C(`ft_${t + 1} - ft_${t} + u_${t} <= 1`);
    bounds.push(`1 <= ft_${t + 1} <= 5`, `0 <= n_${t} <= 15`, `0 <= u_${t} <= 5`, `0 <= h_${t} <= 15`);
    gens.push(`ft_${t + 1}`, `n_${t}`, `u_${t}`, `h_${t}`); bins.push(`z_${t}`);
    obj.push(`- ${(hitCost * Math.pow(decay, t)).toFixed(4)} h_${t}`);
    if (ftUsePenalty) obj.push(`- ${(ftUsePenalty * Math.pow(decay, t)).toFixed(4)} n_${t}`);
    if (gkMovePen){ const gb = P.map((p, i) => p.pos === 1 ? `- ${(gkMovePen * Math.pow(decay, t)).toFixed(4)} ${v("b", i, t)}` : "").filter(Boolean).join(" "); if (gb) obj.push(gb); }
    if (ftValueWeekly && t > 0) obj.push(`+ ${(ftValueWeekly * Math.pow(decay, t)).toFixed(4)} ft_${t}`);
    if (noGkRotation && t > 0){ const gb = P.map((p, i) => p.pos === 1 ? `- ${v("b", i, t)}` : "").filter(Boolean).join(" ");
      P.forEach((p, i) => { if (p.pos === 1) C(`${v("x", i, t)} - ${v("x", i, t - 1)} - ${v("s", i, t)} ${gb.replace(/- /g, "+ ")} >= -1`); }); }
    const on = ["wc","fh","bb","tc"].filter(use);
    on.forEach(k => bins.push(`${k}_${t}`));
    if (on.length > 1) C(`${on.map(k => `+ 1 ${k}_${t}`).join(" ")} <= 1`);
  }
  ["wc","fh","bb","tc"].filter(use).forEach(k => {
    const f = fixedAt(k);
    if (f != null && f < T) for (let t = 0; t < T; t++) C(`${k}_${t} = ${t === f ? 1 : 0}`);
    else C(`${Array.from({length: T}, (_, t) => `+ 1 ${k}_${t}`).join(" ")} <= 1`);
  });
  if (maxTransfers != null) C(`${Array.from({length: T}, (_, t) => `+ 1 n_${t}`).join(" ")} <= ${maxTransfers}`);
  if (maxHits != null) C(`${Array.from({length: T}, (_, t) => `+ 1 h_${t}`).join(" ")} <= ${maxHits}`);
  exclude.forEach(ex => {
    if (!ex.buys.length) C(`${sum(0, "b")} >= 1`);
    else { const idx = ex.buys.map(id => P.findIndex(p => p.id === id)).filter(i => i >= 0);
      if (idx.length) C(`${idx.map(i => `+ 1 ${v("b", i, 0)}`).join(" ")} <= ${idx.length - 1}`); }
  });
  C(`ft_0 = ${ft}`); bounds.push(`0 <= ft_0 <= 5`); gens.push("ft_0");
  if (ftMode === "ofs" && H > 1){
    // open-fpl-solver style: the value of the banked-transfer state, charged every week (telescoped), falling scale
    for (let w = 1; w < H; w++){
      const cw = w < H - 1 ? Math.pow(decay, w) - Math.pow(decay, w + 1) : Math.pow(decay, H - 1);
      obj.push(`+ ${cw.toFixed(5)} vf_${w}`);
      for (let k = 1; k < 5; k++){ const inc = ftList[k + 1] - ftList[k]; C(`vf_${w} - ${inc} ft_${w} <= ${(ftList[k] - inc * k).toFixed(4)}`); }
      C(`vf_${w} <= ${ftList[5]}`);
    }
  } else obj.push(`+ ${ftValue} ft_${T}`);
  if (noTransferLast && H - noTransferLast >= 1) for (let t = Math.max(1, H - noTransferLast); t < H; t++) P.forEach((p, i) => C(`${v("b", i, t)} = 0`));
  if (noBuyAt0) P.forEach((p, i) => C(`${v("b", i, 0)} = 0`));
  if (maxN0 != null) C(`n_0 <= ${maxN0}`);
  if (blockAt0.length) P.forEach((p, i) => { if (blockAt0.includes(p.id)) C(`${v("b", i, 0)} = 0`); });
  // the LP reader wants short lines, so wrap long expressions
  const wrap = str => str.split(" ").reduce((acc, tok) => { const last = acc[acc.length - 1];
    if (last.length > 180 && (tok === "+" || tok === "-")) acc.push(tok); else acc[acc.length - 1] = last ? last + " " + tok : tok; return acc; }, [""]).join("\n  ");
  const lp = `Maximize\n obj: ${wrap(obj.join(" "))}\nSubject To\n${cons.map(wrap).join("\n")}\nBounds\n ${bounds.join("\n ")}\nGeneral\n ${wrap(gens.join(" "))}\nBinary\n ${wrap(bins.join(" "))}\nEnd\n`;
  return {lp, P};
}
function readPlan(sol, P, H, epAt){
  const col = n => (sol.Columns[n] ? sol.Columns[n].Primal : 0);
  const steps = [];
  for (let t = 0; t < H; t++){
    const chip = ["wc","fh","bb","tc"].find(k => col(`${k}_${t}`) > 0.5) || null;
    const buys = P.filter((p, i) => col(`b_${i}_${t}`) > 0.5), sells = P.filter((p, i) => col(`q_${i}_${t}`) > 0.5);
    const xi = P.filter((p, i) => col(`x_${i}_${t}`) > 0.5), cap = P.find((p, i) => col(`c_${i}_${t}`) > 0.5);
    const squad = P.filter((p, i) => col(`s_${i}_${t}`) > 0.5), fhSquad = chip === "fh" ? P.filter((p, i) => col(`f_${i}_${t}`) > 0.5) : null;
    const bench = (fhSquad || squad).filter(p => !xi.includes(p));
    let pts = xi.reduce((s, p) => s + epAt(p, t), 0) + (cap ? epAt(cap, t) : 0);
    if (chip === "tc" && cap) pts += epAt(cap, t);
    if (chip === "bb") pts += bench.reduce((s, p) => s + epAt(p, t), 0);
    steps.push({t, buys, sells, xi, cap, squad, fhSquad, bench, chip, hits: Math.round(col(`h_${t}`)), ft: Math.round(col(`ft_${t}`)), bank: col(`bank_${t}`), pts});
  }
  return {steps, objective: sol.ObjectiveValue};
}



module.exports = {buildLP, readPlan};
