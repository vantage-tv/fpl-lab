// The timer Worker (timer/) against the real GW17 to GW20 times, with a pretend GitHub, site and ntfy.
//   node tests/timer.test.mjs
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), ".."), tmp = mkdtempSync(join(tmpdir(), "timer-"));
writeFileSync(join(tmp, "t.mjs"), readFileSync(join(root, "timer/src/index.js")));   // .mjs so Node reads it as a module
const T = await import(pathToFileURL(join(tmp, "t.mjs")));
rmSync(tmp, { recursive: true });

let bad = 0, n = 0;
const ok = (name, pass, extra = "") => { n++; if (!pass) bad++; console.log(`${pass ? "ok  " : "FAIL"} ${name}${pass ? "" : " " + extra}`); };
const MIN = 60000, HOUR = 60 * MIN, t = s => Date.parse(s + ":00Z"), z = x => new Date(x).toISOString().slice(5, 16).replace("T", " ");
const DL = [[17, "2026-12-26T11:00"], [18, "2026-12-29T18:00"], [19, "2027-01-01T18:30"], [20, "2027-01-05T18:00"]];
const KO = ["2026-12-26T12:30", "2026-12-26T15:00", "2026-12-26T17:30", "2026-12-26T20:00", "2026-12-27T14:00", "2026-12-27T16:30", "2026-12-27T19:00",
  "2026-12-29T19:30", "2026-12-29T20:15", "2026-12-30T19:30", "2026-12-30T20:15", "2027-01-01T20:00", "2027-01-02T12:30", "2027-01-02T15:00", "2027-01-02T17:30",
  "2027-01-03T14:00", "2027-01-03T16:30", "2027-01-05T19:30", "2027-01-05T20:15", "2027-01-06T19:30", "2027-01-06T20:15", "2027-01-07T20:00"];
const LOG = console.log;

// A pretend world, five minutes at a time. o: skip(now) = this wake-up is lost, broken(now) = GitHub refuses, runs = GitHub's own runs, ...
async function play(from, to, o = {}) {
  let now = from, gen = o.gen ?? from - 2 * HOUR, id = 0;
  const runs = (o.runs || []).map(r => ({ path: ".github/workflows/update.yml", event: "schedule", ...r, id: ++id })), starts = [], ntfy = [], errors = [];
  const took = r => (r.path.includes("update") ? 4 : 2) * MIN;
  const settle = () => runs.forEach(r => { const end = Date.parse(r.created_at) + took(r); if (r.status !== "completed" && now >= end) { r.status = "completed"; r.conclusion = o.fail ? "failure" : "success"; if (r.path.includes("update") && !o.fail) gen = Date.parse(r.created_at); } });
  const status = () => ({ generated: new Date(gen).toISOString(), last_gw: 16, next_gw: 17,
    deadlines: DL.filter(([, d]) => t(d) > gen).map(([gw, d]) => ({ gw, at: d + ":00Z" })), kickoffs: KO.filter(k => t(k) + 2 * HOUR > gen).map(k => k + ":00Z") });
  globalThis.fetch = async (url, init = {}) => {
    const J = (x, status = 200) => new Response(x == null ? null : typeof x === "string" ? x : JSON.stringify(x), { status });
    if (url.startsWith("https://ntfy.sh/")) {
      if (o.ntfyDown && init.method !== "POST") return J("", 429);
      if (init.method === "POST") { ntfy.push({ at: now, ...JSON.parse(init.body) }); return J({}); }
      return J(ntfy.filter(m => m.at > now - 4 * HOUR).map(m => JSON.stringify(m)).join("\n"));
    }
    if (url.endsWith("status.json")) return o.noStatus ? J("", 404) : J(status());
    if (url.endsWith("mcp.json")) return J(null, o.noMcp ? 404 : 200);
    if (!url.startsWith("https://api.github.com/repos/vantage-tv/fpl-lab/actions/")) throw new Error("unexpected address " + url);
    if (init.headers.Authorization !== "Bearer test-token") throw new Error("no token sent");
    if (o.broken && o.broken(now)) return J("", 401);
    if (init.method === "POST") {
      const wf = url.match(/workflows\/(.+)\/dispatches$/)[1]; starts.push({ at: now, wf });
      runs.push({ id: ++id, path: ".github/workflows/" + wf, event: "workflow_dispatch", status: "in_progress", conclusion: null, created_at: new Date(now + 2000).toISOString() });
      if (o.cancelFirst && starts.filter(s => s.wf === wf).length === 1) Object.assign(runs.at(-1), { status: "completed", conclusion: "cancelled" });
      return J(null, 204);
    }
    const since = Date.parse(decodeURIComponent(url.match(/created=([^&]+)/)[1]).slice(2));
    return J({ workflow_runs: runs.filter(r => Date.parse(r.created_at) >= since && Date.parse(r.created_at) <= now + 5000).reverse() });
  };
  console.log = () => {};
  for (; now <= to; now += 5 * MIN) {
    settle(); if (o.skip && o.skip(now)) continue;
    const jitter = now + 7000, r = await T.tick({ GITHUB_TOKEN: o.noToken ? undefined : "test-token", NTFY_TOPIC: "x", REPO: "vantage-tv/fpl-lab", BRANCH: "main", SITE_URL: "https://fpllab.co.uk/" }, jitter);
    if (r.error) errors.push(r.error);
    if (o.twice) await T.tick({ GITHUB_TOKEN: "test-token", REPO: "vantage-tv/fpl-lab" }, jitter + 30000);
  }
  console.log = LOG;
  return { data: starts.filter(s => s.wf === "update.yml").map(s => z(s.at)), live: starts.filter(s => s.wf === "live.yml").map(s => z(s.at)), other: starts.filter(s => !/^(update|live)\.yml$/.test(s.wf)), ntfy, errors };
}
const same = (name, got, want) => ok(name, JSON.stringify(got) === JSON.stringify(want), `\n      got  ${got.join(", ")}\n      want ${want.join(", ")}`);
const day = (d, ...hm) => hm.map(x => `${d} ${x}`);

// ---- the four gameweeks
let r = await play(t("2026-12-24T00:00"), t("2026-12-24T23:55"));
same("a quiet day: 02:05, 08:00 and 18:00", r.data, day("12-24", "02:05", "08:00", "18:00")); ok("no live runs without a match", !r.live.length);
r = await play(t("2026-12-25T12:00"), t("2026-12-26T12:25"));
same("GW17 (deadline 26 Dec 11:00): hourly from 23:00, then 09:30 and 10:20, then 12:00", r.data,
  [...day("12-25", "18:00", "23:00"), ...day("12-26", "00:00", "01:00", "02:00", "03:00", "04:00", "05:00", "06:00", "07:00", "08:00", "09:00", "09:30", "10:20", "12:00")]);
r = await play(t("2026-12-26T12:00"), t("2026-12-27T00:00"), { gen: t("2026-12-26T12:00") });
ok("26 Dec: live runs every quarter of an hour from 12:45 to 22:30, none missing", r.live[0] === "12-26 12:45" && r.live.at(-1) === "12-26 22:30" && r.live.length >= 38, r.live.join());
same("26 Dec evening data run", r.data, ["12-26 18:00"]);
r = await play(t("2026-12-29T03:00"), t("2026-12-30T01:00"), { gen: t("2026-12-29T02:05") });
same("GW18 (29 Dec 18:00): no run while FPL is closed for the deadline", r.data, day("12-29", "06:00", "07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "16:30", "17:20", "19:00"));
same("GW18 first night's live runs", r.live, day("12-29", "19:45", "20:00", "20:15", "20:30", "20:45", "21:00", "21:15", "21:30", "21:45", "22:00", "22:15", "22:30", "22:45"));
r = await play(t("2027-01-01T03:00"), t("2027-01-01T23:55"), { gen: t("2027-01-01T02:05") });
same("GW19 (1 Jan 18:30)", r.data, day("01-01", "06:30", "07:30", "08:30", "09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30", "16:30", "17:00", "17:50", "19:30"));
r = await play(t("2027-01-05T03:00"), t("2027-01-05T19:20"), { gen: t("2027-01-05T02:05") });
same("GW20 (5 Jan 18:00)", r.data.slice(-4), day("01-05", "16:00", "16:30", "17:20", "19:00"));

// ---- the whole holiday
r = await play(t("2026-12-24T00:00"), t("2027-01-08T00:00"));
ok("a fortnight: nothing but the two workflows, no slot started twice", !r.other.length && new Set(r.data).size === r.data.length && new Set(r.live).size === r.live.length);
ok("a fortnight: no alerts when all is well", !r.ntfy.length && !r.errors.length, JSON.stringify([r.ntfy, r.errors]));
LOG(`     (24 Dec to 7 Jan: ${r.data.length} data runs, ${r.live.length} live runs)`);

// ---- things going wrong
const once = await play(t("2026-12-26T07:30"), t("2026-12-26T12:25")), two = await play(t("2026-12-26T07:30"), t("2026-12-26T12:25"), { twice: true });
same("two wake-ups in the same minute start one run", two.data, once.data);
r = await play(t("2026-12-26T09:20"), t("2026-12-26T10:55"), { gen: t("2026-12-26T09:01"), skip: x => x >= t("2026-12-26T10:15") && x < t("2026-12-26T10:35") });
same("missed wake-ups: the 40-minute run starts late rather than never", r.data, day("12-26", "09:30", "10:35"));
r = await play(t("2026-12-26T09:35"), t("2026-12-26T11:55"), { gen: t("2026-12-26T09:31"), skip: x => x < t("2026-12-26T10:52") });
same("within 10 minutes of the deadline it's left alone", r.data, []);
r = await play(t("2026-12-24T01:00"), t("2026-12-24T12:00"), { skip: x => x < t("2026-12-24T09:00") });
same("after a longer gap only the latest slot is caught up", r.data, ["12-24 09:00"]);
r = await play(t("2026-12-24T07:30"), t("2026-12-24T12:00"), { fail: true });
same("a failed run isn't started again and again", r.data, ["12-24 08:00"]);
r = await play(t("2026-12-24T07:30"), t("2026-12-24T12:00"), { cancelFirst: true });
same("a run pushed out of GitHub's queue is started once more", r.data, day("12-24", "08:00", "08:05"));
r = await play(t("2026-12-24T07:30"), t("2026-12-24T12:00"), { runs: [{ created_at: "2026-12-24T08:00:01Z", status: "in_progress" }] });
same("GitHub's own run already did the 08:00 slot", r.data, []);
r = await play(t("2026-12-24T07:30"), t("2026-12-24T09:30"), { runs: [{ created_at: "2026-12-24T07:20:01Z", status: "completed", conclusion: "success" }], gen: t("2026-12-23T18:00") });
same("a GitHub check that did nothing doesn't count", r.data, ["12-24 08:00"]);
r = await play(t("2026-12-24T07:30"), t("2026-12-24T18:30"), { broken: () => true });
ok("GitHub refusing the token: one message per slot's window, 4 hours apart at least", r.ntfy.length >= 1 && r.ntfy.length <= 3 && r.ntfy[0].title === "The timer can’t start runs" && r.ntfy.every((m, i) => !i || m.title !== r.ntfy[i - 1].title || m.at - r.ntfy[i - 1].at >= 4 * HOUR), JSON.stringify(r.ntfy.map(m => [z(m.at), m.title])));
r = await play(t("2026-12-24T07:30"), t("2026-12-24T09:00"), { noToken: true });
ok("no token: starts nothing and says so", !r.data.length && r.errors.length > 0 && r.ntfy.length === 1);
r = await play(t("2026-12-24T00:00"), t("2026-12-24T23:55"), { noStatus: true });
ok("status.json missing: a data run about every three hours", r.data.length === 7, r.data.join()); ok("... and a message at most every 4 hours", r.ntfy.length === 6 || r.ntfy.length === 5, r.ntfy.length);
r = await play(t("2026-12-24T09:00"), t("2026-12-24T19:00"), { noMcp: true, fail: true });
ok("connector file missing: 3 messages in 10 hours", r.ntfy.filter(m => /connector/.test(m.title)).length === 3, r.ntfy.length);
r = await play(t("2026-12-26T04:00"), t("2026-12-26T10:55"), { fail: true, gen: t("2026-12-26T04:00") });
ok("runs failing before a deadline: told once data is 3 hours old", r.ntfy.length && r.ntfy[0].title === "Old data before the deadline" && z(r.ntfy[0].at) === "12-26 07:00", JSON.stringify(r.ntfy.map(m => [z(m.at), m.message])));
r = await play(t("2026-12-24T00:00"), t("2026-12-24T20:00"), { fail: true, gen: t("2026-12-24T00:00") });
ok("runs failing on a quiet day: told after 14 hours", r.ntfy.length === 2 && z(r.ntfy[0].at) === "12-24 14:00", JSON.stringify(r.ntfy.map(m => z(m.at))));
r = await play(t("2026-12-24T09:00"), t("2026-12-24T19:00"), { noMcp: true, fail: true, ntfyDown: true });
ok("ntfy won't say what was sent: at most one round every 4 hours", r.ntfy.length >= 2 && r.ntfy.length <= 3, r.ntfy.length);

// ---- which message for which fault
const none = T.parse("x"), says = (code, mcp) => T.problems({ st: none, code, mcp }, t("2026-12-24T09:00")).map(x => x[0]).join("; ");
for (const c of [0, 500, 502, 522, 530, 403]) ok(`the site replying ${c || "nothing"}: told it isn't answering`, says(c, c) === "FPL Lab isn’t answering", says(c, c));
ok("a status file that can't be read is reported", says(200, 200) === "FPL Lab’s status file is missing", says(200, 200));
ok("one bad reply while the other file loads isn't an outage", says(502, 200) === "", says(502, 200));

// ---- odd files, the status page
ok("a damaged status file doesn't throw", !T.parse("x").ok && T.parse({ generated: "soon", deadlines: [{ at: "?" }, null], kickoffs: "no" }).deadlines.length === 0);
globalThis.fetch = async (u, i = {}) => u.includes("status") ? new Response(JSON.stringify({ generated: new Date().toISOString(), deadlines: [], kickoffs: [] })) : new Response(null);
const page = await T.default.fetch(new Request("https://timer.example/"), { GITHUB_TOKEN: "very-secret", NTFY_TOPIC: "also-secret" }), body = await page.text();
ok("the status page shows no secrets", page.status === 200 && !/secret/.test(body) && JSON.parse(body).token_set === true && JSON.parse(body).next_data_runs.length > 3, body);
ok("nothing else is served", (await T.default.fetch(new Request("https://timer.example/run", { method: "POST" }), {})).status === 404);
LOG(`${n - bad} passed, ${bad} failed`);
process.exit(bad ? 1 : 0);
