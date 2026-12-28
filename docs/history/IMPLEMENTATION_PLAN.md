# Implementation Plan

Closing the gaps in `docs/IMPROVEMENTS.md`, in dependency order. Each phase
ends with the full suite green, so every phase is independently shippable.

Status: **all four phases complete** — 292 tests passing (from 249). Baseline
commit `f210b7d`; a git repo was initialized first, since the project had no
version control and nothing was revertible.

| Phase | Theme | Why this order |
|---|---|---|
| 1 | P0 correctness — the three silent gate failures | A gate that reports green while not gating is the only class of bug that makes everything else untrustworthy. Nothing is worth building on top until these are fixed. |
| 2 | Scale + statistical rigor | Cheap, self-contained, and the dashboard will read this DB — so indexes and WAL land before the thing that queries them. |
| 3 | Web dashboard | Depends on phases 1–2: it renders the stats and reads the schema they touch. |
| 4 | Ship — packaging, Docker, polish | Last, because version numbers and changelogs should describe finished work. |

## Phase 1 — P0 correctness

1. **Unknown-model cost silently returns `0.0`**, so `max_cost_usd` passes
   unconditionally off a 3-entry pricing table. Make pricing resolution
   explicit: `estimate_cost` returns `None` for unpriced models, the span
   records no cost attribute, and `MaxCostUsd` **fails** with "cannot price
   model X" instead of passing. Pricing moves to a YAML/env override so users
   can price their own plan without editing source. `tests/test_tracing.py:41`
   currently asserts the old silent behavior and must be rewritten to the new
   contract.
2. **`compare` ORs two significance tests**, inflating the false-block rate
   above the printed alpha. McNemar becomes the sole gate; the bootstrap CI is
   reported as effect size.
3. **Span export swallows exceptions**, silently degrading every trace-derived
   assertion. Log the failure with the span name; make the write transactional.

## Phase 2 — Scale + rigor

4. `PRAGMA journal_mode=WAL` — one fsync per span currently serializes workers.
5. Indexes on `case_results(run_id)` and `spans(trace_id)`.
6. `calibrate` runs serially; reuse the existing `ThreadPoolExecutor` pattern.
7. Minimum-`n` guard so kappa over 5 items does not print with the authority of
   kappa over 500.

## Phase 3 — Web dashboard

FastAPI + Jinja2, server-rendered, read-only over the existing SQLite. Seven
routes (see `LAUNCH_PLAN.md`), built `/runs` → `/compare` → landing. No new
database, no auth, no live model calls, no user-submitted cases — the last one
is what keeps `command_exit`'s `subprocess` surface off the public internet.

## Phase 4 — Ship

Dockerfile with a build-time seeded demo DB, PyPI release workflow, CHANGELOG,
README badges, bilingual `.env.example`.

## Out of scope

Postgres, an ORM, splitting `cli.py`, `mypy --strict`, async rewrite,
"run my agent in the browser". Reasons in `IMPROVEMENTS.md`.
