from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from .compare import per_case_pass_rate
from .storage import Storage


def tool_sequence(spans: list[dict]) -> list[str]:
    """Ordered tool call sequence of a trace — the 'how', not just the 'what'."""
    return [s["attributes"]["tool.name"] for s in spans if "tool.name" in s["attributes"]]


def span_depths(spans: list[dict]) -> dict[str, int]:
    """span_id -> nesting level, for indenting a trace.

    A span whose parent is not in the trace (a remote caller) counts as a root.
    """
    parents = {s["span_id"]: s["parent_span_id"] for s in spans}
    depths: dict[str, int] = {}
    for span_id in parents:
        chain, current = [span_id], parents[span_id]
        while current in parents and current not in chain:
            chain.append(current)
            current = parents[current]
        depths[span_id] = len(chain) - 1
    return depths


def failure_counts(rows: list[dict]) -> dict[str, tuple[int, str]]:
    """assertion name -> (samples that failed it, detail of the first failure)."""
    counts: dict[str, tuple[int, str]] = {}
    for row in rows:
        failed = {a["name"]: a["detail"] for a in reversed(row["assertions"]) if not a["passed"]}
        for name, detail in failed.items():
            n, first = counts.get(name, (0, detail))
            counts[name] = (n + 1, first)
    return counts


@dataclass
class AssertionShift:
    """An assertion that fails in a different number of samples than before."""

    name: str
    fails_a: int
    fails_b: int
    samples_a: int
    samples_b: int
    detail: str

    @property
    def worse(self) -> bool:
        return self.fails_b / self.samples_b > self.fails_a / self.samples_a


@dataclass
class CaseDiff:
    case_id: str
    pass_rate_a: float
    pass_rate_b: float
    tools_a: list[str] = field(default_factory=list)
    tools_b: list[str] = field(default_factory=list)
    tool_diff: list[str] = field(default_factory=list)
    output_diff: list[str] = field(default_factory=list)
    assertion_shifts: list[AssertionShift] = field(default_factory=list)
    # A sample to open for each run: the first failing one, else the first.
    trace_a: str = ""
    trace_b: str = ""

    @property
    def changed(self) -> bool:
        return bool(
            self.tool_diff
            or self.output_diff
            or self.assertion_shifts
            or self.pass_rate_a != self.pass_rate_b
        )


def _by_case(rows: list[dict]) -> dict[str, list[dict]]:
    """case_id -> its samples, in sample order."""
    out: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["case_id"], r["sample_idx"])):
        out.setdefault(r["case_id"], []).append(r)
    return out


def _assertion_shifts(rows_a: list[dict], rows_b: list[dict]) -> list[AssertionShift]:
    fails_a, fails_b = failure_counts(rows_a), failure_counts(rows_b)
    shifts = []
    for name in dict.fromkeys([*fails_b, *fails_a]):
        a, detail_a = fails_a.get(name, (0, ""))
        b, detail_b = fails_b.get(name, (0, ""))
        if a / len(rows_a) != b / len(rows_b):
            shifts.append(AssertionShift(name, a, b, len(rows_a), len(rows_b), detail_b or detail_a))
    return sorted(shifts, key=lambda s: not s.worse)


def example_trace(rows: list[dict]) -> str:
    return next((r["trace_id"] for r in rows if not r["passed"]), rows[0]["trace_id"])


def diff_runs(storage: Storage, run_a: str, run_b: str) -> list[CaseDiff]:
    """Per-case diff between two runs.

    Tool calls and output come from the first sample of each case; assertion
    failures are counted over every sample.
    """
    rows_a = storage.get_run_results(run_a)
    rows_b = storage.get_run_results(run_b)
    cases_a, cases_b = _by_case(rows_a), _by_case(rows_b)
    rates_a = per_case_pass_rate(rows_a)
    rates_b = per_case_pass_rate(rows_b)

    diffs: list[CaseDiff] = []
    for case_id in sorted(cases_a.keys() & cases_b.keys()):
        ra, rb = cases_a[case_id][0], cases_b[case_id][0]
        spans_a = storage.get_spans(ra["trace_id"])
        spans_b = storage.get_spans(rb["trace_id"])
        tools_a = tool_sequence(spans_a)
        tools_b = tool_sequence(spans_b)

        tool_diff = []
        if tools_a != tools_b:
            tool_diff = list(
                difflib.unified_diff(tools_a, tools_b, fromfile=run_a, tofile=run_b, lineterm="")
            )
        output_diff = []
        if ra["output"] != rb["output"]:
            output_diff = list(
                difflib.unified_diff(
                    ra["output"].splitlines(),
                    rb["output"].splitlines(),
                    fromfile=run_a,
                    tofile=run_b,
                    lineterm="",
                )
            )
        diffs.append(
            CaseDiff(
                case_id=case_id,
                pass_rate_a=rates_a[case_id],
                pass_rate_b=rates_b[case_id],
                tools_a=tools_a,
                tools_b=tools_b,
                tool_diff=tool_diff,
                output_diff=output_diff,
                assertion_shifts=_assertion_shifts(cases_a[case_id], cases_b[case_id]),
                trace_a=example_trace(cases_a[case_id]),
                trace_b=example_trace(cases_b[case_id]),
            )
        )
    return diffs
