// FPL Lab site relay: serves the GitHub Pages build at https://fpllab.co.uk.
// www and workers.dev addresses redirect to the main domain. Pages builds are
// cached briefly at the edge; data files are always fetched fresh. Browsers must
// check the page and the data files on every visit, and get a short "not changed"
// (304) reply when they already have the latest copy.

const FRESH = /(^|\/)(data\.json|live\.json|mcp\.json|status\.json|sw\.js)$/;
const PAGE = /(\/|\.html)$/;   // the app itself: a fix should reach people on their next visit, not hours later

// Does the browser already hold this version? If-None-Match wins over If-Modified-Since when both are sent.
function unchanged(request, r) {
  const tags = request.headers.get("If-None-Match"), etag = r.headers.get("ETag");
  if (tags && etag) return tags.split(",").some(t => t.trim() === "*" || t.trim().replace(/^W\//, "") === etag.replace(/^W\//, ""));
  const since = Date.parse(request.headers.get("If-Modified-Since") || ""), changed = Date.parse(r.headers.get("Last-Modified") || "");
  return !tags && since >= changed;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const host = env.HOST || "fpllab.co.uk";
    if (url.hostname !== host && url.hostname !== "localhost" && url.hostname !== "127.0.0.1") {
      url.hostname = host; url.port = ""; url.protocol = "https:";
      return Response.redirect(url.toString(), 301);
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    }
    const origin = (env.ORIGIN || "https://vantage-tv.github.io/fpl-lab").replace(/\/$/, "");
    const target = origin + url.pathname + url.search;
    const fresh = FRESH.test(url.pathname), page = PAGE.test(url.pathname);
    const ask = { "Accept": request.headers.get("Accept") || "*/*" };
    for (const k of ["If-None-Match", "If-Modified-Since"]) if (request.headers.get(k)) ask[k] = request.headers.get(k);
    let r;
    try {
      r = await fetch(target, {
        method: request.method,
        headers: ask,
        redirect: "manual",
        cf: fresh ? { cacheTtl: 0, cacheEverything: false } : { cacheTtl: page ? 60 : 300, cacheEverything: true },
      });
    } catch (e) {
      return new Response("FPL Lab is unreachable just now. Try again in a minute.", { status: 502, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
    const h = new Headers(r.headers);
    // Keep redirects on this domain (e.g. /folder -> /folder/).
    const loc = h.get("Location");
    if (loc) {
      const o = new URL(origin + "/");
      try {
        const l = new URL(loc, target);
        if (l.hostname === o.hostname && l.pathname.startsWith(o.pathname.replace(/\/$/, ""))) {
          h.set("Location", "https://" + host + l.pathname.slice(o.pathname.replace(/\/$/, "").length) + l.search);
        }
      } catch (e) {}
    }
    for (const k of ["x-github-request-id", "x-fastly-request-id", "x-served-by", "x-cache", "x-cache-hits", "x-timer", "via", "x-proxy-cache", "access-control-allow-origin"]) h.delete(k);
    h.set("X-Content-Type-Options", "nosniff");
    h.set("Referrer-Policy", "strict-origin-when-cross-origin");
    h.set("Strict-Transport-Security", "max-age=31536000");
    // No other site may show FPL Lab inside a frame (it could trick people into tapping things).
    h.set("X-Frame-Options", "SAMEORIGIN");
    h.set("Content-Security-Policy", "frame-ancestors 'self'");
    // no-cache = keep a copy, but ask each time whether it has changed. Errors are never kept either.
    if (fresh || page || r.status >= 400) { h.set("Cache-Control", "no-cache"); h.delete("Expires"); }
    if (r.status === 304 || (r.status === 200 && unchanged(request, r))) {
      if (r.body) r.body.cancel().catch(() => {});
      h.delete("Content-Length");
      return new Response(null, { status: 304, headers: h });
    }
    return new Response(r.body, { status: r.status, statusText: r.statusText, headers: h });
  },
};
