# Launch Plan — agent-eval dashboard (1 day)

## The situation

There is no website in this repo. `agent-eval` is a Python CLI library:
2,252 lines across 13 modules, 249 passing tests, zero lines of web code
(no FastAPI/Flask/Django/React, no HTML, no templates).

So "make the website live tomorrow" means **build a web front end for an
existing CLI**, not deploy an existing site. That is doable in a day, because
all the hard parts already exist and the web layer is pure presentation.

## What already exists (do not rebuild)

| Need | Already in repo |
|---|---|
| Data store + schema | `src/agent_eval/storage.py` — SQLite, 4 tables |
| Run history | `Storage.list_runs()` |
| Case results + assertions | `Storage.get_run_results()` |
| Trace spans | `Storage.get_spans()`, `list_trace_roots()` |
| Statistical gate | `stats.mcnemar_exact()`, `stats.paired_bootstrap()` |
| Trajectory diff | `diff.diff_runs()` |
| Judge calibration metrics | `stats.calibration_metrics()`, `Storage.list_calibrations()` |

The web app is a **read-only renderer over `Storage`**. Every number on every
page already has a function that computes it. No business logic gets written
twice.

## Stack decision

**FastAPI + Jinja2, server-rendered HTML, reading a pre-seeded SQLite file
baked into the container.**

- **No new database.** SQLite *is* the product's data model. Adding Postgres
  would mean porting the schema, the writer, and all of `storage.py` for zero
  user-visible gain on launch day.
- **No React / Node / build step.** Six read-only pages of tables and a span
  waterfall. Server-rendered HTML + one small CSS file is faster to write,
  faster to load, and has nothing to break in CI.
- **No auth, no user accounts, no "run your agent" button** for v1. See
  "Explicitly out of scope".

Total new code: roughly 250 lines of Python + 6 templates + 1 CSS file.

## Pages

| Route | Content | Backed by |
|---|---|---|
| `/` | Landing: what it is, the pipeline one-liner, feature grid, CTA to demo + GitHub | static |
| `/runs` | Run history table: time, run id, agent, passed/total | `list_runs()` |
| `/runs/{run_id}` | Per-case pass rate, cost, latency, failed assertion details | `get_run_results()` |
| `/compare?a=&b=` | **The money shot** — mean delta, 95% CI, McNemar p, and a big BLOCK / PASS verdict banner | `mcnemar_exact`, `paired_bootstrap` |
| `/diff?a=&b=` | Tool-call sequence diff + output diff per changed case | `diff_runs()` |
| `/trace/{trace_id}` | Span waterfall with durations, tool names, token cost | `get_spans()` |
| `/calibration` | Judge vs human: accuracy, kappa, FPR/FNR, with the kappa<0.6 warning | `list_calibrations()` |

`/compare` is what makes the project look impressive in 10 seconds: a red
"GATE WOULD BLOCK — significant regression, p=0.031" banner communicates the
entire thesis without reading a word of the README.

## The seeded demo database

This is the trick that removes an entire day of ops work.

Before building the image, run the offline examples to generate `demo.db`:

```bash
# Must run from the repo root with `python -m` — see the note below.
python -m agent_eval.cli run --cases examples/cases.yaml \
    --agent examples.toy_agent:agent --judge-backend stub \
    --samples 5 --run-id baseline --db demo.db
python -m agent_eval.cli run --cases examples/cases.yaml \
    --agent examples.toy_agent_regressed:agent --judge-backend stub \
    --samples 5 --run-id candidate --db demo.db
python -m agent_eval.cli simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent:agent --judge-backend stub \
    --samples 3 --run-id baseline --db demo.db
python -m agent_eval.cli simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent_leaky:agent --judge-backend stub \
    --samples 3 --run-id candidate --db demo.db
python -m agent_eval.cli calibrate --golden examples/golden.yaml \
    --judge-backend stub --db demo.db
```

The examples run fully offline with the stub judge, so this needs **no API
keys** and is deterministic.

**Gotcha, verified the hard way:** `examples/` has no `__init__.py`, so
`examples.toy_agent:agent` is importable only when the current directory is on
`sys.path`. `python -m agent_eval.cli` from the repo root puts it there; the
installed `agent-eval` console script does **not**, and fails with
`ModuleNotFoundError: No module named 'examples'`. Use `python -m` for anything
that loads an example agent, and make sure the Dockerfile's `WORKDIR` is the
directory holding `examples/`. `toy_agent_regressed` and `toy_chat_agent_leaky`
exist precisely to produce a real regression — the demo shows the gate
actually blocking, not a contrived screenshot.

All five commands above are verified working: they produce 10 cases with
baseline at 10/10 and candidate at 3/10, and `compare baseline candidate`
prints `SIGNIFICANT REGRESSION ... gate would BLOCK` with p=0.0312 and exit
code 2. That is the screenshot.

Generate `demo.db` in the Docker build, open it read-only, and
the site has no writes, no volume, no migrations, no backups, and no abuse
surface.

## Hour-by-hour

| Block | Work | Done when |
|---|---|---|
| 1 (1h) | `pip install -e ".[web]"`, add `web` extra (`fastapi`, `uvicorn`, `jinja2`), create `src/agent_eval/web.py` with the app + `Storage` dependency opened read-only | `uvicorn agent_eval.web:app` serves `/runs` with real rows |
| 2 (2h) | `/runs`, `/runs/{id}`, `/trace/{id}` templates + base layout + CSS | Three pages render the seeded demo data |
| 3 (2h) | `/compare` and `/diff` — reuse `mcnemar_exact`, `paired_bootstrap`, `diff_runs` verbatim; verdict banner | Comparing `baseline` vs `candidate` shows a BLOCK verdict |
| 4 (1h) | `/calibration` + landing page `/` with the pipeline diagram and feature grid | A stranger understands the project from `/` alone |
| 5 (1h) | Generate `demo.db`, write `Dockerfile`, deploy (see `DEPLOY.md`) | Public URL loads |
| 6 (1h) | Smoke test every route on the live URL, add README screenshot + live-demo link, one smoke test in `tests/` | `pytest` green, links work |

Two hours of slack in an 8-hour day. Build in route order — each block ships
something viewable, so if you run out of time you cut from the bottom
(`/calibration`, then the landing polish), never the middle.

## Explicitly out of scope for launch

Each of these is a day or more on its own and none is needed to look impressive:

- **"Run your agent in the browser"** — `assertions.py` shells out via
  `subprocess` for `command_exit`. Accepting user-submitted cases on a public
  box is remote code execution. See the security note in `IMPROVEMENTS.md`.
  This needs real sandboxing (gVisor/Firecracker/per-run container), not a
  timeout.
- **User accounts / auth** — nothing is writable, so there is nothing to protect.
- **Live LLM calls from the web app** — your API key, a public endpoint, and
  no rate limit is an unbounded bill.
- **Postgres migration** — see Stack decision.
- **Websocket live-updating run view** — the CLI is the writer; polling the
  history page is enough.
- **Charts** — tables and a CSS-bar span waterfall read fine and add no
  dependency.
