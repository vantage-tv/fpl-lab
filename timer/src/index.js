// FPL Lab timer: a Cloudflare Worker that wakes every 5 minutes and starts the GitHub workflows when they are due.
//
//   update.yml (data)    02:05, 08:00 and 18:00 UTC; every hour in the last 12 hours before a deadline, then 90 and 40
//                        minutes before it, and an hour after it
//   live.yml (scores)    every quarter of an hour while a match is on
//
// Nothing is stored. Each start time ("slot") is worked out from the clock and the site's status.json, and GitHub's own
// list of runs says whether a slot has been dealt with, so a missed wake-up is caught up and no slot is started twice.
// GET / shows what it last saw and what's next (no secrets, and it can't start anything).

const MIN = 60000, HOUR = 60 * MIN;
const WORKFLOWS = { data: "update.yml", live: "live.yml" };     // nothing else can ever be started
const DAILY = [[2, 5], [8, 0], [18, 0]];                        // UTC: after price changes, and after the source's two refreshes
const SPARE = [[5, 0], [11, 0], [14, 0], [21, 0]];              // added while status.json is missing, so deadlines aren't left to luck
const BEFORE = [...Array(11).keys()].map(i => (12 - i) * 60).concat(90, 40);   // minutes before a deadline: 12h to 2h, 1h30, 40 min
const AFTER = 60;                                               // minutes after it: the new gameweek's first numbers
const LATE = { data: 3 * HOUR, live: 12 * MIN };                // how late a missed slot may still be started
const MATCH = 150 * MIN;                                        // kick-off to final whistle and first bonus points

export const parse = s => {
  const ms = x => { const t = Date.parse(x); return Number.isFinite(t) ? t : null; };
  if (!s || typeof s !== "object") return { ok: false, generated: null, deadlines: [], kickoffs: [] };
  const list = (a, f) => (Array.isArray(a) ? a : []).map(f).filter(x => x != null).sort((x, y) => x - y);
  return { ok: ms(s.generated) != null, generated: ms(s.generated), deadlines: list(s.deadlines, d => ms(d && d.at)), kickoffs: list(s.kickoffs, ms) };
};

// Every data slot between two moments, oldest first.
export function dataSlots(st, from, to) {
  const out = new Set();
  for (const d of st.deadlines) for (const m of BEFORE.map(x => -x).concat(AFTER)) out.add(d + m * MIN);
  const day0 = Math.floor(from / (24 * HOUR)) * 24 * HOUR;
  for (let day = day0; day <= to; day += 24 * HOUR) for (const [h, m] of DAILY.concat(st.ok ? [] : SPARE)) {
    const t = day + h * HOUR + m * MIN;
    // Around a deadline the hourly runs do the job, and FPL is closed for a while just after it.
    if (!st.deadlines.some(d => t > d - 12.5 * HOUR && t < d + 2 * HOUR)) out.add(t);
  }
  return [...out].filter(t => t >= from && t <= to).sort((a, b) => a - b);
}
export function liveSlots(st, from, to) {
  const out = [], q = 15 * MIN;
  for (let t = Math.ceil(from / q) * q; t <= to; t += q) if (st.kickoffs.some(k => t > k && t <= k + MATCH)) out.push(t);
  return out;
}

// The slot that needs starting now, or null. Only the latest one counts: a newer slot replaces an older missed one.
export function due(kind, st, now) {
  const slot = (kind === "data" ? dataSlots : liveSlots)(st, now - LATE[kind], now).pop();
  if (slot == null) return null;
  // Too late to help this deadline, and FPL closes at it: wait for the run an hour after.
  if (kind === "data" && st.deadlines.some(d => now > d - 10 * MIN && now < d + AFTER * MIN)) return null;
  if (kind === "data" && st.generated >= slot) return null;     // the site already has data from after it
  return slot;
}

// runs: GitHub's recent runs, [{path, event, status, conclusion, created_at}]. A run that was pushed out of the queue
// before it began doesn't count, but two starts for one slot is the limit whatever happened to them.
export function handled(kind, slot, runs) {
  const mine = (runs || []).filter(r => {
    const f = String(r.path || "").split("@")[0].split("/").pop();
    return f === WORKFLOWS[kind] || (kind === "live" && f === WORKFLOWS.data);      // a data run brings live scores too
  });
  if (mine.some(r => r.status !== "completed" && r.event === "schedule" && kind === "data")) return true;   // GitHub's own run is under way: look again in 5 minutes
  const own = mine.filter(r => r.event === "workflow_dispatch" && Date.parse(r.created_at) >= slot);
  return own.some(r => r.conclusion !== "cancelled") || own.length >= 2;
}

const gh = (env, path, init = {}) => fetch(`https://api.github.com/repos/${env.REPO}/actions/${path}`, {
  ...init, headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "fpl-lab-timer" },
});
async function recentRuns(env, since) {
  const r = await gh(env, `runs?per_page=50&created=${encodeURIComponent(">=" + new Date(since).toISOString().slice(0, 19) + "Z")}`);
  if (!r.ok) throw new Error(`GitHub refused to list the runs (${r.status})`);
  return (await r.json()).workflow_runs || [];
}
async function startRun(env, kind) {
  const r = await gh(env, `workflows/${WORKFLOWS[kind]}/dispatches`, { method: "POST", body: JSON.stringify({ ref: env.BRANCH || "main" }) });
  if (!r.ok) throw new Error(`GitHub refused to start ${WORKFLOWS[kind]} (${r.status})`);
}

// What Charles should hear about. Each has a title (which also stops repeats) and a sentence.
// seen: {st: status.json, code: its reply, mcp: mcp.json's reply}; 0 means no answer at all. A dead site usually answers
// with Cloudflare's own error page (502, 522, 530...), so anything but a page or a "not found" counts as down.
export function problems({ st, code, mcp }, now, error) {
  const out = [], age = st.generated == null ? null : (now - st.generated) / HOUR, h = x => x.toFixed(1).replace(/\.0$/, "");
  const dl = st.deadlines.find(d => d > now);
  if (error) out.push(["The timer can’t start runs", `${error}. If it says 401 or 403, the GitHub token has probably expired: make a new one (SETUP.md, “The timer”).`]);
  const down = c => !c || (c >= 400 && c !== 404);
  if (down(code) && down(mcp)) out.push(["FPL Lab isn’t answering", "fpllab.co.uk didn’t load twice in a row. Open it on your phone, then look at the Workers page on Cloudflare."]);
  if (age == null && (code === 404 || code === 200)) out.push(["FPL Lab’s status file is missing", "The timer can’t see the deadlines, so it’s running on fixed times. Run “Update FPL data” on GitHub to put the file back."]);
  else if (age != null && dl && dl - now <= 6 * HOUR && age > 3) out.push(["Old data before the deadline", `The site’s data is ${h(age)} hours old and the deadline is in ${h((dl - now) / HOUR)} hours. Run “Update FPL data” on GitHub.`]);
  else if (age > 14) out.push(["FPL Lab’s data is old", `The last update was ${h(age)} hours ago. Look at the “Update FPL data” runs on GitHub.`]);
  if (mcp === 404) out.push(["The connector’s data is missing", "mcp.json isn’t on the site, so Claude and ChatGPT can’t read FPL Lab. The next data run puts it back."]);
  return out;
}
// One message per problem every 4 hours. ntfy keeps the last 12 hours of messages, so it's asked what was already sent.
async function tell(env, list, now) {
  if (!env.NTFY_TOPIC || !list.length) return [];
  const base = "https://ntfy.sh/", topic = encodeURIComponent(env.NTFY_TOPIC);
  let sent;
  try {
    const r = await fetch(`${base}${topic}/json?poll=1&since=4h`);
    if (!r.ok) throw new Error(String(r.status));
    sent = new Set((await r.text()).split("\n").filter(Boolean).map(l => { try { return JSON.parse(l).title; } catch (e) { return null; } }));
  } catch (e) {
    if (now % (4 * HOUR) >= 5 * MIN) return [];                 // can't check: at most one round every 4 hours
    sent = new Set();
  }
  const fresh = list.filter(([title]) => !sent.has(title));
  for (const [title, message] of fresh)
    await fetch(base, { method: "POST", body: JSON.stringify({ topic: env.NTFY_TOPIC, title, message, tags: ["warning"], click: `https://github.com/${env.REPO}/actions` }) }).catch(() => {});
  return fresh.map(x => x[0]);
}

async function look(env) {
  const site = (env.SITE_URL || "https://fpllab.co.uk/").replace(/\/?$/, "/");
  const ask = async (name, method) => {
    for (let i = 0; ; i++) try {
      const r = await fetch(site + name, { method });
      if (r.ok || r.status === 404 || i) return r;
    } catch (e) { if (i) return null; }
  };
  const [s, m] = await Promise.all([ask("status.json", "GET"), ask("mcp.json", "HEAD")]);
  return { st: parse(s && s.ok ? await s.json().catch(() => null) : null), code: s ? s.status : 0, mcp: m ? m.status : 0 };
}

export async function tick(env, now) {
  const seen = await look(env), st = seen.st, started = []; let error = null;
  const want = ["data", "live"].map(k => [k, due(k, st, now)]).filter(x => x[1] != null);
  if (!env.GITHUB_TOKEN) { if (want.length) error = "The timer has no GitHub token yet"; }
  else if (want.length) try {
    const runs = await recentRuns(env, Math.min(...want.map(x => x[1])) - 30 * MIN);
    for (const [kind, slot] of want) {
      if (handled(kind, slot, runs)) continue;
      if (kind === "live" && started.includes("data")) continue;      // the data run just started brings live scores too
      await startRun(env, kind); started.push(kind);
    }
  } catch (e) { error = e.message; }
  const told = await tell(env, problems(seen, now, error), now).catch(() => []);
  console.log(JSON.stringify({ at: new Date(now).toISOString(), due: want.map(([k, t]) => `${k} ${new Date(t).toISOString()}`), started, error, told }));
  return { started, error, told };
}

export default {
  async scheduled(event, env, ctx) { ctx.waitUntil(tick(env, Date.now())); },
  async fetch(request, env) {
    if (request.method !== "GET" || new URL(request.url).pathname !== "/") return new Response("Not found", { status: 404 });
    const now = Date.now(), seen = await look(env), st = seen.st, iso = a => a.map(t => new Date(t).toISOString().slice(0, 16) + "Z");
    return new Response(JSON.stringify({
      name: "FPL Lab timer", token_set: !!env.GITHUB_TOKEN, alerts_set: !!env.NTFY_TOPIC, status_file: st.ok, connector_file: seen.mcp === 200,
      data_from: st.generated == null ? null : new Date(st.generated).toISOString(), problems: problems(seen, now, null).map(x => x[1]),
      next_data_runs: iso(dataSlots(st, now, now + 3 * 24 * HOUR).slice(0, 8)), next_live_runs: iso(liveSlots(st, now, now + 7 * 24 * HOUR).slice(0, 4)),
    }, null, 1), { headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
  },
};
