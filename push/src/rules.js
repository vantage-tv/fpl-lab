// The rules, kept apart from the network so they can be tested on their own: which push services may be contacted, what a
// valid request looks like, when a reminder is due, quiet hours, and the wording.

import { unb64u, deviceKey } from "./webpush.js";

export const MIN = 60000, HOUR = 60 * MIN, DAY = 24 * HOUR;
export const QUIET = [22, 8];                       // nothing goes out from 22:00 to 08:00 UK time
export const LEADS = [2, 24];                       // hours before a deadline people can choose from
const LATEST = { 2: 30 * MIN, 24: 3 * HOUR };       // a late start still sends the reminder until this long before the deadline

/* ---------- what may come in ---------- */
// The Worker posts to addresses that strangers send it, so only the browsers' own push services are allowed: Chrome and
// other Chromium browsers (Google), Firefox (Mozilla), Safari (Apple) and Edge (Microsoft). Redirects aren't followed.
const SERVICES = [
  [/^fcm\.googleapis\.com$/, /^\/(fcm\/send|wp)\/./],
  [/^updates\.push\.services\.mozilla\.com$/, /^\/wpush\/./],
  [/^([a-z0-9-]+\.)*push\.apple\.com$/, /^\/./],
  [/^([a-z0-9-]+\.)*notify\.windows\.com$/, /^\/./],
];
export function allowedEndpoint(s) {
  if (typeof s !== "string" || s.length > 1000 || /[\s\\]/.test(s) || !s.startsWith("https://")) return false;
  let u; try { u = new URL(s); } catch (e) { return false; }
  if (u.protocol !== "https:" || u.port || u.username || u.password || u.hash || u.href !== s) return false;
  return SERVICES.some(([host, path]) => host.test(u.hostname) && path.test(u.pathname + u.search));
}
export async function cleanSub(x) {
  if (!x || typeof x !== "object" || !allowedEndpoint(x.endpoint) || !x.keys || typeof x.keys !== "object") return null;
  const { p256dh, auth } = x.keys;
  try {
    const p = unb64u(p256dh), a = unb64u(auth);
    if (p.length !== 65 || p[0] !== 4 || a.length !== 16) return null;
    await deviceKey(p);                             // throws when it isn't a point on the curve
  } catch (e) { return null; }
  return { endpoint: x.endpoint, p256dh: p256dh.replace(/=+$/, ""), auth: auth.replace(/=+$/, "") };
}
export function cleanPrefs(x) {
  if (!x || typeof x !== "object") return null;
  const dl = x.dl === 2 || x.dl === 24 ? x.dl : 0, news = x.news === true ? 1 : 0, review = x.review === true ? 1 : 0;
  return dl || news || review ? { dl, news, review } : null;
}
// Up to 15 player numbers, stored only while the player news switch is on. Kept as ",12,345," so one can be looked up.
export function cleanPlayers(x) {
  const ids = [...new Set((Array.isArray(x) ? x.slice(0, 40) : []).filter(n => Number.isInteger(n) && n > 0 && n < 100000))].slice(0, 15).sort((a, b) => a - b);
  return ids.length ? `,${ids.join(",")},` : "";
}

/* ---------- the clock, in UK time ---------- */
const UK = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hourCycle: "h23", weekday: "long", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
export function uk(ms) { const o = {}; for (const p of UK.formatToParts(ms)) o[p.type] = p.value; return { h: +o.hour, hm: `${o.hour}:${o.minute}`, day: `${o.year}-${o.month}-${o.day}`, weekday: o.weekday }; }
export const quiet = ms => { const h = uk(ms).h; return h >= QUIET[0] || h < QUIET[1]; };
// Milliseconds until 22:00 UK. Push services drop an undelivered message then, so a phone switched on at night stays silent.
export function untilQuiet(ms) { const [h, m] = uk(ms).hm.split(":").map(Number); return Math.max(MIN, (QUIET[0] * 60 - h * 60 - m) * MIN); }

// When a reminder should go out. If that falls in quiet hours it waits for 08:00, or goes the evening before when 08:00
// would leave less than an hour and a half.
export function plannedAt(at, lead) {
  const p = at - lead * HOUR; if (!quiet(p)) return p;
  const q = 15 * MIN; let t = Math.ceil(p / q) * q;
  while (quiet(t)) t += q;
  if (at - t >= 90 * MIN) return t;
  t = Math.floor(p / q) * q; while (quiet(t)) t -= q;
  return t;
}
// The reminders due now: [{gw, at, lead, planned}]
export function dueDeadlines(deadlines, now) {
  const out = [];
  if (quiet(now)) return out;
  for (const d of deadlines) for (const lead of LEADS) {
    if (d.at - lead * HOUR - 14 * HOUR > now || now >= d.at - LATEST[lead]) continue;
    const planned = plannedAt(d.at, lead);
    if (now >= planned) out.push({ gw: d.gw, at: d.at, lead, planned });
  }
  return out;
}

/* ---------- the site's news file ---------- */
export function parseNews(x) {
  const ms = s => { const t = Date.parse(s); return Number.isFinite(t) ? t : null; };
  if (!x || typeof x !== "object" || ms(x.generated) == null) return null;
  const deadlines = (Array.isArray(x.deadlines) ? x.deadlines : []).map(d => ({ gw: +(d && d.gw), at: ms(d && d.at) })).filter(d => Number.isInteger(d.gw) && d.at != null);
  let out = null;
  if (x.out && typeof x.out === "object") {
    out = {};
    for (const [id, v] of Object.entries(x.out)) if (/^\d{1,5}$/.test(id) && Array.isArray(v) && Number.isFinite(v[1])) out[id] = { n: String(v[0]).slice(0, 40), level: v[1], words: String(v[2] || "").slice(0, 100) };
  }
  return { generated: ms(x.generated), season: String(x.season || ""), done: Number.isInteger(x.done_gw) ? x.done_gw : 0, deadlines, out };
}
export const SUDDEN = 60;       // more new flags than this in one go means the file was wrong before, not that 60 players got hurt
// Who is less likely to play than last time. before: {id: level} or null the first time (nothing is news then).
export function newsDiff(before, out) {
  const levels = {}; for (const [id, v] of Object.entries(out)) levels[id] = v.level;
  const worse = before ? Object.entries(out).filter(([id, v]) => v.level < (before[id] ?? 100)).map(([id, v]) => ({ id: +id, ...v })) : [];
  return { levels, worse: worse.length > SUDDEN ? [] : worse, sudden: worse.length > SUDDEN };
}

/* ---------- wording ---------- */
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
export function deadlineText(gw, at, now) {
  const a = uk(at), left = at - now, same = a.day === uk(now).day, next = a.day === uk(now + DAY).day, h = Math.round(left / HOUR);
  const when = same && left < 55 * MIN ? `in ${Math.max(5, Math.round(left / MIN / 5) * 5)} minutes` : same && h <= 10 ? `in ${h} hour${h === 1 ? "" : "s"}` : same ? `today at ${a.hm}` : next ? `tomorrow at ${a.hm}` : `on ${a.weekday} at ${a.hm}`;
  return { title: `GW${gw} deadline ${when}`, body: `${a.weekday} ${a.hm}, UK time. Check your captain, your transfers and anyone flagged.` };
}
// list: [{n, level, words}] for one person's own players
export function newsText(list) {
  if (list.length === 1) return { title: `${list[0].n}: ${list[0].level > 0 ? "doubt" : "out"}`, body: `${cap(list[0].words) || "FPL has flagged him"}.` };
  const show = list.slice(0, 5), more = list.length - show.length;
  return { title: `${list.length} of your players are flagged`, body: `${show.map(x => `${x.n}: ${x.words || (x.level > 0 ? "doubt" : "out")}`).join(". ")}${more ? `. And ${more} more` : ""}.` };
}
export const reviewText = gw => ({ title: `Your GW${gw} review is in`, body: "See how your team did, and how close our projections were." });
export function welcomeText(p) {
  const l = [p.dl && `a reminder ${p.dl} hours before each deadline`, p.news && "news when FPL flags one of your players", p.review && "a note when each gameweek’s review is in"].filter(Boolean);
  return { title: "Notifications are on", body: `You’ll get ${l.length > 1 ? `${l.slice(0, -1).join(", ")} and ${l[l.length - 1]}` : l[0]}.` };
}
// The message itself. Written the way Safari 18.4 and later can show without running any of our code ("declarative web
// push"), and read by site/sw.js everywhere else. With "mutable", Safari lets sw.js add to it first.
export function payload(site, kind, text, page, tag, data = {}) {
  return JSON.stringify({ web_push: 8030, mutable: true, notification: { title: text.title, body: text.body, lang: "en-GB", navigate: site + page, tag: `fpllab-${tag}`, data: { k: kind, page, ...data } } });
}
