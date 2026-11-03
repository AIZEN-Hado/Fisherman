# Contributing

## Setup

```bash
python -m venv .venv
./.venv/bin/pip install -e ".[web]" pytest httpx ruff
./.venv/bin/python -m pytest -q      # 346 tests, fully offline
./.venv/bin/ruff check src/ tests/
```

The suite needs no API keys and makes no network calls — that is a property
worth preserving. If a change makes a test require either, it belongs behind an
opt-in marker instead.

## Before opening a PR

- `pytest -q` green and `ruff check` clean.
- New non-trivial logic comes with a test. Bug fixes come with a test that
  fails before the fix.
- Run `python -m fisherman.cli run --cases examples/cases.yaml --agent
  examples.toy_agent:agent --judge-backend stub` — the offline examples must
  keep working.

## The one rule that matters here

**A check that silently stops checking is worse than no check.**

This project is a merge gate, so anything that can quietly turn it into a no-op
is a critical bug, not a nitpick. Four have been found and fixed so far:
unpriced models costing $0.00 (so cost budgets always passed), an out-of-range
`--alpha` making the gate unsatisfiable, OR-ing two significance tests, and
suites too small for McNemar to ever reach significance.

So when you add a check, ask what happens when its input is missing, unknown,
or out of range. If the answer is "it passes", make it fail loudly and say what
to do about it. `docs/IMPROVEMENTS.md` has the full write-ups, and
`docs/SECURITY_AUDIT.md` covers the same rule applied to the security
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
                  stats · compare · simulation · diff · distill · runner · cli
                  web + templates/
examples/         toy + real agents, cases, scenarios, golden set
tutorial/         5-minute getting-started walkthrough
tests/            offline pytest suite
docs/             USAGE, IMPROVEMENTS, PUBLISHING, LAUNCH_PLAN, DEPLOY
```
