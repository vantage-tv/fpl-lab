// FPL Lab proxy: lets the app, running in a visitor's browser, read their own team and leagues from the official FPL
// API. FPL's API doesn't allow requests from web pages on other sites (no CORS headers), so the app asks this Worker,
// which fetches the page from FPL and passes it back with the header browsers need.
//
// Only a short list of public, read-only FPL addresses is allowed (a manager's entry, history, transfers and picks,
// and league standings). Replies are cached at Cloudflare's edge for a few minutes (picks for half an hour) so FPL isn't
// asked the same thing twice. Nothing about visitors is logged or stored.
//
//   GET /api/entry/123/history/                -> https://fantasy.premierleague.com/api/entry/123/history/
//   GET /batch?p=entry/123/&p=entry/123/history/  -> {"entry/123/": {...}, "entry/123/history/": {...}}  (up to 16)
//   GET /live.json                             -> live points, provisional bonus and scores for everybody (live.js)
//
// Settings (wrangler.toml [vars]): ALLOWED_ORIGINS, a comma-separated list of sites allowed to use it ("*" for any).

import { liveReply, counted } from "./live.js";
export { LiveGame } from "./live.js";

const FPL = "https://fantasy.premierleague.com/api/";
const ALLOWED = [
  // [pattern, seconds to cache]
  [/^entry\/\d{1,9}\/$/, 300],
  [/^entry\/\d{1,9}\/history\/$/, 300],
  [/^entry\/\d{1,9}\/transfers\/$/, 300],
  [/^entry\/\d{1,9}\/event\/\d{1,2}\/picks\/$/, 1800],   // fixed at the deadline; only FPL's auto-subs at the end of the gameweek change them
  [/^leagues-classic\/\d{1,9}\/standings\/$/, 300],
  [/^leagues-h2h\/\d{1,9}\/standings\/$/, 300],
];
const QUERY_OK = new Set(["page_standings", "page_new_entries", "page"]);
const MAX_BATCH = 16;   // each item can use a cache read, a fetch and a cache write; the free plan allows 50 per request

function corsHeaders(origin, env) {
  const list = String(env.ALLOWED_ORIGINS || "*").split(",").map(s => s.trim()).filter(Boolean);
  const ok = list.includes("*") || (origin && (list.includes(origin) || /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)));
  return ok ? {
    "Access-Control-Allow-Origin": list.includes("*") ? "*" : origin,
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  } : null;
}

// "entry/1/history/?page=2" -> {path, query, ttl} or null when it isn't on the list
function clean(raw) {
  const [p, q = ""] = String(raw || "").replace(/^\/+/, "").split("?");
  const path = p.endsWith("/") ? p : p + "/";
  const rule = ALLOWED.find(([re]) => re.test(path));
  if (!rule) return null;
  const params = new URLSearchParams(q), keep = new URLSearchParams();
  for (const [k, v] of params) if (QUERY_OK.has(k) && /^\d{1,6}$/.test(v)) keep.set(k, v);
  const query = keep.toString();
  return { path, query, key: path + (query ? "?" + query : ""), ttl: rule[1] };
}

async function fromFpl(item, ctx) {
  const url = FPL + item.key;
  const cache = caches.default, cacheKey = new Request(url);
  const hit = await cache.match(cacheKey);
  if (hit) return { status: hit.status, body: await hit.text() };
  const r = await fetch(url, { headers: { "User-Agent": "FPL Lab (fan-made FPL helper)", "Accept": "application/json" } });
  const body = await r.text();
  if (r.ok && body.trimStart().startsWith("{")) {      // never keep an error, or "The game is being updated."
    ctx.waitUntil(cache.put(cacheKey, new Response(body, {
      headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${item.ttl}` },
    })));
  }
  return { status: r.status, body };
}

function json(body, status, cors, extra = {}) {
  return new Response(body, { status, headers: { "Content-Type": "application/json; charset=utf-8", ...cors, ...extra } });
}

export default {
  async fetch(request, env, ctx) {
    counted();                       // every request here counts towards the free plan's day; the live object slows phones down when it's busy
    const origin = request.headers.get("Origin");
    const cors = corsHeaders(origin, env);
    if (request.method === "OPTIONS") return new Response(null, { status: cors ? 204 : 403, headers: cors || {} });
    if (request.method !== "GET") return new Response("Only GET", { status: 405 });
    if (origin && !cors) return new Response("This site isn't allowed to use this proxy", { status: 403 });
    const url = new URL(request.url);
    const c = cors || {};

    // Live scores come before the rate limit and don't count towards it: phones ask every 30 seconds, and a household or a
    // mobile network can share one address. It's one saved reply for everybody, so asking often costs FPL nothing.
    if (url.pathname === "/live.json") {
      const r = await liveReply(env, ctx);
      return json(r.body, r.status, c, { "Cache-Control": "no-store" });
    }

    // Free rate limit (Workers Rate Limiting binding "LIMITER" in wrangler.toml): per visitor's IP,
    // so one busy script can't use up the free plan. Without the binding, no limit applies.
    if (env.LIMITER && url.pathname !== "/" && url.pathname !== "/health") {
      try {
        const ip = request.headers.get("CF-Connecting-IP") || "anon";
        const { success } = await env.LIMITER.limit({ key: ip });
        if (!success) return json(JSON.stringify({ error: "Too many requests: wait a minute and try again" }), 429, c, { "Retry-After": "60", "Cache-Control": "no-store" });
      } catch (e) { /* if the limiter itself fails, let the request through */ }
    }

    if (url.pathname === "/" || url.pathname === "/health") {
      return json(JSON.stringify({ ok: true, name: "FPL Lab proxy" }), 200, c);
    }

    if (url.pathname === "/batch") {
      const items = url.searchParams.getAll("p").slice(0, MAX_BATCH).map(clean);
      if (!items.length || items.some(x => !x)) return json(JSON.stringify({ error: "one of those addresses isn't allowed" }), 400, c);
      const out = {};
      await Promise.all(items.map(async it => {
        try {
          const r = await fromFpl(it, ctx);
          out[it.key] = r.status === 200 ? JSON.parse(r.body) : { error: r.status };
        } catch (e) { out[it.key] = { error: "fetch failed" }; }
      }));
      return json(JSON.stringify(out), 200, c, { "Cache-Control": "no-store" });
    }

    if (url.pathname.startsWith("/api/")) {
      const it = clean(url.pathname.slice(5) + url.search);
      if (!it) return json(JSON.stringify({ error: "that address isn't allowed" }), 404, c);
      try {
        const r = await fromFpl(it, ctx);
        return json(r.body, r.status, c, { "Cache-Control": r.status === 200 ? `public, max-age=${Math.min(60, it.ttl)}` : "no-store" });
      } catch (e) {
        return json(JSON.stringify({ error: "FPL didn't answer" }), 502, c);
      }
    }
    return new Response("Not found", { status: 404, headers: c });
  },
};
