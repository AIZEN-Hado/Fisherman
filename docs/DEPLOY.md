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

## Fizzmoth deployment

The Render Docker service supplies the read-only demo. The Cloudflare Worker
in [deploy/fizzmoth.mjs](../deploy/fizzmoth.mjs) serves the
`fisherman.fizzmoth.dev` custom domain and forwards read requests to the
service. Set the Worker's `FISHERMAN_ORIGIN` variable to the Render HTTPS URL.
