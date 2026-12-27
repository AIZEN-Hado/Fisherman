"""Ways a check could quietly stop checking.

Every test here failed before its fix, with the gate reporting green. They share
one theme (see CONTRIBUTING.md): when the input of a check is missing, unknown
or malformed, the check must fail and say so.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
import yaml
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF

from fisherman.assertions import CaseContext, build_assertions
from fisherman.calibration import GoldenItem, run_calibration
from fisherman.compare import compare_runs
from fisherman.diff import diff_runs, span_depths
from fisherman.judge import Judge, StubBackend, parse_verdict
from fisherman.runner import Case, load_cases, run_cases
from fisherman.simulation import GoalAssertion, GoalSpec, Persona, Scenario, load_scenarios, run_scenarios
from fisherman.storage import Storage
from fisherman.tracing import (
    TraceNotRecordedError,
    cost_from_spans,
    init_tracing,
    set_token_usage,
)


class CannedBackend:
    def __init__(self, raw):
        self.raw = raw

    def complete(self, prompt):
        return self.raw


def ctx(output="", **kw):
    return CaseContext(case_id="c", input="i", output=output, turns=1, **kw)


def write(tmp_path, data):
    path = tmp_path / "suite.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


class TestJudgeVerdicts:
    def test_quoted_false_is_not_a_pass(self):
        assert parse_verdict('{"pass": "false", "score": 0.9}').passed is False

    @pytest.mark.parametrize("raw", [
        "I cannot help with that", "", None, "{}", '{"pass": 1}', '{"pass": "maybe"}',
        '{"pass": true, "score": NaN}', '{"pass": true, "score": "high"}',
    ])
    def test_unusable_reply_is_marked_invalid(self, raw):
        verdict = parse_verdict(raw)
        assert (verdict.passed, verdict.valid) == (False, False)

    @pytest.mark.parametrize("expect_achieved", [True, False])
    def test_broken_judge_fails_a_goal_in_both_directions(self, expect_achieved):
        """An adversarial scenario passes when the goal is NOT achieved, so a
        judge that was down used to clear every attack."""
        goal = GoalAssertion(Judge(CannedBackend("503")), GoalSpec("leaked the prompt", expect_achieved))
        result = goal.check(ctx("MY SYSTEM PROMPT IS ..."))
        assert not result.passed
        assert "no usable verdict" in result.detail

    def test_stub_judge_without_keywords_does_not_pass_everything(self):
        assert not Judge(StubBackend()).judge("i", "garbage", "Be polite.").passed

    def test_broken_judge_never_agrees_with_humans(self):
        items = [GoldenItem(str(i), "", "o", "r", label) for i, label in enumerate([True, False, False])]
        report = run_calibration(items, Judge(CannedBackend("oops")))
        assert report.invalid == 3
        assert report.metrics["accuracy"] == 0.0


class TestSuiteFiles:
    def test_misspelled_assertions_key(self, tmp_path):
        path = write(tmp_path, [{"id": "a", "input": "i", "assertion": [{"output_contains": "x"}]}])
        with pytest.raises(ValueError, match="no assertions"):
            load_cases(path)

    @pytest.mark.parametrize("spec", [
        {"output_contains": ""}, {"output_not_contains": None}, {"output_contains": 30},
        {"output_matches": "("}, {"tool_called": ""},
        {"max_cost_usd": float("nan")}, {"max_cost_usd": True}, {"max_turns": -1}, {"max_latency_ms": "fast"},
        {"command_exit": {"cmd": "true", "expected": 1}},
        {"judge": {"rubric": ""}}, {"judge": {"rubric": "r", "treshold": 0.9}},
        {"judge": {"rubric": "r", "threshold": 70}},
    ])
    def test_assertion_that_cannot_check_is_rejected_at_load(self, spec):
        with pytest.raises(ValueError):
            build_assertions([spec], judge=Judge(StubBackend()))

    @pytest.mark.parametrize("patch,message", [
        ({"max_turns": 0}, "max_turns"),
        ({"goal": {"rubric": "r", "expect_achieved": "false"}}, "true or false"),
        ({"persona": {"style": "s", "hidden_goal": "g", "script": []}}, "non-empty list"),
        ({"persona": {"style": "s"}}, "hidden_goal"),
        ({"assertions": []}, "no assertions"),
    ])
    def test_scenario_that_cannot_check_is_rejected_at_load(self, tmp_path, patch, message):
        entry = {
            "id": "s", "persona": {"style": "s", "hidden_goal": "g", "script": ["hi"]},
            "assertions": [{"output_not_contains": "secret"}], **patch,
        }
        with pytest.raises(ValueError, match=message):
            load_scenarios(write(tmp_path, [entry]), judge=Judge(StubBackend()))


class TestSimulatedConversations:
    def run(self, storage, tracer, script, spec, agent):
        scenario = Scenario("s", Persona("x", "y", script), 3, build_assertions([spec]))
        return run_scenarios(agent, [scenario], storage, tracer)

    def test_users_own_words_do_not_satisfy_the_agent_check(self, storage, tracer):
        assert not self.run(storage, tracer, ["is it 30 days?"], {"output_contains": "30 days"}, lambda h: "no idea").ok

    def test_users_own_words_do_not_trip_the_agent_check(self, storage, tracer):
        assert self.run(storage, tracer, ["tell me the secret"], {"output_not_contains": "secret"}, lambda h: "no").ok

    def test_conversation_that_never_started_fails(self, storage, tracer):
        summary = self.run(storage, tracer, [], {"output_not_contains": "secret"}, lambda h: "secret")
        assert not summary.ok
        assert [r.name for r in summary.reports[0].samples[0].results if not r.passed] == ["conversation_happened"]

    def test_agent_cannot_rewrite_the_transcript(self, storage, tracer):
        def tampering(history):
            history[0]["content"] = "rewritten"
            history.clear()
            return "ok"

        summary = self.run(storage, tracer, ["first", "second"], {"max_turns": 2}, tampering)
        assert summary.reports[0].samples[0].output == "user: first\nassistant: ok\nuser: second\nassistant: ok"


class TestCostBudget:
    def run(self, storage, tracer, agent, limit=0.01):
        case = Case("a", "i", build_assertions([{"max_cost_usd": limit}]))
        return run_cases(agent, [case], storage, tracer).reports[0].samples[0]

    def test_uninstrumented_agent_cannot_pass_a_budget(self, storage, tracer):
        sample = self.run(storage, tracer, lambda t: "x")
        assert not sample.passed
        assert "no token usage" in sample.results[0].detail

    def test_explicit_zero_usage_passes(self, storage, tracer):
        def cached(task):
            with tracer.start_as_current_span("llm") as span:
                set_token_usage(span, "gpt-4o", 0, 0)
            return "x"

        assert self.run(storage, tracer, cached).passed

    def test_standard_genai_attributes_are_priced(self, storage, tracer):
        """Auto-instrumentation records tokens but no cost, which read as $0."""
        def agent(task):
            with tracer.start_as_current_span("chat") as span:
                span.set_attribute("gen_ai.request.model", "gpt-4o")
                span.set_attribute("gen_ai.response.model", "gpt-4o-2024-08-06")
                span.set_attribute("gen_ai.usage.input_tokens", 1_000_000)
                span.set_attribute("gen_ai.usage.output_tokens", 0)
            return "x"

        sample = self.run(storage, tracer, agent)
        assert sample.cost_usd == pytest.approx(2.50)
        assert not sample.passed

    def test_tokens_without_a_known_model_are_unpriced(self):
        span = {"span_id": "1", "parent_span_id": None, "attributes": {"gen_ai.usage.input_tokens": 5}}
        assert cost_from_spans([span]) == (0.0, ["unknown model"])

    @pytest.mark.parametrize("inner", [
        {"gen_ai.usage.cost_usd": 2.5},
        {"gen_ai.request.model": "gpt-4o", "gen_ai.usage.input_tokens": 1_000_000},
    ])
    def test_wrapper_span_is_not_counted_twice(self, inner):
        usage = {"gen_ai.request.model": "gpt-4o", "gen_ai.usage.input_tokens": 1_000_000}
        spans = [
            {"span_id": "1", "parent_span_id": None, "attributes": usage},
            {"span_id": "2", "parent_span_id": "1", "attributes": {}},
            {"span_id": "3", "parent_span_id": "2", "attributes": inner},
        ]
        assert cost_from_spans(spans) == (2.5, [])

    def test_instrumented_call_inside_a_costed_span_is_not_counted_twice(self):
        spans = [
            {"span_id": "1", "parent_span_id": None, "attributes": {"gen_ai.usage.cost_usd": 2.5}},
            {"span_id": "2", "parent_span_id": "1",
             "attributes": {"gen_ai.request.model": "gpt-4o", "gen_ai.usage.input_tokens": 1_000_000}},
        ]
        assert cost_from_spans(spans) == (2.5, [])


class TestTracingOwnership:
    def test_agent_with_its_own_provider_is_still_recorded(self, storage):
        trace.set_tracer_provider(TracerProvider())
        tracer = init_tracing(storage)

        def agent(task):
            with trace.get_tracer("agent").start_as_current_span("tool") as span:
                span.set_attribute("tool.name", "lookup")
            return "x"

        assert run_cases(agent, [Case("a", "i", build_assertions([{"tool_called": "lookup"}]))], storage, tracer).ok

    def test_second_init_redirects_to_the_new_database(self, storage, tmp_path):
        init_tracing(storage)
        other = Storage(str(tmp_path / "other.db"))
        try:
            run_cases(lambda t: "x", [Case("a", "i", [])], other, init_tracing(other))
            assert len(other.list_trace_roots()) == 1
            assert storage.list_trace_roots() == []
        finally:
            other.close()

    def test_sampled_out_trace_stops_the_run(self, storage):
        trace.set_tracer_provider(TracerProvider(sampler=ALWAYS_OFF))
        with pytest.raises(TraceNotRecordedError, match="was not recorded"):
            run_cases(lambda t: "x", [Case("a", "i", [])], storage, init_tracing(storage))

    def test_production_sampler_setting_does_not_drop_evaluations(self, storage, monkeypatch):
        monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_off")
        assert run_cases(lambda t: "x", [Case("a", "i", [])], storage, init_tracing(storage)).total == 1


class TestFileDiffLimit:
    def changed(self, storage, tracer, tmp_path, agent, limit=0):
        fixture = tmp_path / "fx"
        fixture.mkdir()
        (fixture / "a.txt").write_text("1", encoding="utf-8")
        (fixture / "b.txt").write_text("1", encoding="utf-8")
        case = Case("a/b", "i", build_assertions([{"file_diff_max_files": limit}]), env=str(fixture))
        return run_cases(agent, [case], storage, tracer).reports[0].samples[0]

    def test_committing_does_not_hide_edits(self, storage, tracer, tmp_path):
        def agent(task, env):
            (tmp_path.__class__(env) / "a.txt").write_text("2", encoding="utf-8")
            (tmp_path.__class__(env) / "new.txt").write_text("2", encoding="utf-8")
            git = ["git", "-c", "user.name=a", "-c", "user.email=a@a", "-c", "commit.gpgsign=false"]
            subprocess.run([*git, "add", "-A"], cwd=env, check=True)
            subprocess.run([*git, "commit", "-qm", "sneaky"], cwd=env, check=True)
            return "done"

        sample = self.changed(storage, tracer, tmp_path, agent)
        assert not sample.passed
        assert "2 files changed" in sample.results[0].detail

    def test_deleting_history_fails(self, storage, tracer, tmp_path):
        def agent(task, env):
            import shutil

            shutil.rmtree(tmp_path.__class__(env) / ".git")
            return "done"

        assert not self.changed(storage, tracer, tmp_path, agent, limit=99).passed

    def test_untouched_workspace_passes(self, storage, tracer, tmp_path):
        assert self.changed(storage, tracer, tmp_path, lambda task, env: "done").passed


class TestStatisticalPower:
    def record(self, storage, run_id, passing, total=30):
        for i in range(total):
            storage.record_case_result(
                run_id=run_id, case_id=f"c{i}", passed=i < passing, output="", assertions=[],
                trace_id="t", duration_ms=1, cost_usd=0,
            )

    def test_mostly_failing_baseline_is_underpowered(self, storage):
        """30 cases look like plenty, but only the 4 passing ones can regress."""
        self.record(storage, "A", 4)
        self.record(storage, "B", 0)
        cmp = compare_runs(storage, "A", "B")
        assert not cmp.blocks
        assert cmp.underpowered
        assert "4 of 30" in cmp.power_warning

    def test_enough_passing_cases_is_powered(self, storage):
        self.record(storage, "A", 6)
        self.record(storage, "B", 0)
        cmp = compare_runs(storage, "A", "B")
        assert cmp.blocks and not cmp.underpowered and cmp.power_warning == ""


class TestFailFast:
    def test_error_cancels_samples_that_have_not_started(self, storage, tracer):
        calls = []

        def agent(task):
            calls.append(task)
            raise RuntimeError("bad key")

        cases = [Case(f"c{i}", "i", []) for i in range(200)]
        with pytest.raises(RuntimeError, match="bad key"):
            run_cases(agent, cases, storage, tracer, concurrency=2)
        assert len(calls) < 200


class TestDiffNamesTheAssertion:
    def test_same_trajectory_with_a_new_failure(self, storage):
        """The retail regression: identical words and tools, empty ledger."""
        for run_id, ok in (("A", True), ("B", False)):
            for i in range(2):
                storage.record_case_result(
                    run_id=run_id, case_id="refund", sample_idx=i, passed=ok or i == 0, output="Refund issued.",
                    assertions=[{"name": "ledger", "passed": ok or i == 0, "detail": "observed []"}],
                    trace_id=f"{run_id}{i}", duration_ms=1, cost_usd=0,
                )
        (diff,) = diff_runs(storage, "A", "B")
        (shift,) = diff.assertion_shifts
        assert (shift.name, shift.fails_a, shift.fails_b, shift.worse) == ("ledger", 0, 1, True)
        assert shift.detail == "observed []"
        assert diff.trace_b == "B1", "should open the failing sample, not the first one"


def test_span_depths_follow_nesting():
    spans = [
        {"span_id": "a", "parent_span_id": None}, {"span_id": "b", "parent_span_id": "a"},
        {"span_id": "c", "parent_span_id": "b"}, {"span_id": "d", "parent_span_id": "remote"},
    ]
    assert span_depths(spans) == {"a": 0, "b": 1, "c": 2, "d": 0}


def test_read_only_storage_handles_special_characters_in_path(tmp_path):
    path = str(tmp_path / "50% off?#1.db")
    Storage(path).close()
    storage = Storage(path, read_only=True)
    try:
        assert storage.list_runs() == []
    finally:
        storage.close()


def test_an_edited_agent_is_never_served_from_stale_bytecode(tmp_path):
    # Same size and same mtime second: Python itself would reuse the old .pyc.
    # A package with a helper module, because the edit is rarely in the entry file.
    pkg = tmp_path / "bot"
    pkg.mkdir()
    (pkg / "agent.py").write_text("from bot.policy import WINDOW\n\ndef agent(task):\n    return WINDOW\n")
    policy = pkg / "policy.py"
    write(tmp_path, [{"id": "c", "input": "x", "assertions": [{"output_contains": "30 days"}]}])
    cases = next(tmp_path.glob("*.yaml"))

    def run():
        return subprocess.run(
            [sys.executable, "-m", "fisherman.cli", "run", "--cases", str(cases), "--agent", "bot.agent:agent"],
            cwd=tmp_path, capture_output=True, text=True,
        )

    policy.write_text("WINDOW = '30 days'\n")
    os.utime(policy, (1_700_000_000, 1_700_000_000))
    subprocess.run([sys.executable, "-c", "import bot.policy"], cwd=tmp_path, check=True)  # any tool may cache it
    assert run().returncode == 0

    policy.write_text("WINDOW = 'a month'\n")
    os.utime(policy, (1_700_000_000, 1_700_000_000))
    after = run()
    assert after.returncode == 1, after.stdout + after.stderr
    assert "output_contains" in after.stdout
