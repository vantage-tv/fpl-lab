// FPL Lab connector: a remote MCP server (Streamable HTTP, JSON replies, no login) that lets Claude, ChatGPT and other
// AI assistants read FPL Lab's public projections and look at a manager's team by FPL ID.
//
//   POST /mcp   JSON-RPC 2.0 (initialize, tools/list, tools/call, ping); batches allowed
//   GET  /      a short page saying what this is and how to add it
//
// Data: mcp.json, which the engine writes next to data.json (compact, public, no personal data). A manager's team is
// read from FPL's public API only when a tool is asked for it, and nothing about it is stored. Free Cloudflare plan:
// the parsed data is kept in memory for 10 minutes and FPL replies are cached for 5. The last good copy of mcp.json is
// also kept in Cloudflare's cache for a day, for the times the site can't give it.

const VERSION = "1.1.0";
const SITE = "https://fpllab.co.uk/";
const FPL = "https://fantasy.premierleague.com/api/";
const PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"];
const POS = { 1: "GK", 2: "DEF", 3: "MID", 4: "FWD" };
const POS_IN = { gk: 1, gkp: 1, goalkeeper: 1, keeper: 1, def: 2, defender: 2, mid: 3, midfielder: 3, fwd: 4, forward: 4, striker: 4 };
const CHIPS = { wildcard: "Wildcard", freehit: "Free Hit", bboost: "Bench Boost", "3xc": "Triple Captain" };

// ---------- data ----------
let CACHE = { at: 0, data: null, site: SITE };
async function loadData(env, ctx) {
  const site = (env.SITE_URL || SITE).replace(/\/?$/, "/");
  if (CACHE.data && CACHE.site === site && Date.now() - CACHE.at < 600000) return CACHE.data;
  const spare = new Request("https://fpl-lab-spare.internal/mcp.json?from=" + encodeURIComponent(site));
  let d = null, why = "no answer";
  try {
    const r = await fetch(site + "mcp.json", { cf: { cacheTtl: 300, cacheEverything: true } });
    why = r.status;
    if (r.ok) {
      const body = await r.text(); d = JSON.parse(body);
      ctx.waitUntil(caches.default.put(spare, new Response(body, { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=86400" } })).catch(() => {}));
    }
  } catch (e) { d = null; }
  if (!d) {
    if (CACHE.data) return CACHE.data;
    const old = await caches.default.match(spare).catch(() => null);
    if (!old) throw new Error(`FPL Lab’s data didn’t load (${why}). Try again in a few minutes.`);
    d = await old.json();
  }
  d.P = {}; d.players.forEach(p => d.P[p.id] = p);
  d.T = {}; d.teams.forEach(t => d.T[t.id] = t);
  d.site = site;
  CACHE = { at: Date.now(), data: d, site };
  return d;
}

const norm = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ø/g, "o").replace(/ß/g, "ss").toLowerCase().replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
const f1 = x => (x == null ? "–" : (Math.round(x * 10) / 10).toFixed(1));
const pc = x => (x == null ? "–" : `${Math.round(x * 100)}%`);
const money = x => `£${(+x).toFixed(1)}m`;
const sum = (a, n) => (a || []).slice(0, n).reduce((s, x) => s + (x || 0), 0);
const clampN = (x, lo, hi, d) => { const n = Math.round(+x); return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : d; };

const TEAM_ALIAS = { "man utd": "MUN", "man united": "MUN", "united": "MUN", "spurs": "TOT", "wolves": "WOL", "forest": "NFO", "nottm forest": "NFO", "city": "MCI", "villa": "AVL", "palace": "CRY", "toon": "NEW" };
function findTeam(d, q) {
  if (q == null || q === "") return null;
  const k = norm(q), alias = TEAM_ALIAS[k];
  return d.teams.find(t => norm(t.short) === k || norm(t.name) === k || t.short === alias)
    || d.teams.find(t => norm(t.name).startsWith(k)) || d.teams.find(t => norm(t.name).includes(k)) || null;
}
function findPlayers(d, q) {
  const k = norm(q); if (!k) return [];
  const score = p => {
    const n = norm(p.n), fn = norm(p.fn);
    if (n === k || fn === k) return 4;
    if (fn.split(" ").includes(k) || n.split(" ").includes(k)) return 3;
    if (n.startsWith(k) || fn.startsWith(k) || fn.split(" ").some(w => w.startsWith(k))) return 2;
    if (n.includes(k) || fn.includes(k)) return 1;
    return 0;
  };
  const hits = d.players.map(p => [score(p), p]).filter(x => x[0] > 0);
  const top = Math.max(0, ...hits.map(x => x[0]));
  return hits.filter(x => x[0] === top).map(x => x[1]).sort((a, b) => (b.ep6 || 0) - (a.ep6 || 0));
}
function onePlayer(d, q) {
  if (!norm(q)) throw new Error("Give a player’s name, for example Haaland.");
  const m = findPlayers(d, q);
  if (!m.length) throw new Error(`No player called “${q}” found. Try the surname as FPL spells it.`);
  if (m.length > 1 && norm(m[0].n) !== norm(q) && norm(m[0].fn) !== norm(q) && (m[1].ep6 || 0) > (m[0].ep6 || 0) * 0.5)
    throw new Error(`“${q}” matches more than one player: ${m.slice(0, 6).map(p => `${p.fn || p.n} (${d.T[p.t].short})`).join(", ")}. Say which.`);
  return m[0];
}
function fixturesFor(d, tid, gw) {
  return d.fixtures.filter(f => f.gw === gw && (f.h === tid || f.a === tid));
}
function oppText(d, tid, gw) {
  const fx = fixturesFor(d, tid, gw);
  if (!fx.length) return "no game";
  return fx.map(f => f.h === tid ? `${d.T[f.a].short} (H)` : `${d.T[f.h].short} (A)`).join(" + ");
}
function statusText(p) {
  if (p.st === "a" && !p.news) return "";
  const s = { i: "injured", s: "suspended", d: "doubtful", u: "unavailable", n: "not available" }[p.st] || "";
  return [s, p.news].filter(Boolean).join(": ");
}
function deadline(d) {
  if (!d.first_kickoff) return null;
  return new Date(new Date(d.first_kickoff).getTime() - 90 * 60000);
}
const when = dt => dt ? dt.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/London" }) + " UK time" : "unknown";
function row(d, p, n) {
  const st = statusText(p);
  return `${p.n} (${d.T[p.t].short}, ${POS[p.pos]}, ${money(p.price)}, ${f1(p.own)}% owned): ${f1(p.ep[0])} next GW v ${oppText(d, p.t, d.gws[0])}, ${f1(sum(p.ep, n))} over ${n} GW${n > 1 ? "s" : ""}${st ? ` [${st}]` : ""}`;
}
const playerLink = (d, p) => `${d.site}?p=${p.id}#players`;
const footer = d => `\n\nData: FPL Lab (${d.site}), updated ${when(new Date(d.generated))}. Projections are estimates, not advice.`;

// ---------- FPL (for a manager's own team) ----------
async function fpl(path, ctx) {
  const url = FPL + path, cache = caches.default, key = new Request("https://fpl-cache.internal/" + path);
  const hit = await cache.match(key);
  if (hit) return hit.json();
  const r = await fetch(url, { headers: { "User-Agent": "FPL Lab connector (+https://fpllab.co.uk/)", Accept: "application/json" } }).catch(() => null);
  if (!r) throw new Error("FPL didn’t answer. Try again in a few minutes.");
  if (r.status === 404) throw new Error("No FPL team has that ID. The ID is the number in the address of your Points page on the FPL site.");
  if (r.status === 503) throw new Error("FPL is updating right now (it does this around deadlines). Try again in a few minutes.");
  if (!r.ok) throw new Error(`FPL didn’t answer properly (${r.status}). Try again in a few minutes.`);
  const body = await r.text();
  ctx.waitUntil(cache.put(key, new Response(body, { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=300" } })));
  return JSON.parse(body);
}
async function managerTeam(d, id, ctx) {
  id = clampN(id, 1, 99999999, 0);
  if (!id) throw new Error("Give an FPL team ID: the number in the address of your Points page on the FPL site.");
  const [entry, history, transfers] = await Promise.all([fpl(`entry/${id}/`, ctx), fpl(`entry/${id}/history/`, ctx), fpl(`entry/${id}/transfers/`, ctx).catch(() => [])]);
  const nextGw = d.gws[0], cur = entry.current_event || nextGw - 1;
  const chips = {}; (history.chips || []).forEach(c => chips[c.event] = c.name);
  const gws = [...new Set((history.current || []).map(r => r.event).concat(cur >= 1 ? [cur] : []))].sort((a, b) => a - b);
  const pk = {};
  await Promise.all(gws.map(async g => { try { pk[g] = await fpl(`entry/${id}/event/${g}/picks/`, ctx); } catch (e) {} }));
  const pickGw = chips[cur] === "freehit" ? cur - 1 : cur;
  const picks = pk[pickGw] || pk[cur] || {}, latest = pk[cur] || picks;
  let ft = 1;
  (history.current || []).slice().sort((a, b) => a.event - b.event).forEach((r, k) => {
    if (k === 0) { ft = 1; return; }   // first gameweek (GW1, or later for late joiners)
    if (chips[r.event] === "wildcard" || chips[r.event] === "freehit") return;   // a chip week keeps what you had, without the usual extra one
    ft = Math.min((d.rules && d.rules.ft_max) || 5, Math.max(0, ft - (+r.event_transfers || 0)) + 1);
  });
  const half = nextGw <= 19 ? [1, 19] : [20, 38];
  const used = new Set(Object.entries(chips).filter(([g]) => +g >= half[0] && +g <= half[1]).map(([, n]) => n));
  const eh = latest.entry_history || {};
  const ids = (picks.picks || []).slice().sort((a, b) => a.position - b.position).map(p => +p.element);
  // selling prices: what you paid plus half of any rise, rounded down to 0.1
  const bought = {}, first = {};
  (transfers || []).slice().sort((a, b) => a.event - b.event).forEach(t => bought[t.element_in] = (t.element_in_cost || 0) / 10);
  Object.keys(pk).map(Number).sort((a, b) => a - b).forEach(g => ((pk[g] || {}).picks || []).forEach(p => { if (!(p.element in first)) first[p.element] = g; }));
  const sell = {};
  ids.forEach(pid => {
    const p = d.P[pid]; if (!p) return;
    let paid = bought[pid];
    if (paid == null && pid in first && p.ph) paid = p.ph[first[pid] - 1] != null ? p.ph[first[pid] - 1] : p.ph[first[pid] - 2];
    sell[pid] = paid == null ? p.price : (p.price <= paid ? p.price : Math.round((paid + Math.floor(Math.round((p.price - paid) * 10) / 2) / 10) * 10) / 10);
  });
  return {
    id, name: entry.name, manager: `${entry.player_first_name || ""} ${entry.player_last_name || ""}`.trim(),
    rank: entry.summary_overall_rank, points: entry.summary_overall_points, gw: cur, ids, sell, ft,
    bank: Math.round(eh.bank != null ? eh.bank : (entry.last_deadline_bank || 0)) / 10,
    chipsLeft: Object.keys(CHIPS).filter(k => !used.has(k)).map(k => CHIPS[k]),
  };
}
function bestXI(d, ids, gwIdx = 0) {
  const ps = ids.map(i => d.P[i]).filter(Boolean).sort((a, b) => (b.ep[gwIdx] || 0) - (a.ep[gwIdx] || 0));
  const by = pos => ps.filter(p => p.pos === pos);
  const xi = [by(1)[0], ...by(2).slice(0, 3), ...by(3).slice(0, 2), ...by(4).slice(0, 1)].filter(Boolean);
  const max = { 1: 1, 2: 5, 3: 5, 4: 3 };
  for (const p of ps) {
    if (xi.length >= 11) break;
    if (xi.includes(p) || p.pos === 1) continue;
    if (xi.filter(x => x.pos === p.pos).length < max[p.pos]) xi.push(p);
  }
  return { xi, bench: ps.filter(p => !xi.includes(p)) };
}

// ---------- tools ----------
const TOOLS = [
  {
    name: "gameweek_overview",
    title: "This gameweek at a glance",
    description: "The coming Fantasy Premier League gameweek: deadline, FPL Lab's top captain picks, the best player in each position, the fixtures with predicted goals, and how accurate FPL Lab's projections have been this season. Start here for general FPL questions.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
  },
  {
    name: "find_players",
    title: "Find players",
    description: "List FPL players ranked by FPL Lab's projected points, with filters. Use for questions like 'best midfielders under £7m', 'cheap defenders for the next 3 weeks', 'differentials under 5% owned' or 'Arsenal players to own'.",
    inputSchema: {
      type: "object", additionalProperties: false,
      properties: {
        position: { type: "string", enum: ["GK", "DEF", "MID", "FWD"], description: "Position" },
        max_price: { type: "number", description: "Highest price in £m, e.g. 7.5" },
        min_price: { type: "number", description: "Lowest price in £m" },
        team: { type: "string", description: "Premier League club, name or 3-letter code (e.g. Arsenal, ARS)" },
        max_ownership: { type: "number", description: "Only players owned by at most this % of managers (differentials)" },
        weeks: { type: "integer", minimum: 1, maximum: 6, description: "Gameweeks to add up, from the next one (default 1 = next gameweek only)" },
        sort: { type: "string", enum: ["points", "value"], description: "points (default) or value = points per £m" },
        include_unavailable: { type: "boolean", description: "Include injured or suspended players (default false)" },
        limit: { type: "integer", minimum: 1, maximum: 25, description: "How many (default 10)" },
      },
    },
  },
  {
    name: "player_details",
    title: "One player in detail",
    description: "Everything FPL Lab knows about one player: projected points for each of the next six gameweeks with opponents, chance of a haul (10+) or a blank, expected minutes, where his points come from, the plain-English reasons behind the numbers, injury news, likely price change and season stats.",
    inputSchema: { type: "object", additionalProperties: false, required: ["name"], properties: { name: { type: "string", description: "Player name, e.g. Haaland, Saka, B.Fernandes" } } },
  },
  {
    name: "compare_players",
    title: "Compare players",
    description: "Side-by-side comparison of 2 to 4 players: price, ownership, projected points per gameweek, six-week total, haul and blank chances, minutes and fixtures. Use for 'X or Y?' questions.",
    inputSchema: { type: "object", additionalProperties: false, required: ["names"], properties: { names: { type: "array", items: { type: "string" }, minItems: 2, maxItems: 4, description: "Player names" } } },
  },
  {
    name: "captain_picks",
    title: "Captain picks",
    description: "FPL Lab's best captain options for the coming gameweek, ranked by projected points, with haul and blank chances and ownership. Give an FPL team ID to rank only the players in that team.",
    inputSchema: { type: "object", additionalProperties: false, properties: { team_id: { type: "integer", description: "Optional FPL team ID (the number in the address of the manager's Points page)" }, limit: { type: "integer", minimum: 1, maximum: 15, description: "How many (default 5)" } } },
  },
  {
    name: "fixture_run",
    title: "Fixture difficulty",
    description: "Each Premier League club's next fixtures with FPL Lab's expected goals for and against and clean-sheet chance, ranked easiest first for attackers or defenders. Use for 'which teams have the best fixtures' or one club's run.",
    inputSchema: { type: "object", additionalProperties: false, properties: { weeks: { type: "integer", minimum: 1, maximum: 6, description: "Gameweeks to look at (default 4)" }, for: { type: "string", enum: ["attack", "defence"], description: "Rank for attackers (goals expected, default) or defenders (clean sheets)" }, team: { type: "string", description: "Optional: just this club" } } },
  },
  {
    name: "my_team",
    title: "Look at an FPL team",
    description: "Read a manager's current FPL team by its team ID (public FPL data) and give FPL Lab's view: each player's projection, the best starting XI and captain for the coming gameweek, bank, free transfers, chips left, and the best single transfers over the next few weeks within budget (using real selling prices). Nothing is stored.",
    inputSchema: { type: "object", additionalProperties: false, required: ["team_id"], properties: { team_id: { type: "integer", description: "FPL team ID: the number in the address of the manager's Points page on fantasy.premierleague.com" }, weeks: { type: "integer", minimum: 1, maximum: 6, description: "Gameweeks to judge transfers over (default 4)" } } },
  },
];
TOOLS.forEach(t => t.annotations = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: t.name === "my_team" || t.name === "captain_picks" });

const RUN = {
  async gameweek_overview(d) {
    const gw = d.gws[0], dl = deadline(d);
    const avail = d.players.filter(p => p.st === "a" || p.st === "d");
    const caps = avail.slice().sort((a, b) => (b.cap || 0) - (a.cap || 0)).slice(0, 5);
    const lines = [`FPL Lab, gameweek ${gw}. Deadline ${when(dl)} (first kick-off ${when(d.first_kickoff && new Date(d.first_kickoff))}).`, "", "Top captain picks:"];
    caps.forEach((p, i) => lines.push(`${i + 1}. ${p.n} (${d.T[p.t].short}) v ${oppText(d, p.t, gw)}: ${f1(p.cap)} points expected, ${pc(p.haul)} chance of 10+, ${pc(p.blank)} chance of a blank, ${f1(p.own)}% owned`));
    lines.push("", "Best in each position this week:");
    [1, 2, 3, 4].forEach(pos => {
      const top = avail.filter(p => p.pos === pos).sort((a, b) => (b.ep[0] || 0) - (a.ep[0] || 0)).slice(0, 3);
      lines.push(`${POS[pos]}: ${top.map(p => `${p.n} ${f1(p.ep[0])} (${money(p.price)})`).join(", ")}`);
    });
    lines.push("", `Fixtures (expected goals, ${d.fixtures.some(f => f.ph != null) ? "bookmakers’ win/draw/win" : ""}):`);
    d.fixtures.filter(f => f.gw === gw).sort((a, b) => String(a.ko).localeCompare(String(b.ko))).forEach(f => {
      lines.push(`${d.T[f.h].name} ${f1(f.lh)} v ${f1(f.la)} ${d.T[f.a].name}${f.ph != null ? ` (${pc(f.ph)} / ${pc(f.pd)} / ${pc(f.pa)})` : ""}`);
    });
    const a = d.accuracy || {};
    if (a.mae != null) lines.push("", `Track record this season (${a.gws} gameweeks, each re-run with the data available before its deadline${a.live ? `; for ${a.live} of them the forecast was also saved before the deadline` : ""}): typical miss ${a.mae.toFixed(2)} points a player against ${a.mae_fpl.toFixed(2)} for FPL’s own figure (recent points average times chance of playing); closer than FPL in ${a.wins} of ${a.gws} weeks. FPL Lab’s captain averaged ${f1(a.cap)} points against ${f1(a.cap_fpl)} for FPL’s top pick.`);
    return lines.join("\n") + footer(d);
  },

  async find_players(d, a) {
    const n = clampN(a.weeks ?? 1, 1, 6, 1), lim = clampN(a.limit ?? 10, 1, 25, 10);
    let ps = d.players.slice();
    if (a.position) { const k = POS_IN[norm(a.position)] || { GK: 1, DEF: 2, MID: 3, FWD: 4 }[String(a.position).toUpperCase()]; if (k) ps = ps.filter(p => p.pos === k); }
    if (a.team) { const t = findTeam(d, a.team); if (!t) throw new Error(`No club called “${a.team}”.`); ps = ps.filter(p => p.t === t.id); }
    if (a.max_price != null) ps = ps.filter(p => p.price <= +a.max_price + 1e-9);
    if (a.min_price != null) ps = ps.filter(p => p.price >= +a.min_price - 1e-9);
    if (a.max_ownership != null) ps = ps.filter(p => (p.own || 0) <= +a.max_ownership);
    if (!a.include_unavailable) ps = ps.filter(p => p.st === "a" || p.st === "d");
    const val = p => a.sort === "value" ? sum(p.ep, n) / p.price : sum(p.ep, n);
    ps.sort((x, y) => val(y) - val(x));
    if (!ps.length) return "No players match those filters.";
    const head = `Top ${Math.min(lim, ps.length)} by FPL Lab ${a.sort === "value" ? "points per £m" : "projected points"} over ${n === 1 ? `gameweek ${d.gws[0]}` : `gameweeks ${d.gws[0]}-${d.gws[n - 1]}`}:`;
    return [head, ...ps.slice(0, lim).map((p, i) => `${i + 1}. ${row(d, p, n)}${a.sort === "value" ? `, ${f1(val(p))} per £m` : ""}`)].join("\n") + footer(d);
  },

  async player_details(d, a) {
    const p = onePlayer(d, a.name), t = d.T[p.t];
    const L = [`${p.fn || p.n} (${p.n}), ${t.name}, ${POS[p.pos]}, ${money(p.price)}, owned by ${f1(p.own)}% of managers.`];
    const st = statusText(p); if (st) L.push(`Status: ${st}.`);
    L.push("", "Projected points (FPL Lab):");
    d.gws.forEach((g, i) => L.push(`GW${g} v ${oppText(d, p.t, g)}: ${f1(p.ep[i])}`));
    L.push(`Six-week total: ${f1(p.ep6)}. FPL’s own figure for next week (recent points average): ${f1(p.fpl)}.`);
    L.push("", `Next gameweek: ${pc(p.haul)} chance of 10+ points, ${pc(p.blank)} chance of 2 or fewer. Expected minutes ${p.mins ?? "–"}, ${pc(p.p60)} chance of playing 60+.`);
    if (p.bd) {
      const parts = Object.entries(p.bd).filter(([, v]) => Math.abs(v) >= 0.05).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${{ app: "appearance", goals: "goals", pens: "penalties", assists: "assists", cs: "clean sheet", gc: "goals conceded", saves: "saves", cards: "cards", defcon: "defensive contributions", bonus: "bonus" }[k] || k} ${v > 0 ? "" : "−"}${f1(Math.abs(v))}`);
      if (parts.length) L.push(`Where next week’s points come from: ${parts.join(", ")}.`);
    }
    if (p.summary) L.push("", p.summary);
    if (p.why && p.why.length) { L.push("", "Why:"); p.why.forEach(([h, s]) => L.push(`- ${h}: ${s}`)); }
    L.push("", `Season so far: ${p.pts ?? 0} points, ${p.g ?? 0} goals, ${p.a ?? 0} assists, ${f1(p.xg90)} xG and ${f1(p.xa90)} xA per 90.${p.pen ? " On penalties." : ""}`);
    if (p.pc) L.push(p.pc > 0 ? "Price: likely to rise soon." : "Price: likely to fall soon.");
    L.push("", `Full page: ${playerLink(d, p)}`);
    return L.join("\n") + footer(d);
  },

  async compare_players(d, a) {
    const names = (Array.isArray(a.names) ? a.names : String(a.names ?? "").split(/,|;|\n|\s+(?:or|and|vs?\.?)\s+/i)).map(n => String(n ?? "").trim()).filter(Boolean);
    const all = names.slice(0, 4).map(n => onePlayer(d, n)), ps = all.filter((p, i) => all.indexOf(p) === i);
    if (ps.length < 2) throw new Error(all.length > 1 ? `Those names are all the same player (${ps[0].n}). Give two to four different players.` : "Give two to four players to compare, for example Haaland and Saka.");
    const L = ["Comparison (FPL Lab projected points):", ""];
    ps.forEach(p => L.push(`${p.n} (${d.T[p.t].short}, ${POS[p.pos]}, ${money(p.price)}, ${f1(p.own)}% owned)${statusText(p) ? ` [${statusText(p)}]` : ""}`));
    L.push("");
    d.gws.forEach((g, i) => L.push(`GW${g}: ` + ps.map(p => `${p.n} ${f1(p.ep[i])} v ${oppText(d, p.t, g)}`).join(" | ")));
    L.push("", "Six weeks: " + ps.map(p => `${p.n} ${f1(p.ep6)}`).join(" | "));
    L.push("Points per £m over six weeks: " + ps.map(p => `${p.n} ${f1(p.ep6 / p.price)}`).join(" | "));
    L.push("Next week haul (10+) / blank: " + ps.map(p => `${p.n} ${pc(p.haul)} / ${pc(p.blank)}`).join(" | "));
    L.push("Expected minutes: " + ps.map(p => `${p.n} ${p.mins ?? "–"}`).join(" | "));
    const best = ps.slice().sort((x, y) => y.ep6 - x.ep6)[0];
    const gap = best.ep6 - ps.filter(p => p !== best).sort((x, y) => y.ep6 - x.ep6)[0].ep6;
    L.push("", gap < 1 ? `Too close to call over six weeks (within ${f1(gap)} points): go with price, fixtures you trust or ownership.` : `${best.n} projects ${f1(gap)} more points over six weeks than the next best.`);
    return L.join("\n") + footer(d);
  },

  async captain_picks(d, a, ctx) {
    const lim = clampN(a.limit ?? 5, 1, 15, 5), gw = d.gws[0];
    let pool = d.players.filter(p => p.st === "a" || p.st === "d"), head = `Captain picks for gameweek ${gw} (FPL Lab):`;
    if (a.team_id) {
      const m = await managerTeam(d, a.team_id, ctx);
      pool = m.ids.map(i => d.P[i]).filter(Boolean);
      head = `Captain picks for ${m.name}, gameweek ${gw}:`;
    }
    const top = pool.sort((x, y) => (y.cap || y.ep[0] || 0) - (x.cap || x.ep[0] || 0)).slice(0, lim);
    const L = [head];
    top.forEach((p, i) => L.push(`${i + 1}. ${p.n} (${d.T[p.t].short}) v ${oppText(d, p.t, gw)}: ${f1(p.cap ?? p.ep[0])} expected (${f1(2 * (p.cap ?? p.ep[0]))} as captain), ${pc(p.haul)} chance of 10+, ${pc(p.blank)} of a blank, ${f1(p.own)}% owned${statusText(p) ? ` [${statusText(p)}]` : ""}`));
    if (top.length > 1) {
      const g = (top[0].cap ?? top[0].ep[0]) - (top[1].cap ?? top[1].ep[0]);
      L.push("", g < 0.3 ? `${top[0].n} and ${top[1].n} are within ${f1(g)} points: a coin flip on expected points, so ownership and how you feel about risk can decide it.` : `${top[0].n} leads by ${f1(g)} expected points.`);
    }
    return L.join("\n") + footer(d);
  },

  async fixture_run(d, a) {
    const n = clampN(a.weeks ?? 4, 1, 6, 4), def = a.for === "defence";
    const gws = d.gws.slice(0, n);
    let teams = d.teams;
    if (a.team) { const t = findTeam(d, a.team); if (!t) throw new Error(`No club called “${a.team}”.`); teams = [t]; }
    const rowsT = teams.map(t => {
      let gf = 0, ga = 0, cs = 0, games = 0; const opp = [];
      gws.forEach(g => {
        const fx = fixturesFor(d, t.id, g);
        if (!fx.length) opp.push(`GW${g} blank`);
        fx.forEach(f => {
          const home = f.h === t.id, xf = home ? f.lh : f.la, xa = home ? f.la : f.lh;
          gf += xf || 0; ga += xa || 0; cs += Math.exp(-(xa || 0)); games++;
          opp.push(`${home ? d.T[f.a].short + " (H)" : d.T[f.h].short + " (A)"} ${f1(xf)}-${f1(xa)}`);
        });
      });
      return { t, gf, ga, cs, games, opp };
    });
    rowsT.sort((x, y) => def ? y.cs - x.cs : y.gf - x.gf);
    const L = [`Fixtures for ${def ? "defenders (clean sheets)" : "attackers (goals expected)"}, gameweeks ${gws[0]}-${gws[gws.length - 1]}, easiest first. Each fixture shows expected goals for-against:`];
    rowsT.forEach((r, i) => L.push(`${i + 1}. ${r.t.name}: ${def ? `${f1(r.cs)} clean sheets expected` : `${f1(r.gf)} goals expected`} in ${r.games} game${r.games === 1 ? "" : "s"}. ${r.opp.join(", ")}`));
    if (teams.length === 1 && teams[0].summary) L.push("", teams[0].summary);
    return L.join("\n") + footer(d);
  },

  async my_team(d, a, ctx) {
    const n = clampN(a.weeks ?? 4, 1, 6, 4);
    const m = await managerTeam(d, a.team_id, ctx);
    if (!m.ids.length) throw new Error("That team has no picks yet.");
    const gw = d.gws[0], { xi, bench } = bestXI(d, m.ids, 0);
    const capOrder = xi.slice().sort((x, y) => (y.cap ?? y.ep[0]) - (x.cap ?? x.ep[0]));
    const L = [`${m.name} (${m.manager}), ${m.points} points, overall rank ${m.rank ? m.rank.toLocaleString("en-GB") : "–"}.`,
      `Bank ${money(m.bank)}, ${m.ft} free transfer${m.ft === 1 ? "" : "s"} for gameweek ${gw}, chips left: ${m.chipsLeft.length ? m.chipsLeft.join(", ") : "none"}.`,
      `(Free transfers are worked out from public FPL history, since FPL only shows the real number to the logged-in manager. FPL also hides transfers made for gameweek ${gw} until its deadline, so if this manager has already made them, the free transfers, squad and bank here are from before those moves: ask them to check the FPL Transfers page.)`, ""];
    L.push(`Best XI for gameweek ${gw} (${f1(xi.reduce((s, p) => s + (p.ep[0] || 0), 0) + (capOrder[0] ? capOrder[0].cap ?? capOrder[0].ep[0] : 0))} points expected with the captain doubled):`);
    [1, 2, 3, 4].forEach(pos => { const g = xi.filter(p => p.pos === pos); if (g.length) L.push(`${POS[pos]}: ${g.map(p => `${p.n}${p === capOrder[0] ? " (C)" : p === capOrder[1] ? " (V)" : ""} ${f1(p.ep[0])} v ${oppText(d, p.t, gw)}`).join(", ")}`); });
    L.push(`Bench: ${bench.map(p => `${p.n} ${f1(p.ep[0])}`).join(", ")}`);
    const flagged = m.ids.map(i => d.P[i]).filter(p => p && statusText(p));
    if (flagged.length) L.push("", "Flags: " + flagged.map(p => `${p.n} (${statusText(p)})`).join("; "));
    // best single transfers within budget and the three-per-club rule
    const own = new Set(m.ids), club = {};
    m.ids.forEach(i => { const p = d.P[i]; if (p) club[p.t] = (club[p.t] || 0) + 1; });
    // judge each move by what it adds to the best XI (captain doubled) each week, so bench swaps don't look valuable
    const xiPts = (ids, w) => { const { xi } = bestXI(d, ids, w); const c = Math.max(0, ...xi.map(p => p.ep[w] || 0)); return xi.reduce((s, p) => s + (p.ep[w] || 0), 0) + c; };
    const base = [...Array(n).keys()].map(w => xiPts(m.ids, w));
    const moves = [];
    m.ids.forEach(i => {
      const out = d.P[i]; if (!out) return;
      const budget = (m.sell[i] ?? out.price) + m.bank;
      const cands = d.players.filter(p => !own.has(p.id) && p.pos === out.pos && p.price <= budget + 1e-9 && p.st === "a" && (p.t === out.t || (club[p.t] || 0) < 3))
        .sort((x, y) => sum(y.ep, n) - sum(x.ep, n)).slice(0, 6);
      let best = null;
      cands.forEach(p => {
        const ids = m.ids.map(x => x === i ? p.id : x);
        const gain = [...Array(n).keys()].reduce((s, w) => s + xiPts(ids, w) - base[w], 0);
        if (!best || gain > best.gain) best = { out, inn: p, gain, left: budget - p.price };
      });
      if (best && best.gain > 0.05) moves.push(best);
    });
    moves.sort((x, y) => y.gain - x.gain);
    L.push("", `Best single transfers over gameweeks ${gw}-${d.gws[n - 1]}, judged by the points they add to your best XI each week (using your selling prices):`);
    if (!moves.length) L.push("None gains points: hold.");
    moves.slice(0, 5).forEach((mv, i) => {
      const verdict = m.ft >= 1 ? (mv.gain >= 4 ? "Worth a free transfer" : mv.gain >= 1.5 ? "Marginal: worth it if the transfer would otherwise go to waste" : "Not worth a transfer") : (mv.gain > 6 ? "Worth a −4 hit" : "Not worth a −4 hit");
      L.push(`${i + 1}. ${mv.out.n} (sell ${money(m.sell[mv.out.id] ?? mv.out.price)}) → ${mv.inn.n} (${d.T[mv.inn.t].short}, ${money(mv.inn.price)}): +${f1(mv.gain)} points, ${money(mv.left)} left. ${verdict}.`);
    });
    L.push("", `Plan it move by move, with the solver, at ${d.site} (load team ID ${m.id}).`);
    return L.join("\n") + footer(d);
  },
};

// ---------- MCP plumbing ----------
const INSTRUCTIONS = "FPL Lab gives Fantasy Premier League projections for every player (expected points for the next six gameweeks), captain picks, fixture difficulty and a look at any manager's team by FPL team ID. Projections come from a model built on match and shot data and checked against real results every week. Use gameweek_overview for general questions, find_players for shortlists, player_details or compare_players for specific players, captain_picks for the armband, fixture_run for fixtures, and my_team when the user gives their FPL ID. Present numbers as estimates, not certainties, and don't present them as betting advice.";

async function handle(msg, env, ctx) {
  const { id, method } = msg || {}, params = (msg && msg.params) || {};
  const isNote = id === undefined || id === null;
  const ok = result => (isNote ? null : { jsonrpc: "2.0", id, result });
  const err = (code, message) => (isNote ? null : { jsonrpc: "2.0", id, error: { code, message } });
  if (!msg || msg.jsonrpc !== "2.0" || typeof method !== "string") return err(-32600, "Invalid request");
  switch (method) {
    case "initialize": {
      const want = params.protocolVersion;
      return ok({ protocolVersion: PROTOCOLS.includes(want) ? want : PROTOCOLS[0], capabilities: { tools: { listChanged: false } },
        serverInfo: { name: "fpl-lab", title: "FPL Lab", version: VERSION, websiteUrl: SITE }, instructions: INSTRUCTIONS });
    }
    case "ping": return ok({});
    case "tools/list": return ok({ tools: TOOLS });
    case "resources/list": return ok({ resources: [] });
    case "prompts/list": return ok({ prompts: [] });
    case "tools/call": {
      const fn = Object.hasOwn(RUN, String(params.name)) ? RUN[params.name] : null;
      if (!fn) return err(-32602, `Unknown tool: ${params.name}`);
      try {
        const d = await loadData(env, ctx);
        const args = params.arguments;
        const text = await fn(d, args && typeof args === "object" && !Array.isArray(args) ? args : {}, ctx);
        return ok({ content: [{ type: "text", text }] });
      } catch (e) {
        // our own messages are plain Errors; anything else is a slip in the request (or in here) and gets a plain sentence
        const own = e && e.constructor === Error;
        if (!own) console.log(`${params.name}: ${e && e.stack}`);
        return ok({ content: [{ type: "text", text: own ? e.message : "FPL Lab couldn’t make sense of that request. Check the names and numbers in it and try again." }], isError: true });
      }
    }
    default:
      if (method.startsWith("notifications/")) return null;
      return err(-32601, `Method not found: ${method}`);
  }
}

const CORS = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, GET, OPTIONS", "Access-Control-Allow-Headers": "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Authorization", "Access-Control-Expose-Headers": "Mcp-Session-Id" };
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...CORS } });

const PAGE = site => `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FPL Lab connector</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 20px;color:#0E1726}code{background:#eef1f6;padding:2px 6px;border-radius:4px}</style>
<h1>FPL Lab connector</h1><p>This address lets Claude, ChatGPT and other AI assistants read <a href="${site}">FPL Lab</a>’s Fantasy Premier League projections: captain picks, players, fixtures and a look at any team by FPL ID.</p>
<p><b>Add it to Claude:</b> Settings › Connectors › Add custom connector, then paste <code>https://HOST/mcp</code>. No login needed.</p>
<p>Nothing is stored. Projections are estimates, not advice. FPL Lab isn’t affiliated with the Premier League.</p>`;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    if (url.pathname === "/" && request.method === "GET")
      return new Response(PAGE((env.SITE_URL || SITE)).replace("HOST", url.host), { headers: { "Content-Type": "text/html; charset=utf-8" } });
    if (url.pathname === "/health") return json({ ok: true, name: "FPL Lab connector", version: VERSION });
    if (url.pathname !== "/mcp" && url.pathname !== "/mcp/") return new Response("Not found", { status: 404, headers: CORS });
    if (request.method === "GET" || request.method === "DELETE") return new Response("This server answers POST only (no event stream).", { status: 405, headers: { Allow: "POST", ...CORS } });
    if (request.method !== "POST") return new Response("Method not allowed", { status: 405, headers: CORS });
    if (env.LIMITER) {
      try { const { success } = await env.LIMITER.limit({ key: request.headers.get("CF-Connecting-IP") || "anon" }); if (!success) return json({ jsonrpc: "2.0", id: null, error: { code: -32000, message: "Too many requests: wait a minute and try again" } }, 429); } catch (e) {}
    }
    let body;
    try { body = await request.json(); } catch (e) { return json({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }, 400); }
    if (Array.isArray(body)) {
      const out = (await Promise.all(body.slice(0, 20).map(m => handle(m, env, ctx)))).filter(Boolean);
      return out.length ? json(out) : new Response(null, { status: 202, headers: CORS });
    }
    const res = await handle(body, env, ctx);
    return res ? json(res) : new Response(null, { status: 202, headers: CORS });
  },
};
