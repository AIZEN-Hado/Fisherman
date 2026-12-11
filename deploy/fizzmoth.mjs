const cacheHeaders = ["Accept", "If-None-Match", "If-Modified-Since", "Range"];

export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    }

    const incoming = new URL(request.url);
    const upstream = new URL(env.FISHERMAN_ORIGIN);
    upstream.pathname = incoming.pathname;
    upstream.search = incoming.search;
    const headers = new Headers();
    for (const name of cacheHeaders) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }

    const response = await fetch(upstream, { method: request.method, headers, redirect: "manual" });
    const location = response.headers.get("Location");
    if (!location) return response;
    const target = new URL(location, upstream);
    if (target.origin !== upstream.origin) return response;

    const redirect = new Response(response.body, response);
    redirect.headers.set("Location", target.pathname + target.search + target.hash);
    return redirect;
  },
};
