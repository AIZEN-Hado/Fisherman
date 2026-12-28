// Serves the demo built by build_site.py. Cloudflare answers every other path
// straight from the static files; see run_worker_first in wrangler.jsonc.
const PAIR_ROUTES = new Set(["/compare", "/diff"]);
const RUN_ID = /^[A-Za-z0-9_-]+$/; // what build_site.py accepts as a file name

export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    }
    const url = new URL(request.url);
    if (url.pathname === "/healthz") {
      const home = await env.ASSETS.fetch(new Request(new URL("/", url), { method: "HEAD" }));
      return Response.json({ status: home.ok ? "ok" : "unavailable" }, { status: home.ok ? 200 : 503 });
    }
    if (PAIR_ROUTES.has(url.pathname)) {
      const a = url.searchParams.get("a");
      const b = url.searchParams.get("b");
      const alpha = url.searchParams.get("alpha");
      let page = "not-rendered";
      // Verdicts are rendered for the default alpha. Never show one for another.
      if (alpha === null || Number(alpha) === 0.05) {
        if (!a && !b) page = "latest";
        else if (RUN_ID.test(a ?? "") && RUN_ID.test(b ?? "")) page = `${a}/${b}`;
      }
      return env.ASSETS.fetch(new Request(new URL(`${url.pathname}/${page}`, url), request));
    }
    return env.ASSETS.fetch(request);
  },
};
