# Fisherman

[![tests](https://github.com/AIZEN-Hado/Fisherman/actions/workflows/tests.yml/badge.svg)](https://github.com/AIZEN-Hado/Fisherman/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/fisherman)](https://pypi.org/project/fisherman/)
[![Python](https://img.shields.io/pypi/pyversions/fisherman)](https://pypi.org/project/fisherman/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**CI for LLM agents** — change the prompt, swap the model, edit a tool,
refactor the loop: replay the eval suite and let statistics decide whether
anything got worse, or whether it's just noise.

English | [中文](README.zh-CN.md)

---

## Why

Agents break silently, and not just when you touch the prompt — swapping a
model version, editing a tool schema, or refactoring the agent loop can shift
behavior just as much. Unit tests don't help: agent behavior is probabilistic,
multi-turn, and tool-driven. `fisherman` turns "did this change make things
worse?" into a CI gate with a yes/no answer backed by statistical tests —
whatever layer the change came from.

```
any agent change → run eval suite (baseline vs candidate) → McNemar + bootstrap → merge or block
```

## Features

- **Observability first** — every run is traced with OpenTelemetry spans
  (LLM calls, tool calls, token cost, prompt version hash) and persisted to
  SQLite. Trajectory diffs show *where* behavior changed, not just *that* it did.
- **Two assertion layers** — cheap deterministic rules (output content, tool
  usage, turn/cost/latency budgets, workspace state) plus LLM-as-judge for
  semantic quality.
- **Judge calibration** — judges are evaluated too: score your judge against a
  human-labeled golden set (accuracy / Cohen's kappa / FPR / FNR) before you
  trust it as a gate.
- **Simulated users with hidden goals** — multi-turn rollouts against personas,
  including adversarial ones (e.g. a user who plays nice while fishing for your
  system prompt). Rule assertions backstop the LLM judge so a lenient simulated
  user can't let a leak slip through.
- **Coding agents** — cases can carry a repo-snapshot fixture; each sample runs
  in a fresh copy and assertions check the final workspace state
  (`command_exit`, diff size limits) — the SWE-bench FAIL_TO_PASS pattern.
- **Statistical gate** — pass^k sampling, McNemar's exact test and paired
  bootstrap CIs. The gate blocks *significant* regressions, not noise.
- **Parallel + rate-limit tolerant** — `--concurrency N` with exponential
  backoff on 429/5xx, so a rate-limited model plan slows the run instead of
  failing it.
- **GitHub Actions ready** — the included workflow runs the target branch as
  baseline and the PR as candidate, then blocks the merge on significant
  regression (exit code 2).

## What the gate looks like

```
$ fisherman compare baseline candidate

compare  A=baseline -> B=candidate  (8 common cases)

  exchange_instead  1.00 -> 0.00  <- changed
  greeting  1.00 -> 1.00
  refund_deadline  1.00 -> 0.00  <- changed
  refund_policy_answer  1.00 -> 0.00  <- changed
  ...

mean pass-rate delta (B-A): -0.750  95% CI [-1.000, -0.375]  (effect size)
McNemar: 6 regression flips vs 0 improvement flips, p=0.0312  (gate)
verdict: SIGNIFICANT REGRESSION (alpha=0.05) — gate would BLOCK
$ echo $?
2
```

McNemar's exact test alone decides the verdict; the bootstrap CI is reported as
effect size. Gating on both would be two chances to declare significance, which
pushes the real false-block rate above the stated alpha.

New here? Start with the **[5-minute tutorial](tutorial/README.md)** — break an agent on purpose and watch the tool catch it.

Full reference: **[docs/USAGE.md](docs/USAGE.md)** · Security: **[docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md)** · Contributing: **[CONTRIBUTING.md](CONTRIBUTING.md)**

## Quickstart

```bash
# Install once, use `fisherman` in any project — no PyPI release needed.
pipx install "fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman"
# or, with uv:
uv tool install "fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman"

# or into the current environment
pip install "fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman"

# or from a clone
pip install -e ".[web]"         # add [llm] for real-model judge/agents

# run the static regression suite (offline, deterministic toy agent)
# (`fisherman` and `python -m fisherman.cli` are interchangeable)
fisherman run --cases examples/cases.yaml \
    --agent examples.toy_agent:agent --judge-backend stub --samples 2

# multi-turn simulation against scripted personas (incl. a prompt-leak attack)
fisherman simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent:agent --judge-backend stub --samples 2

# coding-agent cases (workspace-state assertions on a repo fixture)
python -m fisherman.cli run --cases examples/cases_coding.yaml \
    --agent examples.coding_agent:agent

# the gate: statistically compare two runs
python -m fisherman.cli compare baseline candidate    # exit 2 = significant regression
python -m fisherman.cli diff baseline candidate       # trajectory diff

# case supply: distill new cases from recorded traces (tool_called derived
# from the observed tool-call sequence)
python -m fisherman.cli distill --out cases_distilled.yaml --limit 50
```

Plug in a real model (any LiteLLM-supported provider; Kimi K3 example):

```bash
export KIMI_API_KEY=sk-...
export KIMI_API_BASE=https://api.kimi.com/coding/v1
python -m fisherman.cli run --cases examples/cases.yaml \
    --agent examples.kimi_agent:agent --judge-backend litellm --judge-model k3 \
    --samples 2 --concurrency 3

# real K3 coding agent: function-calling loop with sandboxed file/shell tools
python -m fisherman.cli run --cases examples/cases_coding.yaml \
    --agent examples.kimi_coding_agent:agent
```

## Your agent's contract

Any callable works. Instrument it with OTel spans to unlock cost, tool and
trajectory assertions:

- `run`: `fn(str) -> str | {"output", "turns"}` — or `fn(task, env_dir)` for coding agents
- `simulate`: `fn(messages: list[dict]) -> str`
- spans: `tool.name` on tool spans, `gen_ai.usage.cost_usd` on LLM spans
  (`fisherman.tracing.set_token_usage` does the math), `prompt.version` hash

## Web dashboard

```bash
pip install -e ".[web]"
FISHERMAN_DB=eval.db uvicorn fisherman.web:app
```

Seven read-only pages over a recorded database: run history, per-case pass
rates with failed-assertion detail, span waterfalls, trajectory diffs, judge
calibration, and the `/compare` gate verdict — computed by the same
`compare_runs` the merge gate uses, so the browser cannot disagree with CI.

Read-only by design: the DB opens `mode=ro` and no route accepts a cases file.
`command_exit` assertions run shell commands by design, so user-submitted cases
on a public host would be remote code execution.

`docker build -t fisherman . && docker run -p 8080:8080 fisherman` serves a
self-contained demo whose database is seeded at build time by the offline toy
agents — no API keys, no volume.

## Cost budgets and model pricing

`max_cost_usd` needs to know what your model costs. The built-in table covers a
few models; price anything else with a YAML file:

```yaml
# pricing.yaml — USD per 1M tokens
claude-sonnet-4-5: [3.00, 15.00]
my-finetune: [0.20, 0.80]
```

```bash
export FISHERMAN_PRICING=pricing.yaml
```

For an unpriced model, `max_cost_usd` **fails** rather than passes. A budget
checked against an unknown cost is not a check, and silently treating an
unpriced model as free would make the assertion a no-op.

## How the CI gate works

`.github/workflows/fisherman.yml`: on every PR, a worktree of the target
branch runs as `baseline`, your PR runs as `candidate`, both share run ids in
one SQLite DB. `diff` always prints a trajectory report; `compare` exits 2 on
significant regression and blocks the merge. The examples run fully offline
(stub judge), so CI needs no secrets.

## Layout

```
src/fisherman/   tracing · storage · assertions · judge · retry · calibration
                  stats · compare · simulation · diff · distill · runner · cli
                  web + templates/   (read-only dashboard, [web] extra)
examples/         toy + real (Kimi K3) agents, cases, scenarios, golden set
tests/            offline pytest suite, no network and no API keys
```

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Note that 0.2.0 fixes three ways a gate could
silently stop gating; borderline comparisons that blocked in 0.1.0 may now pass.

## License

[MIT](LICENSE)
