# Tutorial: catch a regression in 4 commands

Five minutes, no API key, nothing to configure. You will break an agent on
purpose and watch the tool catch it.

From the repo root:

```bash
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e ".[web]"
cd tutorial
```

## The two files

`my_agent.py` — stands in for your AI. Plain if/else so this runs offline:

```python
def agent(question: str) -> str:
    if "refund" in question.lower():
        return "You can get a refund within 30 days."
    ...
```

`cases.yaml` — what you expect it to say:

```yaml
- id: refund_question
  input: "How do I get a refund?"
  assertions:
    - output_contains: "30 days"      # the answer MUST contain this
```

## 1. Test it, and save the result as "before"

```bash
fisherman run \
    --cases cases.yaml --agent my_agent:agent \
    --samples 3 --run-id before --db tut.db
```

```
PASS  refund_question  (samples 3/3, pass_rate=1.00, 1.3ms, $0.000000)
PASS  shipping_question  (samples 3/3, pass_rate=1.00, 1.0ms, $0.000000)

2/2 cases passed  (mean pass rate 1.00)
```

`--samples 3` runs each case three times. A real model gives a different answer
each time, so one run would prove nothing.

## 2. Break it

Open `my_agent.py` and change `"30 days"` to `"a month"`. Same meaning to a
human. The kind of edit that sails through code review.

## 3. Test again, save as "after"

```bash
fisherman run \
    --cases cases.yaml --agent my_agent:agent \
    --samples 3 --run-id after --db tut.db
```

```
FAIL  refund_question  (samples 0/3, pass_rate=0.00, 1.2ms, $0.000000)
      x [sample 0] output_contains('30 days'): substring not found in output
      x [sample 1] output_contains('30 days'): substring not found in output
      x [sample 2] output_contains('30 days'): substring not found in output
```

Caught — with the exact case and the exact assertion that broke.

## 4. Compare the two runs

```bash
fisherman compare before after --db tut.db
```

```
  refund_question    1.00 -> 0.00  <- changed
  shipping_question  1.00 -> 1.00
```

That is the whole tool: **save a result → change your agent → save again →
compare.** Run `fisherman serve --db tut.db` to see the same thing in a browser.

## Why it says "gate would PASS" anyway

With only 2 cases, `compare` reports the failure but will not block a build:

```
WARNING: only 2 of 2 cases pass at baseline, but McNemar needs 6
one-directional flips to reach p < 0.05. This comparison cannot block a
regression at any severity: ...
```

The gate demands statistical evidence, and 2 cases cannot provide it — like a
poll of two people. Six is the minimum where blocking is possible; **15–30 is
what you want in practice.** This is deliberate: it is why the gate does not
fire on a model's random noise. In CI, `compare --require-power` makes such a
suite fail instead of quietly passing.

## Next

- Add more cases to `cases.yaml` until you have 6+, then repeat step 4 and
  watch the verdict change to `SIGNIFICANT REGRESSION`.
- Point `--agent` at your own module — any `fn(str) -> str` works, including a
  six-line wrapper around an HTTP call to an agent written in another language.
- Full reference: [../docs/USAGE.md](../docs/USAGE.md)
