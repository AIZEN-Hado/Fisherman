# Contributing

## Setup

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
pytest -q            # fully offline, a few seconds
ruff check .
mypy
```

The suite needs no API keys and makes no network calls — that is a property
worth preserving. If a change makes a test require either, it belongs behind an
opt-in marker instead.

## Before opening a PR

- `pytest -q`, `ruff check .` and `mypy` are clean. CI also enforces a coverage
  floor of 95% (`pytest --cov`).
- New non-trivial logic comes with a test. Bug fixes come with a test that
  fails before the fix.
- The [quickstart](README.md#-quickstart) commands must keep working offline and
  keep producing the output the README shows.
- A change that users will notice gets a line under `[Unreleased]` in
  `CHANGELOG.md`.

## The one rule that matters here

**A check that silently stops checking is worse than no check.**

This project is a merge gate, so anything that can quietly turn it into a no-op
is a critical bug, not a nitpick. Examples that were found and fixed: unpriced
models costing $0.00 (so cost budgets always passed), an out-of-range `--alpha`
making the gate unsatisfiable, a misspelled `assertions:` key leaving a case with
nothing to check, a judge reply of `"pass": "false"` counting as a pass, and
suites that could never reach significance. `tests/test_silent_gate.py` has one
test for each of the later ones; add yours there.

So when you add a check, ask what happens when its input is missing, unknown,
or out of range. If the answer is "it passes", make it fail loudly and say what
to do about it. `docs/SECURITY_AUDIT.md` covers the same rule applied to the security
surface — including a judge that the agent under test could steer.

## Statistics changes

`compare` is the gate. Changes to `stats.py` or `compare.py` alter whether
real-world merges get blocked, so they need the reasoning in the PR
description, not just a passing test. In particular: McNemar alone decides
significance and the bootstrap CI is reported as effect size — do not make the
CI a second gate, since that inflates the false-block rate above the stated
alpha.

## Layout

```
src/fisherman/   tracing · storage · assertions · judge · retry · calibration
                  stats · compare · report · simulation · diff · distill · runner · cli
                  web + templates/ + static/
examples/         toy + real agents, cases, scenarios, golden set
tutorial/         5-minute getting-started walkthrough
tests/            offline pytest suite
benchmarks/       the retail benchmark and its recorded results
deploy/           builds the public demo for Cloudflare Workers
docs/             USAGE, DEPLOY, PUBLISHING, SECURITY_AUDIT; history/ is archival
```

## README images

The diagrams come from `docs/diagrams/diagrams.html`; run
`node docs/diagrams/render.mjs`. The screenshots come from the quickstart
database plus a calibration run, and from the retail benchmark:

```bash
# after the README quickstart, which writes demo.db
fisherman calibrate --golden examples/golden.yaml --judge-backend stub --db demo.db
python -m benchmarks.retail --out retail-demo
fisherman serve --db demo.db --port 8001 &
fisherman serve --db retail-demo/retail.db --port 8002 &
node docs/diagrams/screenshots.mjs http://127.0.0.1:8001 http://127.0.0.1:8002
```

Both scripts need Playwright with Chromium.
