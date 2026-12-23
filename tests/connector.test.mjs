// The AI connector (mcp/) and the site relay (site-worker/), with saved data and pretend FPL and GitHub replies.
//   node tests/connector.test.mjs          (a few seconds; needs Python for the engine's mcp_export; no internet)
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), ".."), tmp = mkdtempSync(join(tmpdir(), "connector-"));
const load = async (from, name) => { writeFileSync(join(tmp, name), readFileSync(join(root, from))); return (await import(pathToFileURL(join(tmp, name)))).default; };
const mcp = await load("mcp/src/index.js", "a.mjs"), cold = await load("mcp/src/index.js", "b.mjs"), relay = await load("site-worker/src/index.js", "c.mjs");
// mcp.json made by the engine from the saved data.json, exactly as live.yml does it
writeFileSync(join(tmp, "data.json"), gunzipSync(readFileSync(join(root, "tests/fixtures/data-gw17.json.gz"))));
execFileSync("python3", ["-B", join(root, "engine/live.py"), "--extras", tmp]);
const MCP = readFileSync(join(tmp, "mcp.json"), "utf8"), HIST = JSON.parse(readFileSync(join(root, "tests/fixtures/histories.json"))), SQUAD = JSON.parse(readFileSync(join(root, "tests/fixtures/squads.json")))[0];
rmSync(tmp, { recursive: true });

let bad = 0, n = 0;
const ok = (name, pass, extra = "") => { n++; if (!pass) bad++; console.log(`${pass ? "ok  " : "FAIL"} ${name}${pass ? "" : ": " + String(extra).slice(0, 400)}`); };

// ---- the connector
let site = "up", hist = { current: [], chips: [] };
const J = (x, status = 200) => new Response(typeof x === "string" ? x : JSON.stringify(x), { status }), kept = new Map();
globalThis.caches = { default: { async match(k) { const v = kept.get(k.url); return v && new Response(v); }, async put(k, r) { if (k.url.includes("spare")) kept.set(k.url, await r.text()); } } };
globalThis.fetch = async url => {
  if (String(url).endsWith("/mcp.json")) { if (site === "down") throw new TypeError("network"); return site === "up" ? J(MCP) : J("", 404); }
  const p = String(url).split("/api/")[1], cur = hist.current.length ? hist.current.at(-1).event : 16;
  if (p === "entry/404/") return J("", 404);
  if (/^entry\/\d+\/$/.test(p)) return J({ name: "Test team", player_first_name: "A", player_last_name: "B", current_event: cur, summary_overall_points: 900, summary_overall_rank: 1000 });
  if (p.endsWith("/history/")) return J(hist);
  if (p.endsWith("/transfers/")) return J([]);
  if (p.endsWith("/picks/")) return J({ picks: SQUAD.ids.map((e, i) => ({ element: e, position: i + 1 })), entry_history: { bank: 44 } });
  throw new Error("unexpected " + url);
};
const jobs = [], ctx = { waitUntil: p => jobs.push(p) };
const rpc = async (body, w = mcp) => { const r = await w.fetch(new Request("https://mcp.example/mcp", { method: "POST", body: JSON.stringify(body) }), {}, ctx); return r.status === 202 ? null : r.json(); };
const call = async (name, args, w) => { const r = await rpc({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }, w); return r.result ? { text: r.result.content[0].text, error: !!r.result.isError } : { rpc: r.error }; };

const list = (await rpc({ jsonrpc: "2.0", id: 1, method: "tools/list" })).result.tools.map(t => t.name);
ok("seven tools listed", list.length === 7);
for (const [name, args, want] of [["gameweek_overview", {}, /gameweek 17/], ["find_players", { position: "MID", max_price: 7 }, /^Top 10/], ["player_details", { name: "Haaland" }, /Six-week total/],
  ["compare_players", { names: ["Haaland", "Saka"] }, /Six weeks/], ["captain_picks", {}, /Captain picks/], ["captain_picks", { team_id: 5 }, /Test team/], ["fixture_run", { team: "Arsenal" }, /GW|goals expected/], ["my_team", { team_id: 5 }, /free transfer/]]) {
  const r = await call(name, args); ok(`${name} ${JSON.stringify(args)}`, !r.error && want.test(r.text || "") && !/undefined|NaN|\[object/.test(r.text), JSON.stringify(r));
}
const o = (await call("gameweek_overview", {})).text;
ok("the track record says the weeks were re-run", /gameweeks, each re-run/.test(o) && !/checked before each deadline/.test(o), o.slice(-500));

// clumsy requests get a plain sentence, never a code error
const plain = r => (r.error || r.rpc) && !/undefined|not a function|reading|TypeError|iterable|constructor\b.*native/.test(JSON.stringify(r));
let r = await call("compare_players", { names: ["Haaland", "haaland"] }); ok("the same player twice", plain(r) && /same player \(Haaland\)/.test(r.text), JSON.stringify(r));
r = await call("compare_players", { names: ["Haaland", "Haaland", "Saka"] }); ok("a repeat among others is dropped", !r.error && (r.text.match(/^Haaland \(/gm) || []).length === 1, JSON.stringify(r));
r = await call("compare_players", { names: "Haaland or Saka" }); ok("names as one piece of text", !r.error && /Saka/.test(r.text), JSON.stringify(r));
for (const names of ["Haaland", 7, null, {}, [null, undefined], [{}, {}]]) { r = await call("compare_players", { names }); ok(`names = ${JSON.stringify(names)}`, plain(r), JSON.stringify(r)); }
for (const name of ["constructor", "toString", "__proto__", "nope", undefined, 5]) { r = await call(name, {}); ok(`a tool called ${name}`, r.rpc && r.rpc.code === -32602, JSON.stringify(r)); }
for (const args of [null, "x", [1], 3]) { r = await call("player_details", args); ok(`arguments = ${JSON.stringify(args)}`, plain(r), JSON.stringify(r)); }
r = await call("my_team", { team_id: 404 }); ok("a team that isn't there", /No FPL team has that ID/.test(r.text));
r = await call("my_team", { team_id: "abc" }); ok("a team ID that isn't a number", /Give an FPL team ID/.test(r.text));
ok("null params", (await rpc({ jsonrpc: "2.0", id: 1, method: "initialize", params: null })).result.serverInfo.name === "fpl-lab");

// free transfers against 48 real managers' histories: the count before a week must explain the points FPL took for it
let weeks = 0, wrong = 0;
for (const h of HIST) for (let k = 1; k < h.weeks.length; k++) {
  const [gw, moves, cost] = h.weeks[k]; if (!moves || h.chips.some(c => c[1] === gw && /wildcard|freehit/.test(c[0]))) continue;
  hist = { current: h.weeks.slice(0, k).map(([event, event_transfers, event_transfers_cost]) => ({ event, event_transfers, event_transfers_cost })), chips: h.chips.filter(c => c[1] < gw).map(([name, event]) => ({ name, event })) };
  const ft = +(await call("my_team", { team_id: 5 })).text.match(/(\d) free transfer/)[1]; weeks++;
  if (Math.max(0, moves - ft) * 4 !== cost) wrong++;
}
ok(`free transfers agree with the hits FPL charged in all ${weeks} weeks`, weeks > 150 && !wrong, `${wrong} wrong`);

// the site loses mcp.json: a Worker that has just started uses the spare copy
await Promise.all(jobs); site = "missing";
r = await call("find_players", {}, cold); ok("mcp.json gone from the site: the spare copy answers", !r.error && /^Top/.test(r.text), JSON.stringify(r));
kept.clear(); const cold2 = (await import("data:text/javascript," + encodeURIComponent(readFileSync(join(root, "mcp/src/index.js"), "utf8")))).default;
site = "down"; r = await call("find_players", {}, cold2); ok("no copy anywhere: a plain message", r.error && /didn’t load/.test(r.text), JSON.stringify(r));

// ---- the site relay: small "not changed" replies, a page that's never stale, no framing
const lm = "Tue, 22 Dec 2026 22:55:00 GMT";
globalThis.fetch = async (u, i) => { const page = u.endsWith("/"), h = { "Cache-Control": "max-age=600", "Last-Modified": lm, Expires: lm, ...(page ? {} : { ETag: 'W/"v1"' }) };
  return i.headers["If-None-Match"] === 'W/"v1"' && !page ? new Response(null, { status: 304, headers: h }) : u.includes("nope") ? new Response("nf", { status: 404, headers: h }) : new Response("body", { status: 200, headers: h }); };
const get = (p, h = {}) => relay.fetch(new Request("https://fpllab.co.uk" + p, { headers: h }), {});
let q = await get("/"); ok("the page is checked on every visit", q.status === 200 && q.headers.get("cache-control") === "no-cache" && !q.headers.get("expires"));
ok("no other site may frame it", q.headers.get("x-frame-options") === "SAMEORIGIN" && /frame-ancestors/.test(q.headers.get("content-security-policy")));
ok("page not changed: 304", (await get("/", { "If-Modified-Since": lm })).status === 304);
ok("page changed since: 200", (await get("/", { "If-Modified-Since": "Mon, 21 Dec 2026 22:55:00 GMT" })).status === 200);
ok("data not changed: 304", (await get("/data.json", { "If-None-Match": 'W/"v1"' })).status === 304);
ok("another version's tag: 200, even with a later date", (await get("/data.json", { "If-None-Match": '"v0"', "If-Modified-Since": "Fri, 25 Dec 2026 00:00:00 GMT" })).status === 200);
ok("status.json is always fresh", (await get("/status.json")).headers.get("cache-control") === "no-cache");
ok("icons keep their own time limit", (await get("/icon.png")).headers.get("cache-control") === "max-age=600");
ok("a missing file isn't remembered", (await get("/nope.png")).headers.get("cache-control") === "no-cache");
console.log(`${n - bad} passed, ${bad} failed`);
process.exit(bad ? 1 : 0);
