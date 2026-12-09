// FPL Lab site relay: serves the GitHub Pages build at https://fpllab.co.uk.
// www and workers.dev addresses redirect to the main domain. Pages builds are
// cached briefly at the edge; data files are always fetched fresh.

const FRESH = /(^|\/)(data\.json|live\.json|mcp\.json|sw\.js)$/;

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
    const fresh = FRESH.test(url.pathname);
    let r;
    try {
      r = await fetch(target, {
        method: request.method,
        headers: { "Accept": request.headers.get("Accept") || "*/*" },
        redirect: "manual",
        cf: fresh ? { cacheTtl: 0, cacheEverything: false } : { cacheTtl: 300, cacheEverything: true },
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
    if (fresh) h.set("Cache-Control", "no-cache");
    return new Response(r.body, { status: r.status, statusText: r.statusText, headers: h });
  },
};
