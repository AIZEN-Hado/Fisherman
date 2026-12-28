# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.1]

### Added

- The retail benchmark also has results for Qwen2.5-32B-Instruct, and `--model` selects
  which pinned model it records.

## [0.5.0]

The first release on PyPI: `pip install fisherman-agent-eval`.

### Added

- `fisherman init` adds a working starter suite and a pull request gate to a Python
  or JavaScript project. It never overwrites a file.
- `--agent-cmd` for `run` and `simulate` evaluates an agent in any language: the task
  goes to the command's stdin and the answer comes from its stdout. A JSON reply can
  report tool calls, turns and token usage. `--agent-timeout` limits each call.
- A [benchmark on a real application](benchmarks/lazyform/README.md): two shipped versions
  of the LazyForm extension's answer writer, compared on its own labelled questions.

### Changed

- CI also tests Python 3.14 and 3.15, and the Docker image uses Python 3.15.
- The public demo is pre-rendered and served entirely by Cloudflare Workers. It no
  longer depends on a container host, so it has no cold starts.

## [0.4.0]

### Fixed — more ways a check could silently stop checking

Suites that relied on any of these will now fail and say why.

- **Judge.** A reply such as `"pass": "false"`, a `NaN` score, or no verdict at
  all could pass, and a broken judge passed every `expect_achieved: false`
  scenario. Only a clear verdict counts now. The stub judge no longer passes a
  rubric that quotes no keywords.
- **Cases without assertions**, including a misspelled `assertions:` key, are
  rejected instead of always passing. Empty strings, invalid regular expressions,
  non-numeric limits and unknown `command_exit` or `judge` settings are rejected
  when the suite loads.
- **`max_cost_usd`** fails when a trace has no usage recorded. Spans that carry
  only the standard `gen_ai.usage.input_tokens` / `output_tokens` attributes are
  now priced.
- **`file_diff_max_files`** compares with the original fixture, so an agent can no
  longer hide edits by committing them.
- **`output_*` rules in simulations** look only at what the agent said. The
  simulated user's words could satisfy them before. A conversation that never
  happened fails.
- **Tracing** works when the agent sets up its own OpenTelemetry provider. Its
  spans were lost before. A case that records no span stops the run with an error.
- **Edited agents** are always compiled from source. Python could reuse stale
  bytecode after a same-size edit within a second of the previous run, which
  evaluated the old agent.
- **The "too small to gate" warning** counts cases that pass at baseline, because
  only those can regress.
- **Exit code `2` always means a regression.** Usage errors used to exit `2` too,
  and now exit `1`.
- Commands that only read no longer create an empty database when the path is
  mistyped, and the dashboard no longer shows a cached verdict after new results
  are written.

### Added

- A 36-case stateful retail benchmark with a local Qwen experiment and an offline
  regression demo that exercises the CI gate.
- Trace details show the evaluation result and failed assertions when available.
- `fisherman serve` opens the dashboard, and `fisherman --version` prints the version.
- `compare --format json|markdown` for scripts and job summaries, and
  `compare --require-power` to fail when the gate could never block.
- `diff` names the assertions that started or stopped failing, in the CLI and the
  dashboard.
- Dashboard: a run picker, changed cases first, links from a verdict to the diff
  and trace behind it, `/healthz`, `HEAD` requests, security headers and a layout
  that fits phones. `/compare` and `/diff` without parameters open the newest pair.
- Type information for importers (`py.typed`), a `dev` extra, and CI jobs that test
  the built wheel and the Docker image.
- A security policy, issue forms and a pull request template.

### Changed

- The example workflow writes the verdict to the job summary and uses
  `--require-power`.
- Early planning documents moved to `docs/history/`.

## [0.3.0]

- `compare` requires matching case IDs and valid sample indices and counts.
  Incompatible runs are reported as an error by the CLI and dashboard.
- The direction of a significant verdict now follows the McNemar flips.
  The bootstrap interval still reports the change in mean sample pass rate.
- `run` and `simulate` support `--record-only` for CI and reject empty suites
  and duplicate case IDs. The example workflow runs both revisions against
  the target branch's suite and stops on evaluation errors.
- The distribution is `fisherman-agent-eval`. The Python import and CLI
  command are `fisherman`.

## [0.2.0] — 2026-10-30

### Changed — distribution renamed

- This checkout used `fisherman` as the distribution name. Version 0.3.0
  changes the distribution name to avoid the conflict on PyPI.

### Added — dashboard design pass

- Full visual rebuild of the dashboard: one ochre accent with saturated colour
  reserved for verdicts, warm-tinted neutrals, mono-forward data typography,
  tabular figures, sticky table headers, grain overlay, and tinted shadows. No
  webfont or external asset, so the page stays self-contained offline.
- Every text colour verified at **WCAG AA** (worst ratio 4.61) in both light and
  dark themes.
- Skip-to-content link, semantic landmarks, visible focus rings,
  `aria-current` on the active nav item, reduced-motion support, favicon, and
  social/meta tags.
- Custom HTML error pages replacing raw JSON for browsers — the 503 page prints
  the exact commands to seed a database. API clients sending
  `Accept: application/json` still get JSON.
- Real empty states that name the command to run instead of one line of italics.

### Fixed — three ways a gate could silently stop gating

- **`max_cost_usd` no longer passes on unpriced models.** `estimate_cost`
  returned `0.0` for any model outside a three-entry table, so a budget
  assertion passed unconditionally — including on a one-character typo in a
  model name. It now returns `None`, the span records
  `gen_ai.usage.unpriced_model`, and the assertion **fails** with remediation
  instead of reporting green on an unverifiable budget.
  **Breaking:** `estimate_cost` returns `float | None`.
- **`compare` no longer ORs two significance tests.** The gate combined
  McNemar's p-value with "bootstrap CI excludes zero", which is two chances to
  declare significance and pushed the real false-block rate above the stated
  alpha. McNemar is now the sole gate; the CI is reported as effect size.
  **Breaking:** borderline comparisons that previously blocked may now pass.
- **Span export failures are logged and no longer discard their batch.** A
  dropped span silently weakened every trace-derived assertion. Spans are now
  written independently and failures are logged with the span name.

### Added

- **Web dashboard** (`python -m pip install -e ".[web]"`) — seven read-only routes
  over a recorded eval database, including a `/compare` verdict computed by the
  same code path as the CI gate. `uvicorn fisherman.web:app`.
- **Configurable model pricing** via `$FISHERMAN_PRICING` (see
  `pricing.example.yaml`), so pricing is configuration rather than source.
- **`compare_runs()`** in a new `fisherman.compare` module — the gate's
  decision logic, now shared by the CLI and the dashboard.
- **`Storage(read_only=True)`** opens SQLite with `mode=ro` and skips schema
  setup.
- **`calibrate --concurrency N`** — judge calls are IO-bound and were running
  one sequential round-trip per golden item.
- **Minimum-sample warning** when a golden set has fewer than 20 items, where
  kappa is too noisy to justify gating.
- **CI runs the test suite** on Python 3.10–3.13, and asserts the examples
  still run with no API keys. Previously CI ran only the eval gate.
- **Release workflow** publishing to PyPI via Trusted Publishing on a `v*` tag,
  with a tag-versus-packaged-version check.
- **Dockerfile** building a self-contained demo image with a build-time seeded
  database.

### Changed

- SQLite opens in WAL mode; spans commit one per insert, so concurrent workers
  previously serialized behind a rollback-journal fsync.
- Indexes on `case_results(run_id)` and `spans(trace_id)`, the columns every
  hot query filters on.
- `.env.example` is bilingual, matching the READMEs.

## [0.1.0]

Initial release: OTel tracing to SQLite, deterministic + LLM-judge assertion
layers, judge calibration, simulated users with hidden goals, coding-agent
workspace assertions, pass^k sampling, McNemar + paired bootstrap gate,
trace distillation, GitHub Actions gate.
