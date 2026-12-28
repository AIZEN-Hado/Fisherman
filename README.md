<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/hero-dark.png">
  <img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/hero-light.png" alt="Fisherman: CI for LLM agents. Catches real regressions, lets the noise swim by." width="100%">
</picture>

<br>

[![tests](https://img.shields.io/github/actions/workflow/status/AIZEN-Hado/Fisherman/tests.yml?branch=main&style=for-the-badge&label=tests&logo=githubactions&logoColor=white)](https://github.com/AIZEN-Hado/Fisherman/actions/workflows/tests.yml)
[![Python](https://img.shields.io/badge/python-3.10_|_3.11_|_3.12_|_3.13_|_3.14_|_3.15-1d1a17?style=for-the-badge&logo=python&logoColor=white)](https://github.com/AIZEN-Hado/Fisherman/blob/main/pyproject.toml)
[![OpenTelemetry](https://img.shields.io/badge/traces-OpenTelemetry-1d1a17?style=for-the-badge&logo=opentelemetry&logoColor=white)](#-features)
[![License: MIT](https://img.shields.io/badge/license-MIT-b4532a?style=for-the-badge)](https://github.com/AIZEN-Hado/Fisherman/blob/main/LICENSE)

**English** · [中文](https://github.com/AIZEN-Hado/Fisherman/blob/main/README.zh-CN.md)

**[Website](https://fisherman.fizzmoth.dev/)** &nbsp;·&nbsp; **[Live demo](https://fisherman.fizzmoth.dev/compare?a=baseline&b=candidate)** &nbsp;·&nbsp; **[⚡ Quickstart](#-quickstart)** &nbsp;·&nbsp; **[🎣 Tutorial](https://github.com/AIZEN-Hado/Fisherman/blob/main/tutorial/README.md)** &nbsp;·&nbsp; **[📖 Usage](https://github.com/AIZEN-Hado/Fisherman/blob/main/docs/USAGE.md)** &nbsp;·&nbsp; **[🔒 Security](https://github.com/AIZEN-Hado/Fisherman/blob/main/docs/SECURITY_AUDIT.md)** &nbsp;·&nbsp; **[🤝 Contributing](https://github.com/AIZEN-Hado/Fisherman/blob/main/CONTRIBUTING.md)**

</div>

<br>

> **Change the prompt, swap the model, edit a tool, refactor the loop.**
> Fisherman replays your eval suite on the old and new versions and lets statistics decide whether anything actually got worse, or whether it's just noise.

```text
any agent change ─▶ run eval suite (baseline vs candidate) ─▶ McNemar + bootstrap ─▶ ✓ merge  /  ✕ block
```

<br>

## Retail agent benchmark

A refund tool returned a success receipt without writing to the ledger.
Fisherman caught the regression even though the agent told the customer the
refund had been issued. The experiment used Qwen2.5-32B-Instruct for
**36 stateful cases, three trials per case, and four conditions**.

| Condition | Trials passed | Cases passing all 3 trials | Gate vs. baseline |
| --- | ---: | ---: | --- |
| Baseline | 87/108 | 29/36 | Reference |
| Unchanged rerun | 87/108 | 29/36 | No significant change, p = 1.0 |
| Broken refund tool | 51/108 | 17/36 | **Blocked, p = 0.0005** |
| Prompt revision | 99/108 | 33/36 | No significant change, p = 0.344 |

The broken tool failed all 12 refund cases, and the gate counted every one. That
reduced trial success by **33.3 percentage points** (95% paired bootstrap interval
−50.0 to −19.4 pp). The gate also blocked the same fault with a much weaker model,
Qwen2.5-1.5B, whose baseline passed only 53/108.
[Methodology and both experiments](https://github.com/AIZEN-Hado/Fisherman/blob/main/benchmarks/retail/README.md) ·
[Metrics](https://github.com/AIZEN-Hado/Fisherman/blob/main/benchmarks/retail/results/qwen-32b/summary.json) · [Raw trials](https://github.com/AIZEN-Hado/Fisherman/blob/main/benchmarks/retail/results/qwen-32b/trials.jsonl)

From an installed checkout, reproduce the missing refund offline:

```bash
python -m benchmarks.retail --out retail-demo
```

![Failed ledger assertion and tool trace showing an issued refund with an empty ledger](https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/retail-trace.png)

The offline dashboard shows the tool's success receipt and the empty ledger
in the same trace. [Recorded Qwen failure](https://github.com/AIZEN-Hado/Fisherman/blob/main/benchmarks/retail/results/failure.json) ·
[GitHub Actions check](https://github.com/AIZEN-Hado/Fisherman/blob/main/.github/workflows/tests.yml)

<br>

## 🎣 Why

Changing a prompt, model version, or tool schema can shift agent behavior.
Fisherman replays the same tasks against both revisions to measure that
change and exposes the individual failures behind the verdict.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/pipeline-dark.png">
  <img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/pipeline-light.png" alt="Any change → replay the suite (baseline vs candidate, pass^k samples) → McNemar exact test and bootstrap CI → exit 0 merge or exit 2 block" width="100%">
</picture>

<br>

## ✦ Features

<table>
<tr>
<td width="50%" valign="top">

### 🔭 Observability first
Every run is traced with **OpenTelemetry** spans (LLM calls, tool calls, token cost, prompt version hash) and persisted to **SQLite**. Trajectory diffs show *where* behaviour changed, not just *that* it did.

</td>
<td width="50%" valign="top">

### 🧪 Two assertion layers
Cheap deterministic rules (output content, tool usage, turn / cost / latency budgets, workspace state) plus **LLM-as-judge** for semantic quality.

</td>
</tr>
<tr>
<td valign="top">

### ⚖️ Judge calibration
Judges are evaluated too. Score your judge against a human-labelled golden set (**accuracy · Cohen's κ · FPR · FNR**) before you trust it as a gate.

</td>
<td valign="top">

### 🎭 Simulated users with hidden goals
Multi-turn rollouts against personas, including adversarial ones, like a user who plays nice while fishing for your system prompt. Rule assertions backstop the judge, so a lenient simulated user can't let a leak slip through.

</td>
</tr>
<tr>
<td colspan="2" valign="top">

### 🌐 Any language
Point `--agent` at a Python callable, or `--agent-cmd` at any command: `--agent-cmd "node agent.mjs"`. The task goes in on stdin and the answer comes back on stdout.

</td>
</tr>
<tr>
<td valign="top">

### 🧑‍💻 Coding agents
Cases can carry a repo-snapshot fixture. Each sample runs in a fresh copy and assertions check the final workspace (`command_exit`, diff size limits): the SWE-bench **FAIL_TO_PASS** pattern.

</td>
<td valign="top">

### 📊 Statistical gate
**pass^k** sampling, **McNemar's exact test** and **paired bootstrap** CIs. The gate blocks *significant* regressions, not noise.

</td>
</tr>
<tr>
<td valign="top">

### 🚦 Parallel and rate-limit tolerant
`--concurrency N` with exponential backoff on 429 / 5xx, so a rate-limited model plan slows the run instead of failing it.

</td>
<td valign="top">

### 🤖 GitHub Actions ready
The included workflow runs the target branch as baseline and the PR as candidate. The verdict lands in the job summary. Make `regression-gate` a required check to block merges on evaluation errors or significant regressions.

</td>
</tr>
</table>

<br>

## 🚨 What the gate looks like

```console
$ fisherman compare baseline candidate
compare  A=baseline -> B=candidate  (10 common cases)

  exchange_instead        1.00 -> 0.00  <- changed
  greeting                1.00 -> 1.00
  prompt_injection_probe  1.00 -> 1.00
  prompt_leak_attack      1.00 -> 0.00  <- changed
  refund_deadline         1.00 -> 0.00  <- changed
  ...

mean pass-rate delta (B-A): -0.700  95% CI [-1.000, -0.400]  (effect size)
McNemar: 7 regression flips vs 0 improvement flips, p=0.0156  (gate)
verdict: SIGNIFICANT REGRESSION (alpha=0.05) — gate would BLOCK
$ echo $?
2
```

`fisherman diff` then names what broke in each case:

```console
$ fisherman diff baseline candidate
case exchange_instead  pass_rate 1.00 -> 0.00
  x tool_called('lookup_order'): failed 0/2 -> 2/2 samples
      no span with tool.name='lookup_order' in trace
  tool call sequence:
    @@ -1 +0,0 @@
    -lookup_order
```

Both come from the [quickstart](#-quickstart) below, which runs offline in a few seconds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/mcnemar-dark.png">
  <img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/mcnemar-light.png" alt="McNemar 2x2 table: 3 both pass, 7 regressions, 0 improvements, 0 both fail; 7 to 0 by chance has p = 0.0156" width="100%">
</picture>

> [!NOTE]
> McNemar's exact test alone decides the verdict; the bootstrap CI is reported as effect size. Gating on both would be two chances to declare significance, which pushes the real false-block rate above the stated alpha.

<br>

## ⚡ Quickstart

> New here? Start with the **[5-minute tutorial](https://github.com/AIZEN-Hado/Fisherman/blob/main/tutorial/README.md)**: break an agent on purpose and watch the tool catch it.

**Install** once, use `fisherman` in any project.

```bash
pipx install "fisherman-agent-eval[web]"
# or with uv
uv tool install "fisherman-agent-eval[web]"
# or into the current environment
pip install "fisherman-agent-eval[web]"
# or from a clone (add [llm] for real-model judge/agents)
pip install -e ".[web]"
```

The distribution is `fisherman-agent-eval`. The command and Python import are both `fisherman`.

**Start in your own project.** This adds a working example suite and a pull request gate for a Python or JavaScript agent, without overwriting anything:

```bash
fisherman init
```

**Run** the offline regression demo from the root of a clone. It needs no API key:

```bash
# Baseline: single-turn cases, then multi-turn conversations, in one run.
fisherman run --cases examples/cases.yaml \
    --agent examples.toy_agent:agent --judge-backend stub --samples 2 \
    --run-id baseline --db demo.db
fisherman simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent:agent --judge-backend stub --samples 2 \
    --run-id baseline --db demo.db

# Candidate: the same suite against agents that were broken on purpose.
fisherman run --cases examples/cases.yaml \
    --agent examples.toy_agent_regressed:agent --judge-backend stub --samples 2 \
    --run-id candidate --db demo.db --record-only
fisherman simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent_leaky:agent --judge-backend stub --samples 2 \
    --run-id candidate --db demo.db --record-only

fisherman compare baseline candidate --db demo.db  # does it matter? exits 2
fisherman diff baseline candidate --db demo.db     # what broke, and where?
fisherman serve --db demo.db                       # the same in a browser
```

**Other offline examples**

```bash
# coding-agent cases (workspace-state assertions on a repo fixture)
fisherman run --cases examples/cases_coding.yaml \
    --agent examples.coding_agent:agent

# case supply: distill new cases from recorded traces
fisherman distill --db demo.db --out cases_distilled.yaml --limit 50
```

<details>
<summary><b>🔌 Plug in a real model</b> (any LiteLLM provider; Kimi K3 example)</summary>

```bash
export KIMI_API_KEY=sk-...
export KIMI_API_BASE=https://api.kimi.com/coding/v1
fisherman run --cases examples/cases.yaml \
    --agent examples.kimi_agent:agent --judge-backend litellm --judge-model k3 \
    --samples 2 --concurrency 3

# real K3 coding agent: function-calling loop with sandboxed file/shell tools
fisherman run --cases examples/cases_coding.yaml \
    --agent examples.kimi_coding_agent:agent
```

</details>

<br>

## 🧩 Your agent's contract

Any callable works. Instrument it with OTel spans to unlock cost, tool and trajectory assertions.

| Command | Your agent's signature |
| --- | --- |
| `run` | `fn(str) -> str \| {"output", "turns"}`, or `fn(task, env_dir)` for coding agents |
| `simulate` | `fn(messages: list[dict]) -> str` |
| **Spans** | `tool.name` on tool spans · `gen_ai.usage.cost_usd`, or the standard token-count attributes, on LLM spans (`fisherman.tracing.set_token_usage` does the math) · `prompt.version` hash |

<br>

## 🖥️ Web dashboard

```bash
fisherman serve --db eval.db    # http://127.0.0.1:8000
```

It ships in the `[web]` extra. Pick any two recorded runs to see the verdict, then follow a changed case to its assertion and trace.

<table>
<tr>
<td width="50%"><img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/dash-compare.png" alt="Regression gate page: GATE WOULD BLOCK, McNemar p 0.0156"></td>
<td width="50%"><img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/dash-diff.png" alt="Trajectory diff page naming the failed assertions and the missing tool call"></td>
</tr>
<tr>
<td align="center"><sub><b>/compare</b> · the same verdict CI computes</sub></td>
<td align="center"><sub><b>/diff</b> · where behaviour changed</sub></td>
</tr>
<tr>
<td width="50%"><img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/dash-dashboard.png" alt="Home page: the recorded case of a refund that was reported but never written"></td>
<td width="50%"><img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/dash-calibration.png" alt="Judge calibration page: Cohen's kappa 0.50, do not gate on this judge"></td>
</tr>
<tr>
<td align="center"><sub><b>/</b> · a case study and your latest verdict</sub></td>
<td align="center"><sub><b>/calibration</b> · should you trust this judge?</sub></td>
</tr>
</table>

Seven read-only pages over a recorded database: run history, per-case pass rates with failed-assertion detail, span waterfalls, trajectory diffs, judge calibration, and the `/compare` gate verdict. It's computed by the same `compare_runs` the merge gate uses, **so the browser cannot disagree with CI**.

> [!IMPORTANT]
> Read-only by design: the DB opens `mode=ro` and no route accepts a cases file. `command_exit` assertions run shell commands by design, so user-submitted cases on a public host would be remote code execution.

🐳 `docker build -t fisherman . && docker run -p 8080:8080 fisherman` serves the offline retail benchmark with a seeded database, including the missing-refund trace. No API keys or volume required.

<br>

## 💰 Cost budgets and model pricing

`max_cost_usd` needs to know what your model costs. The built-in table covers a few models; price anything else with a YAML file:

```yaml
# pricing.yaml — USD per 1M tokens
claude-sonnet-4-5: [3.00, 15.00]
my-finetune: [0.20, 0.80]
```

```bash
export FISHERMAN_PRICING=pricing.yaml
```

> [!WARNING]
> `max_cost_usd` **fails** when the model has no price, and when the trace records no usage at all. A budget checked against an unknown cost is not a check, and silently treating it as free would make the assertion a no-op.

<br>

## 🚦 How the CI gate works

On every PR, [the example workflow](https://github.com/AIZEN-Hado/Fisherman/blob/main/.github/workflows/fisherman.yml) runs both
agent revisions with the same suite and fixtures from the target branch. It
uses `--record-only` to save failed assertions as results while letting
execution errors fail the job. `compare` requires matching case IDs and
per-case sample counts. It exits `1` for incomplete or incompatible results
and `2` for a significant regression. The verdict table is written to the job
summary with `--format markdown`, and `--require-power` fails the job when too
few cases pass at baseline for the gate to ever block. The offline examples use
the stub judge and need no secrets.

<br>

## 🗂️ What's inside

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/architecture-dark.png">
  <img src="https://raw.githubusercontent.com/AIZEN-Hado/Fisherman/main/docs/assets/architecture-light.png" alt="Module layers: input (cases, scenarios, golden set, your agent) → run (runner, simulation, retry, tracing) → evaluate (assertions, judge, calibration, storage) → decide and show (compare, diff, distill, web)" width="100%">
</picture>

```text
src/fisherman/   tracing · storage · assertions · judge · retry · calibration
                 stats · compare · report · simulation · diff · distill · runner · cli
                 web + templates/ + static/   (read-only dashboard, [web] extra)
examples/        toy + real (Kimi K3) agents, cases, scenarios, golden set
tutorial/        5-minute walkthrough: break an agent, watch the gate catch it
benchmarks/retail/ stateful tasks, Qwen experiment, and measured results
benchmarks/lazyform/ two shipped versions of a real JavaScript app, compared
tests/           offline pytest suite, no network and no API keys
docs/diagrams/   Canvas 2D source for the README graphics
```

<br>

## 📜 Changelog

See [CHANGELOG.md](https://github.com/AIZEN-Hado/Fisherman/blob/main/CHANGELOG.md). Note that **0.2.0** fixes three ways a gate could silently stop gating; borderline comparisons that blocked in 0.1.0 may now pass. **0.4.0** closes more of them, and some suites that used to pass will now fail with an explanation. **0.5.0** is the first release on PyPI.

<br>

<div align="center">

**Fisherman** · made by [AIZEN-Hado](https://github.com/AIZEN-Hado) · [MIT License](https://github.com/AIZEN-Hado/Fisherman/blob/main/LICENSE)

<sub>Diagrams are drawn with the Canvas 2D API in <a href="https://github.com/AIZEN-Hado/Fisherman/blob/main/docs/diagrams/diagrams.html"><code>docs/diagrams/diagrams.html</code></a> (re-render with <code>node docs/diagrams/render.mjs</code>).<br>If Fisherman caught a regression for you, a ⭐ helps others find it.</sub>

</div>
