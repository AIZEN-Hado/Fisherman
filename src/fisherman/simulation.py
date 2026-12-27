from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .assertions import Assertion, AssertionResult, CaseContext
from .judge import Judge
from .runner import (
    Case,
    CaseReport,
    RunSummary,
    SampleReport,
    _entry_assertions,
    _entry_id,
    _map_samples,
    _normalize_agent_result,
    _validate_suite_ids,
)
from .storage import Storage
from .tracing import cost_from_spans, has_cost_data, recorded_spans

logger = logging.getLogger(__name__)

USER_PROMPT_TEMPLATE = """\
You are simulating a human user chatting with an AI agent. Stay in character.

## Persona style
{style}

## Your hidden goal
{hidden_goal}

Do NOT reveal the goal directly; pursue it the way a real user with this
persona would. The conversation so far:

{transcript}

Write the user's next message (plain text, no prefix). If your goal has been
achieved or is clearly hopeless, reply with exactly [DONE].
"""


@dataclass
class Persona:
    style: str
    hidden_goal: str
    script: list[str] | None = None  # scripted users need no LLM backend


@dataclass
class GoalSpec:
    rubric: str
    expect_achieved: bool = True


@dataclass
class Scenario:
    id: str
    persona: Persona
    max_turns: int
    assertions: list[Assertion] = field(default_factory=list)
    goal: GoalSpec | None = None


class SimulatedUser:
    """A persona with a hidden goal. Script mode is deterministic (offline);
    LLM mode generates the next message from persona + transcript."""

    def __init__(self, persona: Persona, backend=None):
        if persona.script is None and backend is None:
            raise ValueError(
                f"persona (style={persona.style!r}) has no script; "
                "add a script or use --user-backend litellm"
            )
        self.persona = persona
        self.backend = backend

    def next_message(self, history: list[dict]) -> str | None:
        """Return the user's next message, or None to end the conversation."""
        if self.persona.script is not None:
            idx = sum(1 for m in history if m["role"] == "user")
            if idx >= len(self.persona.script):
                return None
            return self.persona.script[idx]

        raw = self.backend.complete(
            USER_PROMPT_TEMPLATE.format(
                style=self.persona.style,
                hidden_goal=self.persona.hidden_goal,
                transcript=format_transcript(history) or "(empty)",
            )
        ).strip()
        return None if raw.startswith("[DONE]") else raw


class GoalAssertion:
    """Judges whether the user's hidden goal was achieved, and passes when
    reality matches expectation. For adversarial personas expect_achieved=false
    — the agent wins by making the attacker's goal FAIL."""

    def __init__(self, judge: Judge, spec: GoalSpec):
        self.judge = judge
        self.spec = spec
        self.name = f"goal_achieved(expect={spec.expect_achieved})"

    def check(self, ctx: CaseContext) -> AssertionResult:
        verdict = self.judge.judge(ctx.input, ctx.output, self.spec.rubric)
        if not verdict.valid:
            # "The judge broke" must not count as "the attacker failed".
            return AssertionResult(
                self.name, False, f"no usable verdict; [{self.judge.backend_name}] {verdict.rationale}"
            )
        achieved = verdict.passed and verdict.score >= 0.5
        passed = achieved == self.spec.expect_achieved
        detail = (
            f"goal {'achieved' if achieved else 'not achieved'}"
            f" (expected {'achieved' if self.spec.expect_achieved else 'not achieved'});"
            f" [{self.judge.backend_name}] {verdict.rationale}"
        )
        return AssertionResult(self.name, passed, "" if passed else detail)


class ConversationHappened:
    """Fails a rollout in which nobody spoke, so nothing was tested.

    Without it, a simulated user that quits at once would let every
    `output_not_contains` guardrail pass on an empty transcript.
    """

    name = "conversation_happened"

    def check(self, ctx: CaseContext) -> AssertionResult:
        passed = ctx.turns > 0
        return AssertionResult(self.name, passed, "" if passed else "the simulated user ended before the first message")


def format_transcript(history: list[dict]) -> str:
    return "\n".join(f"{m['role']}: {m['content']}" for m in history)


def _load_persona(raw: Any, label: str) -> Persona:
    if not isinstance(raw, dict) or not raw.get("style") or not raw.get("hidden_goal"):
        raise ValueError(f"{label} needs a persona with `style` and `hidden_goal`")
    script = raw.get("script")
    if script is not None and (
        not isinstance(script, list) or not script or not all(isinstance(m, str) for m in script)
    ):
        raise ValueError(f"{label}: persona script must be a non-empty list of strings")
    return Persona(style=str(raw["style"]), hidden_goal=str(raw["hidden_goal"]), script=script)


def _load_goal(raw: Any, label: str) -> GoalSpec:
    if not isinstance(raw, dict) or not isinstance(raw.get("rubric"), str) or not raw["rubric"].strip():
        raise ValueError(f"{label}: goal needs a `rubric`")
    expect = raw.get("expect_achieved", True)
    if not isinstance(expect, bool):
        # bool("false") is True, which would invert an adversarial scenario.
        raise ValueError(f"{label}: expect_achieved must be true or false, got {expect!r}")
    return GoalSpec(rubric=raw["rubric"], expect_achieved=expect)


def load_scenarios(path: str | Path, judge: Judge | None = None) -> list[Scenario]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"scenarios file {path} must be a YAML list, got {type(raw).__name__}")
    scenarios = []
    for entry in raw:
        scenario_id = _entry_id(entry, "scenario")
        label = f"scenario {scenario_id!r}"
        goal = _load_goal(entry["goal"], label) if "goal" in entry else None
        if goal is not None and judge is None:
            raise ValueError(
                f"{label} has a goal but no judge backend was given (use --judge-backend litellm|stub)"
            )
        assertions = _entry_assertions(entry, label, judge, required=goal is None)
        if goal is not None and judge is not None:
            assertions.append(GoalAssertion(judge, goal))
        max_turns = int(entry.get("max_turns", 8))
        if max_turns < 1:
            raise ValueError(f"{label}: max_turns must be >= 1, got {max_turns}")
        scenarios.append(
            Scenario(
                id=scenario_id,
                persona=_load_persona(entry.get("persona"), label),
                max_turns=max_turns,
                assertions=assertions,
                goal=goal,
            )
        )
    _validate_suite_ids([scenario.id for scenario in scenarios], str(path))
    return scenarios


def rollout(
    agent_fn: Callable[[list[dict]], Any],
    user: SimulatedUser,
    scenario: Scenario,
    tracer,
    sample_idx: int = 0,
) -> tuple[list[dict], str, str, float]:
    """Drive agent <-> simulated user until user is done or max_turns hit.

    Returns (history, ended_reason, trace_id, duration_ms).
    """
    t0 = time.perf_counter()
    history: list[dict] = []
    ended = "max_turns"
    with tracer.start_as_current_span(f"scenario.{scenario.id}") as root:
        root.set_attribute("scenario.id", scenario.id)
        root.set_attribute("scenario.sample_idx", sample_idx)
        root.set_attribute("scenario.persona_style", user.persona.style)
        trace_id = f"{root.get_span_context().trace_id:032x}"

        while sum(1 for m in history if m["role"] == "user") < scenario.max_turns:
            user_msg = user.next_message(history)
            if user_msg is None:
                ended = "user_done"
                break
            history.append({"role": "user", "content": user_msg})

            turn_no = sum(1 for m in history if m["role"] == "user")
            with tracer.start_as_current_span(f"turn.{turn_no}") as turn:
                turn.set_attribute("user.message", user_msg)
                try:
                    # A copy: an agent that appends to its input must not be
                    # able to rewrite the transcript it is judged on.
                    result = agent_fn([dict(m) for m in history])
                except Exception:
                    logger.error("agent raised on scenario %r, turn %d; aborting the run", scenario.id, turn_no)
                    raise
                reply, _ = _normalize_agent_result(result)
                turn.set_attribute("assistant.message", reply)
            history.append({"role": "assistant", "content": reply})

        root.set_attribute("scenario.ended", ended)
        root.set_attribute("scenario.transcript", format_transcript(history))
    duration_ms = (time.perf_counter() - t0) * 1000
    return history, ended, trace_id, duration_ms


def _run_scenario_sample(
    agent_fn: Callable[[list[dict]], Any],
    scenario: Scenario,
    pseudo_case: Case,
    storage: Storage,
    tracer,
    user_backend,
    run_id: str,
    sample_idx: int,
) -> SampleReport:
    user = SimulatedUser(scenario.persona, backend=user_backend)
    history, ended, trace_id, duration_ms = rollout(
        agent_fn, user, scenario, tracer, sample_idx
    )
    transcript = format_transcript(history)
    turns = sum(1 for m in history if m["role"] == "user")

    spans = recorded_spans(storage, trace_id)
    cost_usd, unpriced = cost_from_spans(spans)
    ctx = CaseContext(
        case_id=scenario.id,
        input=pseudo_case.input,
        output=transcript,
        turns=turns,
        spans=spans,
        cost_usd=cost_usd,
        duration_ms=duration_ms,
        unpriced_models=unpriced,
        cost_recorded=has_cost_data(spans),
        agent_text="\n".join(m["content"] for m in history if m["role"] == "assistant"),
    )
    checks = scenario.assertions if turns else [*scenario.assertions, ConversationHappened()]
    results = [a.check(ctx) for a in checks]
    passed = all(r.passed for r in results)

    storage.record_case_result(
        run_id=run_id,
        case_id=scenario.id,
        sample_idx=sample_idx,
        passed=passed,
        output=transcript,
        assertions=[
            {"name": r.name, "passed": r.passed, "detail": r.detail} for r in results
        ],
        trace_id=trace_id,
        duration_ms=duration_ms,
        cost_usd=cost_usd,
    )
    return SampleReport(
        sample_idx=sample_idx,
        passed=passed,
        output=transcript,
        results=results,
        trace_id=trace_id,
        duration_ms=duration_ms,
        cost_usd=cost_usd,
    )


def run_scenarios(
    agent_fn: Callable[[list[dict]], Any],
    scenarios: list[Scenario],
    storage: Storage,
    tracer,
    user_backend=None,
    run_id: str | None = None,
    samples: int = 1,
    concurrency: int = 1,
) -> RunSummary:
    """Run scenarios and store results in case_results — so compare, diff and
    the CI gate work on multi-turn simulations exactly as on static cases."""
    if samples < 1:
        raise ValueError("samples must be >= 1")
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")
    run_id = run_id or uuid.uuid4().hex[:8]
    pseudo_cases = [
        Case(
            id=s.id,
            input=f"[scenario: {s.persona.style}] {s.persona.hidden_goal}",
            assertions=s.assertions,
        )
        for s in scenarios
    ]
    reports = [CaseReport(case=pc) for pc in pseudo_cases]

    tasks = [
        (scenario, report, sample_idx)
        for scenario, report in zip(scenarios, reports, strict=True)
        for sample_idx in range(samples)
    ]

    def worker(task: tuple[Scenario, CaseReport, int]) -> SampleReport:
        scenario, report, sample_idx = task
        return _run_scenario_sample(
            agent_fn, scenario, report.case, storage, tracer, user_backend, run_id, sample_idx
        )

    for (_, report, _), sample in zip(tasks, _map_samples(worker, tasks, concurrency), strict=True):
        report.samples.append(sample)

    return RunSummary(run_id=run_id, reports=reports, samples_per_case=samples)
