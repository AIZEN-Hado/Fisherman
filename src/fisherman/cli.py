from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import sys
from collections.abc import Callable, Iterator
from importlib.machinery import (
    EXTENSION_SUFFIXES,
    SOURCE_SUFFIXES,
    ExtensionFileLoader,
    FileFinder,
    SourceFileLoader,
)
from pathlib import Path
from typing import NoReturn

import yaml

from . import __version__
from .calibration import MIN_GOLDEN_ITEMS, load_golden, run_calibration, store_calibration
from .command_agent import AgentCommandError, command_agent
from .compare import DEFAULT_ALPHA, ComparisonDataError, compare_runs, validate_alpha
from .diff import diff_runs, span_depths
from .distill import distill_cases, parse_since, render_cases_yaml
from .judge import Judge, build_backend
from .report import RENDERERS
from .runner import load_cases, run_cases
from .simulation import SimulatedUser, load_scenarios, run_scenarios
from .starter import FOLDER, agent_option, write_starter
from .storage import Storage
from .tracing import init_tracing


class CLIError(Exception):
    """A problem with the user's input, reported in one line without a traceback."""


@contextlib.contextmanager
def _input_errors() -> Iterator[None]:
    """Turn a bad file or argument into a CLIError.

    Only wrap loading, never the agent itself: a ValueError raised inside the
    agent under test needs its traceback.
    """
    try:
        yield
    except yaml.YAMLError as e:
        raise CLIError(f"invalid YAML: {e}") from e
    except (OSError, ValueError) as e:
        raise CLIError(str(e)) from e


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Exit 1 on a usage error.

        argparse defaults to 2, which is how `compare` reports a significant
        regression. A misspelled flag must not read as a gate verdict.
        """
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def _open_recorded(path: str) -> Storage:
    """Open a database that a command is about to read.

    SQLite creates a missing file on open, so a mistyped --db would leave an
    empty database behind and report "no results" instead of the real mistake.
    """
    if not Path(path).is_file():
        raise CLIError(f"no eval database at {path!r}; record one with `fisherman run --db {path}`")
    return Storage(path)


def _load_dotenv(path: str | Path = ".env") -> list[str]:
    """Minimal .env loader so local runs don't need manual `export`.

    KEY=VALUE lines, `#` comments, optional surrounding quotes. Existing
    environment variables win — .env only fills in what is missing.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    loaded = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


class _FreshSourceLoader(SourceFileLoader):
    """Compile from source every time, ignoring ``__pycache__``.

    Python trusts cached bytecode when the source's mtime (whole seconds) and
    size both match. An agent edited to a same-length value within a second of
    the last run matches, so the *old* agent would be evaluated and pass.
    """

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


_fresh_source_hook = FileFinder.path_hook(
    (ExtensionFileLoader, EXTENSION_SUFFIXES), (_FreshSourceLoader, SOURCE_SUFFIXES)
)


def _project_path_hook(path: str):
    """Handle the user's own modules only; installed packages keep their cache."""
    resolved = Path(path or ".").resolve()
    if not resolved.is_relative_to(Path.cwd()) or "site-packages" in resolved.parts:
        raise ImportError("not project source")
    return _fresh_source_hook(str(resolved))


def _import_project_source_fresh() -> None:
    if _project_path_hook not in sys.path_hooks:
        sys.path_hooks.insert(0, _project_path_hook)
    # Finders created before the hook existed would bypass it.
    sys.path_importer_cache.clear()


def _load_agent(spec: str):
    """Load 'module:callable', e.g. examples.toy_agent:agent."""
    module_name, _, attr = spec.partition(":")
    if not module_name or not attr:
        raise ValueError(f"--agent must be 'module:callable', got {spec!r}")
    # An installed console script, unlike `python -m`, does not put the current
    # directory on sys.path, so a globally installed fisherman would fail to
    # import the user's agent module sitting right next to their cases.yaml.
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    _import_project_source_fresh()
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as e:
        raise ValueError(f"cannot import module {module_name!r} from {cwd}: {e}") from e
    fn = getattr(module, attr, None)
    if not callable(fn):
        raise ValueError(f"{spec!r} does not resolve to a callable")
    return fn


def _agent_from_args(args) -> tuple[Callable, str]:
    """The agent callable, and the name recorded for it."""
    if args.agent_cmd is not None:
        return command_agent(args.agent_cmd, timeout=args.agent_timeout), args.agent_cmd
    return _load_agent(args.agent), args.agent


def _build_judge(args) -> Judge | None:
    backend_name = getattr(args, "judge_backend", None)
    if backend_name is None:
        return None
    backend = build_backend(backend_name, model=getattr(args, "judge_model", "gpt-4o-mini"))
    label = backend_name if backend_name == "stub" else f"litellm:{args.judge_model}"
    return Judge(backend, backend_name=label)


def _add_agent_args(p: argparse.ArgumentParser, callable_help: str, stdin_help: str) -> None:
    agent = p.add_mutually_exclusive_group(required=True)
    agent.add_argument("--agent", help=callable_help)
    agent.add_argument(
        "--agent-cmd",
        metavar="COMMAND",
        help=f"command that runs an agent in any language: gets {stdin_help} on stdin,"
        " prints the answer (or a JSON reply) to stdout",
    )
    p.add_argument(
        "--agent-timeout",
        type=_positive_float,
        default=600.0,
        metavar="SECONDS",
        help="stop the run if one --agent-cmd call takes longer (default: 600)",
    )


def _add_judge_args(p: argparse.ArgumentParser, required: bool) -> None:
    p.add_argument(
        "--judge-backend",
        choices=["litellm", "stub"],
        default=None if not required else "litellm",
        required=required,
        help="judge backend: litellm (real model) or stub (offline, deterministic)",
    )
    p.add_argument("--judge-model", default="gpt-4o-mini", help="model for the litellm backend")


def _alpha(value: str) -> float:
    """argparse type for --alpha, so a bad value is a usage error not a crash."""
    try:
        return validate_alpha(float(value))
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _merge_paths(existing: str | None, new: str) -> str:
    if not existing:
        return new
    return existing if new in existing.split(" + ") else f"{existing} + {new}"


def _print_summary(summary, agent_spec: str, source: str) -> None:
    print(
        f"run {summary.run_id}  agent={agent_spec}  {source}"
        f"  samples={summary.samples_per_case}\n"
    )
    for report in summary.reports:
        status = "PASS" if report.passed else "FAIL"
        n_ok = sum(1 for s in report.samples if s.passed)
        sample_info = f"samples {n_ok}/{len(report.samples)}, pass_rate={report.pass_rate:.2f}"
        print(
            f"{status}  {report.case.id}  ({sample_info},"
            f" {report.duration_ms:.1f}ms, ${report.cost_usd:.6f})"
        )
        for s in report.samples:
            for r in s.results:
                if not r.passed:
                    print(f"      x [sample {s.sample_idx}] {r.name}: {r.detail}")
    print(
        f"\n{summary.passed}/{summary.total} cases passed"
        f"  (mean pass rate {summary.mean_pass_rate:.2f})"
    )


def _cmd_init(args) -> int:
    root = Path.cwd()
    language = args.language or ("js" if (root / "package.json").is_file() else "python")
    try:
        written, kept = write_starter(root, language)
    except OSError as e:
        raise CLIError(f"cannot create the starter files: {e}") from e
    for name in written:
        print(f"created  {name}")
    for name in kept:
        print(f"kept     {name}  (already exists)")
    agent_file = f"{FOLDER}/agent.{'mjs' if language == 'js' else 'py'}"
    run = f"fisherman run --cases {FOLDER}/cases.yaml {agent_option(language)}"
    print(
        f"""
Try it now. It passes, using a stand-in agent:
  {run} --db {FOLDER}/eval.db --run-id baseline

Then:
  1. call your own agent from {agent_file}
  2. put real requests in {FOLDER}/cases.yaml
  3. commit. Every pull request after that is compared with its target branch"""
    )
    return 0


def _cmd_run(args) -> int:
    with _input_errors():
        agent_fn, agent_name = _agent_from_args(args)
        judge = _build_judge(args)
        cases = load_cases(args.cases, judge=judge)
    storage = Storage(args.db)
    try:
        tracer = init_tracing(storage)
        if args.run_id:
            storage.delete_run_results(args.run_id, case_ids=[c.id for c in cases])
        summary = run_cases(
            agent_fn,
            cases,
            storage,
            tracer,
            run_id=args.run_id,
            samples=args.samples,
            concurrency=args.concurrency,
        )
        existing = storage.get_run(summary.run_id)
        total, passed = storage.run_totals(summary.run_id)
        storage.record_run(
            run_id=summary.run_id,
            agent=agent_name,
            cases_path=_merge_paths(existing["cases_path"] if existing else None, args.cases),
            total=total,
            passed=passed,
        )
        _print_summary(summary, agent_name, f"cases={args.cases}")
        return 0 if summary.ok or args.record_only else 1
    finally:
        storage.close()


def _cmd_simulate(args) -> int:
    with _input_errors():
        agent_fn, agent_name = _agent_from_args(args)
        judge = _build_judge(args)
        scenarios = load_scenarios(args.scenarios, judge=judge)
        user_backend = None if args.user_backend == "stub" else build_backend("litellm", args.user_model)
        if user_backend is None:
            for s in scenarios:
                SimulatedUser(s.persona)  # rejects a persona nobody can play
    storage = Storage(args.db)
    try:
        tracer = init_tracing(storage)
        if args.run_id:
            storage.delete_run_results(args.run_id, case_ids=[s.id for s in scenarios])
        summary = run_scenarios(
            agent_fn,
            scenarios,
            storage,
            tracer,
            user_backend=user_backend,
            run_id=args.run_id,
            samples=args.samples,
            concurrency=args.concurrency,
        )
        existing = storage.get_run(summary.run_id)
        total, passed = storage.run_totals(summary.run_id)
        storage.record_run(
            run_id=summary.run_id,
            agent=agent_name,
            cases_path=_merge_paths(existing["cases_path"] if existing else None, args.scenarios),
            total=total,
            passed=passed,
        )
        _print_summary(summary, agent_name, f"scenarios={args.scenarios}")
        return 0 if summary.ok or args.record_only else 1
    finally:
        storage.close()


def _cmd_calibrate(args) -> int:
    with _input_errors():
        judge = _build_judge(args)
        items = load_golden(args.golden)
    assert judge is not None  # --judge-backend is required for this command
    storage = Storage(args.db)
    try:
        report = run_calibration(items, judge, concurrency=args.concurrency)
        cal_id = store_calibration(storage, report, judge.backend_name, args.golden)

        print(f"calibration #{cal_id}  judge={judge.backend_name}  golden={args.golden}\n")
        for r in report.items:
            mark = "ok " if r.agree else "DISAGREE"
            print(
                f"  {mark}  {r.item.id}  human={'pass' if r.item.label else 'fail'}"
                f"  judge={'pass' if r.verdict.passed else 'fail'} (score={r.verdict.score:.2f})"
            )
            if not r.agree:
                print(f"        rationale: {r.verdict.rationale}")
                if r.item.note:
                    print(f"        human note: {r.item.note}")

        m = report.metrics
        print(
            f"\njudge vs human:  accuracy={m['accuracy']:.2f}  kappa={m['kappa']:.2f}"
            f"  fpr={m['fpr']:.2f}  fnr={m['fnr']:.2f}"
            f"  (tp={int(m['tp'])} tn={int(m['tn'])} fp={int(m['fp'])} fn={int(m['fn'])})"
        )
        if m["kappa"] < 0.6:
            print(
                "WARNING: kappa < 0.6 — this judge disagrees with humans too often;"
                " do not trust it as a CI gate until its prompt is improved."
            )
        if report.invalid:
            print(
                f"WARNING: {report.invalid} judge replies held no usable verdict and count as"
                " disagreements; check the judge model and its credentials."
            )
        # kappa over a handful of items carries no more information than a coin
        # flip, but prints with the same authority as kappa over hundreds.
        if int(m["n"]) < MIN_GOLDEN_ITEMS:
            print(
                f"WARNING: only {int(m['n'])} golden items (< {MIN_GOLDEN_ITEMS})."
                " kappa is too noisy at this sample size to justify gating on;"
                " treat it as a smoke test and label more items."
            )
        return 0
    finally:
        storage.close()


def _cmd_compare(args) -> int:
    storage = _open_recorded(args.db)
    try:
        try:
            cmp = compare_runs(storage, args.run_a, args.run_b, alpha=args.alpha)
        except LookupError as e:
            print(f"Cannot compare: {e}", file=sys.stderr)
            return 1
        except ComparisonDataError as e:
            print(f"Cannot compare: {e}. Rerun both agents with the same suite and sample counts.", file=sys.stderr)
            return 1

        print(RENDERERS[args.format](cmp))
        if args.require_power and cmp.underpowered:
            print(f"error: {cmp.power_warning}", file=sys.stderr)
            return 1
        return cmp.exit_code
    finally:
        storage.close()


def _cmd_diff(args) -> int:
    storage = _open_recorded(args.db)
    try:
        diffs = diff_runs(storage, args.run_a, args.run_b)
        if not diffs:
            print(f"runs {args.run_a} and {args.run_b} have no cases in common")
            return 1
        changed = [d for d in diffs if d.changed]
        print(f"trajectory diff  A={args.run_a} -> B={args.run_b}\n")
        for d in changed:
            print(f"case {d.case_id}  pass_rate {d.pass_rate_a:.2f} -> {d.pass_rate_b:.2f}")
            for shift in d.assertion_shifts:
                print(
                    f"  {'x' if shift.worse else '+'} {shift.name}: failed"
                    f" {shift.fails_a}/{shift.samples_a} -> {shift.fails_b}/{shift.samples_b} samples"
                )
                if shift.worse and shift.detail:
                    print(f"      {shift.detail}")
            if d.tool_diff:
                print("  tool call sequence:")
                for line in d.tool_diff:
                    print(f"    {line}")
            if d.output_diff:
                print("  output:")
                for line in d.output_diff:
                    print(f"    {line}")
            print()
        unchanged = len(diffs) - len(changed)
        print(f"{len(changed)} cases changed, {unchanged} unchanged")
        return 0
    finally:
        storage.close()


def _cmd_distill(args) -> int:
    with _input_errors():
        since_ns = parse_since(args.since) if args.since else None
    storage = _open_recorded(args.db)
    try:
        cases, scanned = distill_cases(
            storage,
            since_ns=since_ns,
            limit=args.limit,
            prompt_version=args.prompt_version,
        )
        if not cases:
            print(f"no distillable traces found (scanned {scanned} case traces)")
            return 1
        Path(args.out).write_text(render_cases_yaml(cases), encoding="utf-8")
        print(f"distilled {len(cases)} cases from {scanned} case traces -> {args.out}\n")
        for c in cases:
            tools = ", ".join(c.tools) if c.tools else "(no tool calls)"
            preview = c.input.replace("\n", " ")[:50]
            print(f"  {c.id}  tools: {tools}  input: {preview}")
        print("\ntool_called assertions are derived; add semantic assertions before gating.")
        return 0
    finally:
        storage.close()


def _cmd_history(args) -> int:
    storage = _open_recorded(args.db)
    try:
        runs = storage.list_runs()
        if not runs:
            print("no runs recorded")
            return 0
        for r in runs:
            print(
                f"{r['created_at']}  run={r['run_id']}  agent={r['agent']}"
                f"  passed={r['passed']}/{r['total']}"
            )
        return 0
    finally:
        storage.close()


def _cmd_trace(args) -> int:
    storage = _open_recorded(args.db)
    try:
        spans = storage.get_spans(args.trace_id)
        if not spans:
            print(f"no spans for trace {args.trace_id}")
            return 1
        depths = span_depths(spans)
        for s in spans:
            duration_ms = (s["end_time"] - s["start_time"]) / 1e6
            indent = "  " * depths[s["span_id"]]
            attrs = json.dumps(s["attributes"], ensure_ascii=False)
            print(f"{indent}{s['name']}  [{duration_ms:.1f}ms, {s['status']}]")
            if s["attributes"]:
                print(f"{indent}  {attrs}")
        return 0
    finally:
        storage.close()


def _cmd_serve(args) -> int:
    try:
        import uvicorn

        from . import web
    except ImportError as e:
        raise CLIError(f"the dashboard needs `pip install 'fisherman-agent-eval[web]'` ({e})") from e
    if not Path(args.db).is_file():
        raise CLIError(f"no eval database at {args.db!r}; record one with `fisherman run --db {args.db}`")
    os.environ[web.DB_ENV_VAR] = args.db
    uvicorn.run(web.app, host=args.host, port=args.port, log_level="warning" if args.quiet else "info")
    return 0


def _positive_int(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {n}")
    return n


def _positive_float(value: str) -> float:
    parsed = float(value)
    if not 0 < parsed < float("inf"):
        raise argparse.ArgumentTypeError("must be a positive number")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="fisherman",
        description="Regression evaluation harness for LLM agents",
    )
    parser.add_argument("--version", action="version", version=f"fisherman {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    init_p = sub.add_parser("init", help="add a starter suite and CI gate to the current project")
    init_p.add_argument(
        "--language",
        choices=["python", "js"],
        help="language of the agent (default: js if there is a package.json, else python)",
    )
    init_p.set_defaults(func=_cmd_init)

    run_p = sub.add_parser("run", help="run cases against an agent and evaluate assertions")
    run_p.add_argument("--cases", required=True, help="path to cases YAML file")
    _add_agent_args(run_p, "agent callable as module:attr", "the task as text")
    run_p.add_argument("--db", default="eval.db", help="SQLite trace DB path")
    run_p.add_argument("--samples", type=_positive_int, default=1, help="samples per case (pass^k)")
    run_p.add_argument(
        "--concurrency",
        type=_positive_int,
        default=1,
        help="parallel workers; bound it to your model plan's rate limit"
        " (429s are retried with backoff, but fewer workers = less throttling)",
    )
    run_p.add_argument(
        "--run-id",
        default=None,
        help="pin the run id (e.g. baseline/candidate in CI); re-running replaces old results",
    )
    _add_judge_args(run_p, required=False)
    run_p.set_defaults(func=_cmd_run)

    sim_p = sub.add_parser(
        "simulate", help="multi-turn rollout against persona-based simulated users"
    )
    sim_p.add_argument("--scenarios", required=True, help="path to scenarios YAML file")
    _add_agent_args(
        sim_p, "agent callable as module:attr; takes message history", "the messages as a JSON list"
    )
    sim_p.add_argument("--db", default="eval.db")
    sim_p.add_argument("--samples", type=_positive_int, default=1, help="rollouts per scenario (pass^k)")
    sim_p.add_argument(
        "--concurrency",
        type=_positive_int,
        default=1,
        help="parallel workers; bound it to your model plan's rate limit"
        " (429s are retried with backoff, but fewer workers = less throttling)",
    )
    sim_p.add_argument("--run-id", default=None)
    sim_p.add_argument(
        "--user-backend",
        choices=["stub", "litellm"],
        default="stub",
        help="stub = scripted personas only; litellm = LLM plays the user",
    )
    sim_p.add_argument("--user-model", default="gpt-4o-mini")
    _add_judge_args(sim_p, required=False)
    sim_p.set_defaults(func=_cmd_simulate)

    for eval_parser in (run_p, sim_p):
        eval_parser.add_argument(
            "--record-only",
            action="store_true",
            help="return success after recording results even if assertions fail; execution errors still fail",
        )

    diff_p = sub.add_parser("diff", help="trajectory diff between two runs")
    diff_p.add_argument("run_a", help="baseline run id")
    diff_p.add_argument("run_b", help="candidate run id")
    diff_p.add_argument("--db", default="eval.db")
    diff_p.set_defaults(func=_cmd_diff)

    cal_p = sub.add_parser("calibrate", help="measure judge agreement with human labels")
    cal_p.add_argument("--golden", required=True, help="path to golden set YAML file")
    cal_p.add_argument("--db", default="eval.db")
    cal_p.add_argument(
        "--concurrency",
        type=_positive_int,
        default=1,
        help="parallel judge calls; bound it to your model plan's rate limit",
    )
    _add_judge_args(cal_p, required=True)
    cal_p.set_defaults(func=_cmd_calibrate)

    cmp_p = sub.add_parser("compare", help="statistical comparison of two runs (gate logic)")
    cmp_p.add_argument("run_a", help="baseline run id")
    cmp_p.add_argument("run_b", help="candidate run id")
    cmp_p.add_argument(
        "--alpha",
        type=_alpha,
        default=DEFAULT_ALPHA,
        help="significance level, in (0, 1); default 0.05",
    )
    cmp_p.add_argument(
        "--format",
        choices=sorted(RENDERERS),
        default="text",
        help="output format; markdown suits $GITHUB_STEP_SUMMARY",
    )
    cmp_p.add_argument(
        "--require-power",
        action="store_true",
        help="exit 1 when too few cases pass at baseline for the gate to ever block",
    )
    cmp_p.add_argument("--db", default="eval.db")
    cmp_p.set_defaults(func=_cmd_compare)

    hist_p = sub.add_parser("history", help="list recorded runs")
    hist_p.add_argument("--db", default="eval.db")
    hist_p.set_defaults(func=_cmd_history)

    dist_p = sub.add_parser("distill", help="distill recorded traces into new regression cases")
    dist_p.add_argument("--out", default="cases_distilled.yaml", help="output cases YAML path")
    dist_p.add_argument("--db", default="eval.db")
    dist_p.add_argument("--limit", type=_positive_int, default=50, help="max cases to distill")
    dist_p.add_argument(
        "--since",
        default=None,
        help="only traces at/after this ISO date/datetime (UTC if naive)",
    )
    dist_p.add_argument(
        "--prompt-version",
        default=None,
        help="only traces containing this prompt.version hash",
    )
    dist_p.set_defaults(func=_cmd_distill)

    trace_p = sub.add_parser("trace", help="dump spans of one trace")
    trace_p.add_argument("trace_id")
    trace_p.add_argument("--db", default="eval.db")
    trace_p.set_defaults(func=_cmd_trace)

    serve_p = sub.add_parser("serve", help="open the read-only dashboard over a recorded database")
    serve_p.add_argument("--db", default="eval.db")
    serve_p.add_argument("--host", default="127.0.0.1", help="traces can hold private data; keep this local")
    serve_p.add_argument("--port", type=int, default=8000)
    serve_p.add_argument("--quiet", action="store_true", help="hide the access log")
    serve_p.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")

    args = build_parser().parse_args(argv)
    _load_dotenv()
    try:
        return args.func(args)
    except (CLIError, AgentCommandError) as e:
        print(f"fisherman: error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
