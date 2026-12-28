# Run the read-only dashboard

From a checkout, build and run the demo image:

```bash
docker build -t fisherman .
docker run --rm -p 127.0.0.1:8080:8080 fisherman
```

Open [the comparison page](http://127.0.0.1:8080/compare?a=baseline&b=candidate).
The image builds a demo SQLite database with the scripted retail benchmark and
checks that the broken refund tool produces the blocking verdict. The dashboard
serves recorded results and traces. It uses no model credentials or database server.

## View your own runs

Install the web extra from the checkout and point the dashboard at the
SQLite file written by the CLI:

```bash
python -m pip install -e ".[web]"
fisherman serve --db eval.db
```

Production traces can contain prompts, answers, and tool data. Keep dashboards
backed by private databases on a private network or behind authentication.
Use the seeded demo database for a public demo.

## Host the demo container

Deploy the Dockerfile on a service that runs long-lived containers. The image
serves the bundled database as a non-root user and listens on port `8080` by
default. Set `PORT` if the platform supplies a different port. Use `/healthz`
as the health check path: it returns `200` only when the database can be read,
and the image's own `HEALTHCHECK` uses it. After a deploy, also check `/`,
`/runs`, `/compare?a=baseline&b=candidate`, and `/calibration` on the deployed
service.

## The public demo on Cloudflare

The home page and `/docs` are the product site. Their source is in
[website/](../website/), and the benchmark figures on them are filled in from the
recorded results at build time. Every other page is the read-only demo dashboard.

[fisherman.fizzmoth.dev](https://fisherman.fizzmoth.dev/) runs entirely on
Cloudflare Workers, with no server behind it. The demo database never changes, so
[deploy/build_site.py](../deploy/build_site.py) records the retail benchmark,
renders every page once with the real dashboard and writes the result to `site/`.
Cloudflare serves those files. A small [Worker](../deploy/worker.mjs) handles
`/healthz` and picks the file for `/compare` and `/diff`, which take run IDs in
the query. Verdicts exist only for the default `alpha`; any other value is a 404.

Workers Builds deploys every push to `main` with these settings:

| Setting | Value |
| --- | --- |
| Build command | `python3 -m venv .venv-site && .venv-site/bin/pip install -q ".[web]" httpx && .venv-site/bin/python deploy/build_site.py` |
| Deploy command | `npx wrangler@4 deploy` |

The build stops, and the live site stays as it is, if the gate no longer blocks
the broken refund tool or any page fails to render. To try it locally:

```bash
pip install -e ".[dev]"
python deploy/build_site.py
npx wrangler@4 dev                                    # serves on port 8787
python deploy/check_site.py http://127.0.0.1:8787     # in another terminal
```

This works only for a fixed database. For runs that keep changing, use
`fisherman serve` or the container above.
