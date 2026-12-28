# A real application: LazyForm

[LazyForm](https://github.com/AIZEN-Hado/LazyForm) is a Chrome extension that drafts
answers to job application questions. This benchmark runs its own answer writer, in
JavaScript, through `--agent-cmd`. It compares two versions that shipped: 1.5.0 and
1.7.1. The prompt and the way background is sent were rewritten in between.

## Result

| Tries passed | 1.5.0 | 1.5.0 again | 1.7.1 |
| --- | ---: | ---: | ---: |
| Can be answered, straightforward wording | 92/99 | 93/99 | 93/99 |
| Can be answered, reworded | 15/48 | 15/48 | 31/48 |
| Never done, should stay blank | 45/48 | 45/48 | 45/48 |
| **All tries** | 152/195 | 153/195 | 169/195 |
| Questions passing all 3 tries | 50/65 | 51/65 | 54/65 |

| Comparison | Change in average pass rate (95% interval) | Got worse / better | Gate |
| --- | --- | --- | --- |
| 1.5.0 → 1.7.1 | +8.7 points (+1.5 to +16.4) | 1 / 5 | No significant change, p = 0.22 |
| 1.5.0 → 1.5.0 again | +0.5 points (0.0 to +1.5) | 0 / 1 | No significant change, p = 1.0 |

**The gate lets 1.7.1 through.** The average pass rate rose, but only questions that
flip between passing all three tries and not count towards the verdict, and there were
too few flips for a significant result in either direction.

**One question went from passing to failing, and reading the answers explains it.** Asked
"Tell us about an event you ran", the model padded a true story with invented details.
1.5.0 showed those answers. In a rerun, 1.7.1 blanked the answer after the model made up
attendance figures ("over 200 students"), which its fact check rejects. The suite
scores the blank as worse, but for a job application it is the safer outcome. Treat a
flip as a reason to read the answers, not as the conclusion.

## What this does not show

- It does not show Fisherman blocking a real regression. This change did not contain a
  significant one.
- The model is a small one, Qwen3 4B Instruct. LazyForm users connect their own, often
  larger, models.
- An answer passes if it draws on the right job or project. The checks do not look for
  invented details, so passing does not mean every sentence is true.
- The people are made up, and the questions and labels are LazyForm's own. Only the
  words that identify the right job or project (`EVIDENCE` in `make_cases.mjs`) were
  written for this benchmark, before any result was known.

## A mistake worth knowing about

The first 1.5.0 runs were invalid. The adapter returned whole replies, 1.5.0 reads only
streamed ones, and it fell back to its offline draft without an error. The noise check
gave it away: the two 1.5.0 runs matched word for word, although the model samples at
temperature 0.7. Both runs were repeated with the adapter fixed, and it now stops if the
app cannot read a reply. 1.7.1 reads both formats, so its run was kept.

## Reproduce

| | |
| --- | --- |
| Before | LazyForm `7fdc2fa` (1.5.0) |
| After | LazyForm `a9daa25` (1.7.1) |
| Model | `ai/qwen3:4b-instruct-2507-q4_K_M` from Docker Hub, SHA-256 `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597` |
| Runtime | llama.cpp from `llama-cpp-python` 0.3.38, CPU, 4 threads |
| Sampling | temperature 0.7, 3 tries per question, 65 questions |

```bash
llama-server -m model.gguf --alias local --port 8790 -c 16384 -np 4 --jinja

LAZYFORM_DIR=/path/to/lazyform-1.5.0 fisherman run --cases cases.yaml \
    --agent-cmd "node agent.mjs" --samples 3 --concurrency 4 \
    --run-id v1.5.0 --db eval.db --record-only
LAZYFORM_DIR=/path/to/lazyform-1.7.1 fisherman run --cases cases.yaml \
    --agent-cmd "node agent.mjs" --samples 3 --concurrency 4 \
    --run-id v1.7.1 --db eval.db --record-only

fisherman compare v1.5.0 v1.7.1 --db eval.db
```

A run takes 15 to 35 minutes on 4 CPU cores. Every answer is in
[results/trials.jsonl](results/trials.jsonl).
