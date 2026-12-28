# Retail agent regression benchmark

A customer asks for a refund. The tool reports success, but the refund ledger
remains empty. Fisherman checks that the agent selected the expected action and
that the final ledger contains the exact expected entries.

## Measured results

Two models ran the same cases, prompts and seeds.

### Qwen2.5-32B-Instruct

Run on an NVIDIA GeForce RTX 4090.

| Condition | Trials passed | All three passed | Input tokens | p50 / p95 per trial | McNemar p |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 87/108 | 29/36 | 19,185 | 51 / 82 ms | — |
| Unchanged rerun | 87/108 | 29/36 | 19,185 | 50 / 80 ms | 1.0 |
| Broken refund tool | 51/108 | 17/36 | 19,185 | 50 / 81 ms | 0.00049 |
| Prompt revision | 99/108 | 33/36 | 17,781 | 50 / 80 ms | 0.344 |

The tool fault failed all 12 refund cases. The gate blocked it. The seven baseline
failures are the model's own and repeat in every trial: it does not ask for a missing
order number (4 cases), and it tries to refund orders that were canceled, in transit or
still processing (3 cases). The refund tool refuses those. The prompt revision fixed all
seven and broke three others, where it asks for an order number the customer already gave.

This model answers almost the same way every time, so the unchanged rerun matched
exactly. That makes it a weaker noise check than the 1.5B rerun below.

[Metrics](results/qwen-32b/summary.json) · [Raw trials](results/qwen-32b/trials.jsonl) ·
[Failure trace](results/qwen-32b/failure.json)

### Qwen2.5-1.5B-Instruct

Run on an Intel Core i7-1255U with six CPU threads.

| Condition | Trials passed | All three passed | Input tokens | p50 / p95 per trial | McNemar p |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 53/108 | 13/36 | 19,185 | 132 / 1,057 ms | — |
| Unchanged rerun | 53/108 | 16/36 | 19,185 | 127 / 1,014 ms | 0.250 |
| Broken refund tool | 18/108 | 2/36 | 19,185 | 126 / 1,082 ms | 0.00098 |
| Prompt revision | 53/108 | 17/36 | 17,781 | 121 / 1,084 ms | 0.289 |

The tool fault caused 11 cases to lose their all-trial pass status. No cases
gained it. The gate blocked the fault. The prompt revision improved status
updates (4 → 15 successful trials out of 24) and worsened requests with missing
order IDs (6 → 0 out of 12). The same aggregate count hid both changes. In
`refund_before_deadline`, the model selected the correct refund action and
the tool reported success for order `O104`. The ledger assertion observed an
empty list.

[Metrics](results/summary.json) · [Raw trials](results/trials.jsonl) ·
[Failure trace](results/failure.json)

## Reproduce the failure offline

From the repository root, after installing Fisherman with
`python -m pip install -e .`:

```bash
python -m benchmarks.retail --out retail-demo
```

Use a new output directory for each run. The scripted reference follows the
retail policy. The broken variant returns the same receipt while skipping the
ledger write. Each trial copies its fixture into a new workspace.

```bash
fisherman compare baseline tool-regression --db retail-demo/retail.db
```

The comparison should exit `2`. Read `retail-demo/failure.json` to see the
failed ledger assertion and its tool span. To open the same trace in the
dashboard, install the `web` extra, run the command below, and select a failed
case under **Runs → tool-regression**.

```bash
fisherman serve --db retail-demo/retail.db
```

## Reproduce the model experiment

The 1.5B experiment uses Qwen2.5-1.5B-Instruct with Q4_K_M weights and the native
llama.cpp completion endpoint. See [model.json](model.json) for the pinned
model revision and SHA-256. The model selects an action from four legal
codes. The Python controller performs the lookup and applies the selected
action to the fixture. The refund tool checks eligibility independently.

Download the pinned [weights](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9)
and use the [llama.cpp b8500 release](https://github.com/ggml-org/llama.cpp/releases/tag/b8500).
Start the CPU server with these settings:

```bash
llama-server --model qwen2.5-1.5b-instruct-q4_k_m.gguf \
  --host 127.0.0.1 --port 8789 --ctx-size 2048 --threads 6 \
  --threads-batch 6 --parallel 1 --n-gpu-layers 0
```

Then run the four conditions:

```bash
python -m benchmarks.retail --endpoint http://127.0.0.1:8789/completion --out retail-qwen
```

For the 32B model, download the files listed in [model-32b.json](model-32b.json), start
the server with `--ctx-size 2048 --parallel 1 --n-gpu-layers 99`, and add
`--model benchmarks/retail/model-32b.json`. It fits on a 24 GB GPU.

The conditions are:

| Condition | Change from baseline |
| --- | --- |
| Baseline | Policy prose and the normal refund tool |
| Unchanged rerun | New sampling seeds |
| Broken refund tool | Success receipt with no ledger write, using the baseline seeds |
| Prompt revision | Ordered decision rules with explicit missing-ID handling, using the baseline seeds |

## How to read the results

The 36 synthetic cases cover eligible and ineligible refunds, duplicate
refunds, order status requests, and requests with a missing or inaccessible
order. The input policy and expected action for each case are in
[tasks.yaml](tasks.yaml). The two prompts are in [agent.py](agent.py).
The dataset and prompts use fictitious accounts, orders, and amounts.

Each condition runs three trials per case by default. A trial passes when
both the selected action and the exact refund ledger match the annotation.
Fisherman uses McNemar's exact test on whether each case passed every trial.
The paired bootstrap interval summarizes the difference in mean trial pass
rate. This separates a change in all-trial reliability from variation in
the total number of successful trials.

The run exports `summary.json` with model and dataset provenance, counts,
latency percentiles, token totals, and paired comparisons. `trials.jsonl`
contains each sample's outcome, seed, timing, reply, and assertions.
`failure.json` stores one missing-ledger failure with its spans.
Local inference incurred no hosted API charges. Hardware and energy costs
were outside this measurement, so the per-trial dollar estimate is unset.

The experiment measures a constrained action-selection agent on a synthetic
suite. Task variants share the same policy and structure, so the confidence
intervals describe this suite. The unchanged rerun is one check against a
false block, and CPU latency depends on the machine and prompt cache.
