from __future__ import annotations

import inspect
import logging
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import yaml

from .assertions import Assertion, AssertionResult, CaseContext, FileDiffMaxFiles, build_assertions
from .storage import Storage
from .tracing import cost_from_spans, has_cost_data, recorded_spans

logger = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")


@dataclass
class Case:
    id: str
    input: str
    assertions: list[Assertion]
    # Fixture directory copied to a fresh scratch dir per sample (coding-agent cases).
    env: str | None = None


@dataclass
class SampleReport:
    sample_idx: int
    passed: bool
    output: str
    results: list[AssertionResult]
    trace_id: str
    duration_ms: float
    cost_usd: float


@dataclass
class CaseReport:
    case: Case
    samples: list[SampleReport] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        if not self.samples:
            return 0.0
        return sum(1 for s in self.samples if s.passed) / len(self.samples)

    @property
    def passed(self) -> bool:
        """pass^k: a case counts as passed only if every sample passed."""
        return bool(self.samples) and all(s.passed for s in self.samples)

    @property
    def cost_usd(self) -> float:
        return sum(s.cost_usd for s in self.samples)

    @property
    def duration_ms(self) -> float:
        return sum(s.duration_ms for s in self.samples)


@dataclass
class RunSummary:
    run_id: str
    reports: list[CaseReport]
    samples_per_case: int = 1

    @property
    def total(self) -> int:
        return len(self.reports)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.reports if r.passed)

    @property
    def ok(self) -> bool:
        return self.passed == self.total

    @property
    def mean_pass_rate(self) -> float:
        if not self.reports:
            return 0.0
        return sum(r.pass_rate for r in self.reports) / len(self.reports)


def _validate_suite_ids(case_ids: list[str], source: str) -> None:
    if not case_ids:
        raise ValueError(f"{source} must contain at least one case")
    seen = set()
    for case_id in map(str, case_ids):
        if case_id in seen:
            raise ValueError(f"duplicate case ID {case_id!r} in {source}")
        seen.add(case_id)


def _entry_id(entry: Any, kind: str) -> str:
    if not isinstance(entry, dict) or entry.get("id") in (None, ""):
        raise ValueError(f"every {kind} must be a mapping with an `id`, got: {entry!r}")
    return str(entry["id"])


def _entry_assertions(entry: dict, label: str, judge, required: bool = True) -> list[Assertion]:
    """Build a suite entry's assertions, refusing an entry that checks nothing.

    A case without assertions passes whatever the agent does, and a misspelled
    `assertions:` key looks exactly like one.
    """
    try:
        assertions = build_assertions(entry.get("assertions"), judge=judge)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{label}: {e}") from e
    if required and not assertions:
        raise ValueError(
            f"{label} has no assertions, so it would pass whatever the agent does."
            f" Add at least one under `assertions:` (found keys: {', '.join(map(str, entry))})"
        )
    return assertions


def load_cases(path: str | Path, judge=None) -> list[Case]:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"cases file {path} must contain a YAML list, got {type(raw).__name__}")
    base = path.resolve().parent
    cases = []
    for entry in raw:
        case_id = _entry_id(entry, "case")
        if not isinstance(entry.get("input"), str):
            raise ValueError(f"case {case_id!r} needs a string `input`, got {entry.get('input')!r}")
        env = _resolve_env(base, entry["env"], case_id) if entry.get("env") else None
        assertions = _entry_assertions(entry, f"case {case_id!r}", judge)
        cases.append(Case(id=case_id, input=entry["input"], assertions=assertions, env=env))
    _validate_suite_ids([case.id for case in cases], str(path))
    return cases


def _resolve_env(base: Path, env: str, case_id: str) -> str:
    """Resolve a fixture path, refusing to leave the cases file's directory.

    An `env` of `../../.ssh` would otherwise be copied into the scratch
    workspace, where a `command_exit` assertion can read it — turning a cases
    file into a file-exfiltration primitive. Fixtures are meant to live beside
    the cases that use them, so containment costs nothing.
    """
    resolved = (base / env).resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError(
            f"case {case_id!r}: env fixture {env!r} resolves outside the cases"
            f" directory ({resolved}). Fixtures must live under {base}."
        )
    return str(resolved)


def _accepts_env(agent_fn: Callable) -> bool:
    """Coding agents declare `fn(task, env_dir)`; text agents declare `fn(task)`."""
    try:
        params = list(inspect.signature(agent_fn).parameters.values())
    except (TypeError, ValueError):
        return False
    if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
        return True
    positional = [
        p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    return len(positional) >= 2


def _prepare_env(case: Case) -> str | None:
    """Copy the case fixture into a fresh scratch dir; git-init it when a
    file_diff assertion needs a baseline. Caller must clean up the result."""
    if case.env is None:
        return None
    # Copy into the directory mkdtemp already created (0700, owned by us).
    # Deleting it first and letting copytree recreate it left a window in which
    # another user on a shared /tmp could plant a symlink at that path.
    env_dir = tempfile.mkdtemp(prefix=f"fisherman_{re.sub(r'[^A-Za-z0-9_-]', '_', case.id)[:60]}_")
    shutil.copytree(case.env, env_dir, dirs_exist_ok=True, symlinks=True)
    if any(isinstance(a, FileDiffMaxFiles) for a in case.assertions):
        # The user's own git config must not decide whether the baseline exists:
        # commit signing or a global hook would make this commit fail.
        git = ["git", "-c", "user.email=fisherman@local", "-c", "user.name=fisherman",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath="]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "fixture baseline", "--allow-empty"]):
            subprocess.run(
                git + args, cwd=env_dir, capture_output=True
            )  # best-effort; the assertion reports a missing repo
        # Python bytecode caches are a side effect of running checks, not an edit
        exclude = Path(env_dir) / ".git" / "info" / "exclude"
        if exclude.exists():
            exclude.write_text(exclude.read_text() + "\n__pycache__/\n", encoding="utf-8")
    return env_dir


def _baseline_commit(env_dir: str | None) -> str | None:
    """The fixture commit made by _prepare_env, or None when there is none."""
    if env_dir is None or not (Path(env_dir) / ".git").exists():
        return None
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=env_dir, capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def _map_samples(worker: Callable[[T], R], tasks: list[T], concurrency: int) -> list[R]:
    """Run samples in order or on a thread pool; results always follow task order.

    The workload is IO-bound (LLM calls), so threads are enough. Storage and the
    OTel exporter are lock-guarded and span context is per-thread, so each
    worker gets its own trace root. An error cancels the samples that have not
    started, rather than spending quota on a run that is already lost.
    """
    if concurrency == 1:
        return [worker(task) for task in tasks]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(worker, tasks))


def _normalize_agent_result(result: Any) -> tuple[str, int]:
    """Agent may return a plain string or a mapping with 'output' and optional 'turns'."""
    if isinstance(result, str):
        return result, 1
    if isinstance(result, dict) and "output" in result:
        return str(result["output"]), int(result.get("turns", 1))
    raise TypeError(
        "agent callable must return a string or a dict with an 'output' key, "
        f"got {type(result).__name__}"
    )


def _run_sample(
    agent_fn: Callable,
    case: Case,
    storage: Storage,
    tracer,
    run_id: str,
    sample_idx: int,
    accepts_env: bool = False,
) -> SampleReport:
    env_dir = _prepare_env(case)
    env_baseline = _baseline_commit(env_dir)
    try:
        t0 = time.perf_counter()
        with tracer.start_as_current_span(f"case.{case.id}") as span:
            span.set_attribute("case.id", case.id)
            span.set_attribute("case.sample_idx", sample_idx)
            span.set_attribute("case.input", case.input)
            try:
                result = agent_fn(case.input, env_dir) if accepts_env else agent_fn(case.input)
            except Exception:
                logger.error("agent raised on case %r, sample %d; aborting the run", case.id, sample_idx)
                raise
            output, turns = _normalize_agent_result(result)
            span.set_attribute("case.output", output)
            trace_id = f"{span.get_span_context().trace_id:032x}"
        duration_ms = (time.perf_counter() - t0) * 1000

        # root span ended -> all spans of this trace are exported to storage
        spans = recorded_spans(storage, trace_id)
        cost_usd, unpriced = cost_from_spans(spans)

        ctx = CaseContext(
            case_id=case.id,
            input=case.input,
            output=output,
            turns=turns,
            spans=spans,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
            env_dir=env_dir,
            env_baseline=env_baseline,
            unpriced_models=unpriced,
            cost_recorded=has_cost_data(spans),
        )
        results = [a.check(ctx) for a in case.assertions]
        passed = all(r.passed for r in results)

        storage.record_case_result(
            run_id=run_id,
            case_id=case.id,
            sample_idx=sample_idx,
            passed=passed,
            output=output,
            assertions=[{"name": r.name, "passed": r.passed, "detail": r.detail} for r in results],
            trace_id=trace_id,
            duration_ms=duration_ms,
            cost_usd=cost_usd,
        )
        return SampleReport(
            sample_idx=sample_idx,
            passed=passed,
            output=output,
            results=results,
            trace_id=trace_id,
            duration_ms=duration_ms,
            cost_usd=cost_usd,
        )
    finally:
        if env_dir is not None:
            shutil.rmtree(env_dir, ignore_errors=True)


def run_cases(
    agent_fn: Callable,
    cases: list[Case],
    storage: Storage,
    tracer,
    run_id: str | None = None,
    samples: int = 1,
    concurrency: int = 1,
) -> RunSummary:
    if samples < 1:
        raise ValueError("samples must be >= 1")
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")
    accepts_env = _accepts_env(agent_fn)
    if not accepts_env and any(c.env for c in cases):
        raise TypeError(
            "cases declare an env fixture but the agent callable takes only one argument; "
            "coding agents must accept (task: str, env_dir: str)"
        )
    run_id = run_id or uuid.uuid4().hex[:8]
    reports = [CaseReport(case=c) for c in cases]

    tasks = [(report, sample_idx) for report in reports for sample_idx in range(samples)]

    def worker(task: tuple[CaseReport, int]) -> SampleReport:
        report, sample_idx = task
        return _run_sample(agent_fn, report.case, storage, tracer, run_id, sample_idx, accepts_env)

    for (report, _), sample in zip(tasks, _map_samples(worker, tasks, concurrency), strict=True):
        report.samples.append(sample)

    return RunSummary(run_id=run_id, reports=reports, samples_per_case=samples)
