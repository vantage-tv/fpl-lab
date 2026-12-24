// The planner record's rules, with nothing to install: building the panel, carrying each team forward, FPL's scoring, and
// the report. record.js does the fetching and the solving. Tests: node tests/planner-record.test.js
"use strict";
const TRACKS = ["plan", "safe", "aggressive", "simple", "hold"];
const NAMES = {plan: "Planner, Balanced", safe: "Planner, Safe", aggressive: "Planner, Aggressive", simple: "Best single move", hold: "Never transfers"};
const SOLVED = ["plan", "safe", "aggressive"];          // the ones the site's solver decides
const NEED = {1: 2, 2: 5, 3: 5, 4: 3}, HOUR = 3600000;
const r1 = x => Math.round(x * 10) / 10, r2 = x => Math.round(x * 100) / 100;

/* ---------- numbers that repeat exactly ---------- */
function rng(seed){ let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

/* ---------- when to do something ---------- */
// st: the site's status.json; have: {gw: {data, done, want}} for the gameweeks already recorded; scored: [gw].
// One record a gameweek. The first is made in the last 13 hours, as a safety net, and replaced in the last 105 minutes each time
// the site has newer numbers. One made by hand from numbers older than that is replaced too. Nothing starts in the last 12 minutes.
function whatToDo(st, have, scored, now){
  const dl = (st.deadlines || []).map(d => ({gw: d.gw, at: Date.parse(d.at)})).filter(d => d.at > now).sort((a, b) => a.at - b.at)[0];
  const score = Object.keys(have).map(Number).filter(g => g <= (st.last_gw || 0) && !scored.includes(g)).sort((a, b) => a - b);
  const no = why => ({record: false, gw: dl ? dl.gw : null, why, score});
  if (!dl) return no("no deadline ahead");
  const left = (dl.at - now) / HOUR, old = have[dl.gw];
  if (left > 13) return no(`GW${dl.gw}’s deadline is ${left.toFixed(1)} hours away; records start 13 hours before`);
  if (left < 0.2) return no(`GW${dl.gw}’s deadline is too close to finish in time`);
  if (st.next_gw !== dl.gw) return no(`the site’s numbers are for GW${st.next_gw}, not GW${dl.gw} yet`);
  if (!old) return {record: true, gw: dl.gw, why: `nothing recorded for GW${dl.gw} yet`, score};
  if (Date.parse(old.data) >= Date.parse(st.generated)) return no(`GW${dl.gw} is already recorded from these numbers`);
  if (dl.at - Date.parse(old.data) > 13 * HOUR) return {record: true, gw: dl.gw, why: `GW${dl.gw} was recorded early, from old numbers`, score};
  if (left <= 1.75 || old.done < old.want) return {record: true, gw: dl.gw, why: "newer numbers just before the deadline", score};
  return no(`GW${dl.gw} is recorded; it’s done again in the last 105 minutes`);
}
// a finished run replaces an earlier one, unless it got through fewer plans. One or two missing Safe or Aggressive plans don't
// keep old numbers in place: every Balanced plan and nine in ten overall is enough.
const replaces = (next, old) => !old || next.done >= old.done || (next.balanced === true && next.done >= 0.9 * old.done);

/* ---------- squads and money ---------- */
const sellAt = (price, paid) => paid == null || price <= paid ? price : r1(paid + Math.floor(Math.round((price - paid) * 10) / 2) / 10);
// state: {ids, bank, ft, paid: {id: £m}}; look: id -> {pos, t, price}
const sellPrices = (s, look) => Object.fromEntries(s.ids.map(id => [id, sellAt(look(id).price, s.paid[id])]));
// make the moves [[out, in], ...]: the squad after them, the hits, and the free transfers for the next gameweek
function applyMoves(s, moves, look){
  const ids = [...s.ids], paid = {...s.paid}; let bank = s.bank;
  for (const [o, c] of moves){
    const k = ids.indexOf(o); if (k < 0 || ids.includes(c)) throw new Error(`move ${o} to ${c} doesn’t fit the squad`);
    bank += sellAt(look(o).price, paid[o]) - look(c).price; ids[k] = c; delete paid[o]; paid[c] = look(c).price;
  }
  const n = moves.length, hits = Math.max(0, n - s.ft);
  return {after: {ids, bank: r1(bank), ft: Math.min(5, Math.max(0, s.ft - n) + 1), paid}, hits};
}
// FPL's squad rules; before: the squad it came from, because a club already over three (a player who moved clubs) may stay
function squadFaults(s, look, before){
  const bad = [], n = {}, c = {}, was = {};
  s.ids.forEach(id => { const p = look(id); n[p.pos] = (n[p.pos] || 0) + 1; c[p.t] = (c[p.t] || 0) + 1; });
  (before ? before.ids : []).forEach(id => { const t = look(id).t; was[t] = (was[t] || 0) + 1; });
  if (new Set(s.ids).size !== 15) bad.push("not 15 different players");
  if ([1, 2, 3, 4].some(k => n[k] !== NEED[k])) bad.push("wrong positions");
  if (Object.keys(c).some(t => c[t] > Math.max(3, was[t] || 0))) bad.push("more than three from one club");
  if (s.bank < -0.001) bad.push(`£${-s.bank}m over budget`);
  return bad;
}
// a week the recorder missed: the squad stays and the free transfer is saved
const skipWeeks = (s, n) => ({...s, ft: Math.min(5, s.ft + Math.max(0, n))});

/* ---------- the line-up, chosen as the app does (bestXI in site/index.html; the tests compare the two) ---------- */
function lineup(ids, look, ep, cap = ep){
  const by = q => ids.filter(id => look(id).pos === q).sort((a, b) => ep(b) - ep(a)), gk = by(1), df = by(2), md = by(3), fw = by(4);
  const xi = [...gk.slice(0, 1), ...df.slice(0, 3), ...md.slice(0, 2), ...fw.slice(0, 1)], n = {2: 3, 3: 2, 4: 1}, max = {2: 5, 3: 5, 4: 3};
  for (const id of [...df.slice(3), ...md.slice(2), ...fw.slice(1)].sort((a, b) => ep(b) - ep(a))){ if (xi.length >= 11) break; const q = look(id).pos; if (n[q] < max[q]){ xi.push(id); n[q]++; } }
  const c = xi.reduce((a, b) => cap(b) > cap(a) ? b : a);
  const vice = xi.filter(id => id !== c).reduce((a, b) => ep(b) > ep(a) ? b : a);
  const bench = ids.filter(id => !xi.includes(id)).sort((a, b) => (look(b).pos === 1) - (look(a).pos === 1) || ep(b) - ep(a));
  return {xi, cap: c, vice, bench, pts: r2(xi.reduce((s, id) => s + ep(id), 0) + ep(c))};
}

/* ---------- the simple twin ---------- */
// One transfer a week at most, never a hit: the affordable swap that adds most to the team's projected points (best XI plus
// captain) over the coming weeks, made whenever it adds anything at all.
function simpleMove(s, look, players, weeks){
  if (s.ft < 1) return [];
  const eps = Array.from({length: weeks}, (_, i) => id => (look(id).ep || [])[i] || 0), value = ids => eps.reduce((a, e) => a + lineup(ids, look, e).pts, 0);
  const sell = sellPrices(s, look), base = value(s.ids), sum = p => (p.ep || []).slice(0, weeks).reduce((a, b) => a + b, 0), club = {};
  s.ids.forEach(id => { const t = look(id).t; club[t] = (club[t] || 0) + 1; });
  let best = null;
  for (const o of s.ids){
    const a = look(o), pool = players.filter(p => p.pos === a.pos && p.st !== "u" && !s.ids.includes(p.id) && p.price <= sell[o] + s.bank + 1e-9 && (club[p.t] || 0) - (p.t === a.t ? 1 : 0) < 3).sort((x, y) => sum(y) - sum(x)).slice(0, 14);
    for (const p of pool){ const g = value(s.ids.map(id => id === o ? p.id : id)) - base; if (g > 0.005 && (!best || g > best.g + 1e-9)) best = {g, m: [o, p.id]}; }
  }
  return best ? [best.m] : [];
}

/* ---------- the panel ---------- */
// Squads like the ones people own: each player's chance of being picked is his real ownership, position by position. Kept if
// it costs £97.5m to £103m, has at most three from a club, and no more than two players who won't play this week.
function buildPanel(players, n, gw, seed = 2026){
  const rnd = rng(seed), out = [], P = Object.fromEntries(players.map(p => [p.id, p])), look = id => P[id];
  const draw = q => { const l = players.filter(p => p.pos === q && p.st !== "u" && p.own > 0).map(p => [rnd(), p]).sort((a, b) => a[0] - b[0]).map(x => x[1]);
    const tot = l.reduce((a, p) => a + p.own, 0), step = tot / NEED[q], got = []; let at = rnd() * step, sum = 0; for (const p of l){ sum += p.own; if (sum > at){ got.push(p); at += step; if (sum > at) return null; } } return got.length === NEED[q] ? got : null; };
  for (let tries = 0; out.length < n; tries++){
    if (tries > 500000) throw new Error("couldn’t build the panel");
    const sq = []; for (const q of [1, 2, 3, 4]){ const g = draw(q); if (!g) break; sq.push(...g); }
    if (sq.length !== 15) continue;
    const cost = r1(sq.reduce((a, p) => a + p.price, 0)); if (cost < 97.5 || cost > 103 || sq.filter(p => p.ep[0] < 0.5).length > 2) continue;
    const s = {ids: sq.map(p => p.id), bank: r1(Math.floor(rnd() * 16) / 10), ft: 2 + out.length % 3, paid: Object.fromEntries(sq.map(p => [p.id, p.price]))};
    if (squadFaults(s, look).length) continue;
    out.push({id: "s" + String(out.length + 1).padStart(2, "0"), ...s});
  }
  return {gw, seed, squads: out};
}

/* ---------- FPL's scoring ---------- */
const FIT = {2: [3, 5], 3: [2, 5], 4: [1, 3]};
// the same substitutions as auto_subs in engine/live.py. act: id -> [points, minutes]
function score(team, act, posOf){
  const A = id => act[id] || [0, 0], on = id => A(id)[1] > 0;
  let xi = [...team.xi]; const bench = [...team.bench], subs = [];
  const ok = l => { const n = {1: 0, 2: 0, 3: 0, 4: 0}; l.forEach(id => n[posOf(id)]++); return n[1] === 1 && [2, 3, 4].every(q => n[q] >= FIT[q][0] && n[q] <= FIT[q][1]); };
  for (const o of team.xi){
    if (on(o)) continue;
    for (const b of bench){
      if (!on(b) || (posOf(o) === 1) !== (posOf(b) === 1)) continue;
      const trial = xi.map(x => x === o ? b : x);
      if (posOf(o) === 1 || ok(trial)){ xi = trial; subs.push([o, b]); bench.splice(bench.indexOf(b), 1); break; }
    }
  }
  const cap = on(team.cap) ? team.cap : team.vice != null && on(team.vice) ? team.vice : null;
  const pts = xi.reduce((s, id) => s + A(id)[0], 0) + (cap == null ? 0 : A(cap)[0]);
  return {pts: pts - 4 * (team.hits || 0), cap, capPts: cap == null ? 0 : A(cap)[0], subs};
}

/* ---------- the points once a gameweek is over ---------- */
// fewer players than this means the reply wasn't whole. Low, because a week with only three or four matches (it happens in
// spring, when cup ties move games) has 90 to 130 players.
const MIN_PLAYED = 60;
// From FPL (its event list and live points): only once it has checked the gameweek's data.
function actualFromFpl(events, live, gw){
  const e = (events || []).find(x => x.id === gw); if (!e || !e.finished || !e.data_checked) return null;
  const pts = {}; (live.elements || []).forEach(x => { const s = x.stats || {}; if (s.minutes || s.total_points) pts[x.id] = [s.total_points, s.minutes]; });
  return Object.keys(pts).length > MIN_PLAYED ? {gw, src: "FPL", pts} : null;
}
// Second choice, the site's own data.json: points from season_hist, minutes from each player's match rows. Used only when FPL has been unreachable for days (record.js). A few players with
// under 90 minutes all season have no rows, so any points at all count as having played.
function actualFromSite(D, gw){
  const h = D.season_hist || {}, m = D.meta || {}; if (!(m.last_gw >= gw) || (m.pending || []).length) return null;
  const pts = {}; D.players.forEach(p => { const a = ((h.pts || {})[p.id] || [])[gw - 1], rows = (p.form || []).filter(r => r[0] === gw), min = rows.reduce((s, r) => s + r[3], 0) || (!rows.length && a ? 1 : 0);
    if (a || min) pts[p.id] = [a || 0, min]; });
  return Object.keys(pts).length > MIN_PLAYED ? {gw, src: "data.json", pts} : null;
}

/* ---------- the report ---------- */
const mean = l => l.reduce((a, b) => a + b, 0) / l.length;
// d[squad][week] = the difference between two teams that started the same. Total per team, and its ± from drawing gameweeks
// (in runs, because one week's squad is the next week's too) and squads again.
function spread(d, reps = 2000){
  const S = d.length, W = d[0].length, tot = mean(d.map(r => r.reduce((a, b) => a + b, 0))); if (W < 4) return {tot, se: null};
  const len = W >= 12 ? 4 : W >= 6 ? 2 : 1, rnd = rng(7), out = [];
  for (let k = 0; k < reps; k++){
    const w = []; while (w.length < W){ const a = Math.floor(rnd() * W); for (let j = 0; j < len && w.length < W; j++) w.push((a + j) % W); }
    let t = 0; for (let i = 0; i < S; i++){ const r = d[Math.floor(rnd() * S)]; for (const j of w) t += r[j]; } out.push(t / S);
  }
  const m = mean(out); return {tot, se: Math.sqrt(mean(out.map(x => (x - m) ** 2)) * (W / (W - 1)))};
}
const lookIn = rec => id => { const p = rec.players[id]; return p ? {n: p[0], pos: p[1], t: p[2], price: p[3]} : {n: "?", pos: 0, t: 0, price: 0}; };
// records and actuals: {gw: file}. Everything the report says, as numbers.
function results(records, actuals){
  const gws = Object.keys(records).map(Number).filter(g => actuals[g]).sort((a, b) => a - b); if (!gws.length) return {gws};
  const ids = records[gws[0]].squads.map(s => s.id), at = {}, week = [], miss = {};
  const team = (g, id) => records[g].squads.find(s => s.id === id);
  for (const g of gws){ const rec = records[g], look = lookIn(rec), row = {gw: g, tracks: {}, site: rec.site};
    for (const t of TRACKS){
      const rows = ids.map(id => { const x = team(g, id).tracks[t], s = score(x, actuals[g].pts, i => look(i).pos); if (x.missed || x.out) miss[t] = (miss[t] || 0) + 1; return {...s, moves: x.moves.length, hits: x.hits, proj: x.pts - 4 * x.hits, capId: x.cap}; });
      (at[t] = at[t] || []).push(rows.map(r => r.pts)); const caps = {}; rows.forEach(r => { caps[r.capId] = (caps[r.capId] || 0) + 1; });
      row.tracks[t] = {pts: mean(rows.map(r => r.pts)), proj: mean(rows.map(r => r.proj)), moves: rows.reduce((a, r) => a + r.moves, 0), hits: rows.reduce((a, r) => a + r.hits, 0), cap: mean(rows.map(r => r.capPts)), caps: Object.entries(caps).sort((a, b) => b[1] - a[1]).map(([i, n]) => [look(+i).n, n])};
    }
    week.push(row); }
  const diff = (a, b) => { const d = ids.map((_, i) => gws.map((_, w) => at[a][w][i] - at[b][w][i])), s = spread(d); return {...s, ahead: gws.filter((_, w) => mean(d.map(r => r[w])) > 0.005).length, behind: gws.filter((_, w) => mean(d.map(r => r[w])) < -0.005).length}; };
  const pairs = [["plan", "simple"], ["plan", "hold"], ["simple", "hold"], ["safe", "plan"], ["aggressive", "plan"]].map(([a, b]) => ({a, b, ...diff(a, b)}));
  // this week's decision on its own: the same squad with the plan's moves and without them, or with the moves it turned down
  const first = {move: [], save: []};
  for (const g of gws){ const look = lookIn(records[g]); for (const id of ids){ const x = team(g, id).tracks.plan; if (!x.other) continue; const s = o => score(o, actuals[g].pts, i => look(i).pos).pts; first[x.moves.length ? "move" : "save"].push([g, s(x) - s(x.other)]); } }
  return {gws, week, pairs, miss, first, delivered: delivered(records, actuals, gws, ids), squads: ids.length};
}
// What moves were meant to add against what they did: the new squad and the old one both kept, best line-up each week from that
// week's own projections, before hits.
function delivered(records, actuals, gws, ids){
  const wk = [], run = [];
  for (const g of gws) for (const id of ids){ const x = records[g].squads.find(s => s.id === id).tracks.plan; if (!x.moves.length || !x.add) continue;
    const old = x.ids.map(i => { const m = x.moves.find(v => v[1] === i); return m ? m[0] : i; }), got = [];
    for (let k = 0; k < x.add.length && records[g + k] && actuals[g + k]; k++){ const rec = records[g + k], here = lookIn(rec), then = lookIn(records[g]), look = i => rec.players[i] ? here(i) : then(i), ep = i => rec.ep[i] || 0, s = l => score({...lineup(l, look, ep), hits: 0}, actuals[g + k].pts, i => look(i).pos).pts; got.push(s(x.ids) - s(old)); }
    if (got.length) wk.push([x.add[0], got[0]]); if (got.length >= 4) run.push([x.add.slice(0, got.length).reduce((a, b) => a + b, 0), got.reduce((a, b) => a + b, 0)]); }
  const sum = l => l.length ? {n: l.length, proj: mean(l.map(x => x[0])), act: mean(l.map(x => x[1]))} : null; return {first: sum(wk), run: sum(run)};
}
const sg = x => { const v = r1(x); return `${v < 0 ? "−" : v > 0 ? "+" : ""}${Math.abs(v).toFixed(1)}`; }, f1 = x => (Math.round(x * 10) / 10).toFixed(1).replace("-", "−"), many = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
function warning(n){
  if (n < 6) return `> **Too early to say anything.** ${n ? `Only ${many(n, "gameweek")} ${n === 1 ? "is" : "are"} in` : "No gameweek is in yet"}, and at least 6 to 8 are needed. All the squads live through the same matches, so one player’s big week can decide everything below.`;
  if (n < 8) return `> **Still early.** ${n} gameweeks are in; wait for 8 before reading anything into this, and even then treat it as a hint.`;
  return `> ${n} gameweeks are in. A difference smaller than about twice its ± could easily be luck, and a real edge of 10 to 20 points a season may never stand out from a panel like this.`;
}
function report(records, actuals){
  const R = results(records, actuals), n = R.gws.length, all = Object.keys(records).map(Number).sort((a, b) => a - b), wait = all.filter(g => !actuals[g]), L = [];
  L.push("# Does the planner win points?", "", "Written by `record.js` after each gameweek. How it works: [README.md](README.md).", "", warning(n), "");
  if (wait.length) L.push(`Recorded and waiting for points: ${wait.map(g => `GW${g}`).join(", ")}.`, "");
  if (all.length > 1){ const gaps = []; for (let g = all[0]; g < all[all.length - 1]; g++) if (!records[g]) gaps.push(g); if (gaps.length) L.push(`Not recorded, so left out for every team: ${gaps.map(g => `GW${g}`).join(", ")}.`, ""); }
  if (!n) return L.join("\n");
  const have = R.pairs, line = p => `| ${NAMES[p.a]} against ${NAMES[p.b].toLowerCase().replace("planner, b", "Planner, B")} | ${sg(p.tot)} | ${p.se == null ? "too few weeks" : "± " + f1(p.se)} | ${p.ahead} of ${n} |`;
  L.push(`## So far: ${many(n, "gameweek")}, ${R.squads} squads`, "", "Points per team in total, chips off, hits taken away. Each comparison is between teams that started with the same 15 players.", "", "| Comparison | Points | Uncertainty | Weeks ahead |", "|---|---|---|---|", ...have.map(line), "",
    "The one that matters is the first: both make transfers from the same projections, so the gap is what the planner itself adds. Beating a team that never transfers is much easier. The ± draws gameweeks and squads again; counting squads alone would make it look far more certain than it is.", "");
  const tr = R.week; L.push("## Week by week", "", `Average points per team (projected in brackets).`, "", `| GW | ${TRACKS.map(t => NAMES[t]).join(" | ")} |`, `|---|${TRACKS.map(() => "---").join("|")}|`, ...tr.map(w => `| ${w.gw} | ${TRACKS.map(t => `${f1(w.tracks[t].pts)} (${f1(w.tracks[t].proj)})`).join(" | ")} |`), "",
    "| GW | Balanced: transfers, hits | Simple: transfers | Balanced captains | Captain’s points: Balanced, never transfers |", "|---|---|---|---|---|", ...tr.map(w => { const p = w.tracks.plan; return `| ${w.gw} | ${p.moves}, ${p.hits} | ${w.tracks.simple.moves} | ${p.caps.slice(0, 3).map(([a, k]) => `${a} ${k}`).join(", ")} | ${f1(p.cap)}, ${f1(w.tracks.hold.cap)} |`; }), "");
  const dec = (l, t) => l.length ? `- ${t}: ${sg(mean(l.map(x => x[1])))} a team, from ${many(l.length, "decision")} in ${many(new Set(l.map(x => x[0])).size, "gameweek")}.` : null;
  const D = [dec(R.first.move, "When it made moves, against keeping the same squad that week (hits taken away)"), dec(R.first.save, "When it saved the transfer, against making the moves it turned down")].filter(Boolean);
  if (D.length) L.push("## That week’s decision on its own", "", ...D, "", "Only the first week counts here, and most of a transfer’s value comes later, so expect small numbers either way.", "");
  const d = R.delivered, dl = (x, t) => x ? `- ${t}: ${f1(x.proj)} projected, ${f1(x.act)} delivered (${many(x.n, "team-week")}).` : null, E = [dl(d.first, "First week"), dl(d.run, "Every week so far, where at least four are in")].filter(Boolean);
  if (E.length) L.push("## What moves were meant to add, and what they did", "", "Balanced plan, new squad against old squad, both kept, before hits. In the replays about half of the projected gain turned up.", "", ...E, "");
  const M = Object.entries(R.miss); if (M.length) L.push("## Gaps", "", `The solver ran out of time, or gave no usable plan, for: ${M.map(([t, k]) => `${NAMES[t]} ${k}`).join(", ")} (team-weeks). Those teams kept their squad that week.`, "");
  const V = []; let was = null; tr.forEach(w => { const s = `app ${w.site.app}, model ${w.site.model}, solver ${w.site.solver}`; if (s !== was) V.push(`- From GW${w.gw}: ${s}`); was = s; }); L.push("## Versions", "", "If the planner or the model changes part-way, the weeks before and after aren’t the same test.", "", ...V, "");
  return L.join("\n");
}
module.exports = {TRACKS, SOLVED, NAMES, rng, whatToDo, replaces, sellAt, sellPrices, applyMoves, squadFaults, skipWeeks, lineup, simpleMove, buildPanel, score, actualFromFpl, actualFromSite, spread, results, report, lookIn, r1, r2};
