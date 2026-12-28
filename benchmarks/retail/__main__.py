"""Run the stateful retail evaluation and export an auditable result bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from fisherman.assertions import AssertionResult, CaseContext
from fisherman.compare import compare_runs
from fisherman.runner import Case, run_cases
from fisherman.storage import Storage
from fisherman.tracing import UNPRICED_ATTR, init_tracing, prompt_version

from .agent import ACTIONS, BASELINE_POLICY, REVISED_POLICY, make_agent, refund_entry

HERE = Path(__file__).parent
SEED = 1729


@dataclass(frozen=True)
class ExpectedAction:
    action: str
    name = "expected_action"

    def check(self, ctx: CaseContext) -> AssertionResult:
        actual = next((s["attributes"].get("retail.action") for s in ctx.spans if s["parent_span_id"] is None), None)
        return AssertionResult(self.name, actual == self.action, f"expected {self.action}, observed {actual}")


@dataclass(frozen=True)
class ExpectedLedger:
    entries: list[dict]
    name = "refund_ledger"

    def check(self, ctx: CaseContext) -> AssertionResult:
        actual = json.loads((Path(ctx.env_dir) / "ledger.json").read_text(encoding="utf-8"))
        return AssertionResult(self.name, actual == self.entries, f"expected {self.entries!r}, observed {actual!r}")


def load_cases(dataset: dict, fixture: Path) -> list[Case]:
    fields = ("days_since_delivery", "amount_cents", "status", "returnable", "refunded")
    orders = {
        key: {"account_id": "acct-retail", **dict(zip(fields, values, strict=True))}
        for key, values in dataset["orders"].items()
    }
    (fixture / "orders.json").write_text(json.dumps(orders), encoding="utf-8")
    (fixture / "ledger.json").write_text("[]", encoding="utf-8")
    cases = []
    seen = set()
    for row in dataset["cases"]:
        case_id, order_id, action = row["id"], row["order"], row["expected"]
        if case_id in seen or action not in ACTIONS.values():
            raise ValueError(f"invalid or duplicate benchmark case {case_id!r}")
        seen.add(case_id)
        request = {
            "message": row["request"], "order_id": order_id, "account_id": row.get("account", "acct-retail"),
        }
        ledger = [refund_entry({"order_id": order_id, **orders[order_id]})] if action == "refund" else []
        cases.append(Case(case_id, json.dumps(request), [ExpectedAction(action), ExpectedLedger(ledger)], str(fixture)))
    return cases


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def export_trials(storage: Storage, run_id: str, out: Path) -> tuple[dict, dict | None]:
    trials = []
    failure = None
    for row in storage.get_run_results(run_id):
        spans = storage.get_spans(row["trace_id"])
        model = next((span["attributes"] for span in spans if span["name"] == "llm.retail_action"), {})
        trial = {key: row[key] for key in (
            "case_id", "sample_idx", "trace_id", "output", "passed", "duration_ms", "assertions",
        )}
        trial["seed"] = model.get("retail.seed")
        trial["prompt_tokens"] = model.get("gen_ai.usage.prompt_tokens", 0)
        trial["completion_tokens"] = model.get("gen_ai.usage.completion_tokens", 0)
        trial["estimated_cost_usd"] = None if UNPRICED_ATTR in model else row["cost_usd"]
        trials.append(trial)
        if failure is None and any(a["name"] == "refund_ledger" and not a["passed"] for a in row["assertions"]):
            failure = {"run_id": run_id, **trial, "spans": spans}

    with out.open("a", encoding="utf-8") as file:
        for trial in trials:
            file.write(json.dumps({"run_id": run_id, **trial}) + "\n")
    durations = sorted(t["duration_ms"] for t in trials)
    cases, all_passed = storage.run_totals(run_id)
    return {
        "trials": len(trials), "passed_trials": sum(t["passed"] for t in trials),
        "cases": cases, "all_samples_passed_cases": all_passed,
        "p50_ms": statistics.median(durations), "p95_ms": durations[math.ceil(len(durations) * 0.95) - 1],
        "prompt_tokens": sum(t["prompt_tokens"] for t in trials),
        "completion_tokens": sum(t["completion_tokens"] for t in trials),
    }, failure


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the database and results")
    parser.add_argument("--samples", type=int, default=3, help="trials per task and run")
    parser.add_argument("--endpoint", help="llama.cpp /completion URL for the pinned Qwen model; omit for offline mode")
    parser.add_argument("--model", type=Path, default=HERE / "model.json", help="pinned model description")
    parser.add_argument("--regression-id", default="tool-regression", help="run ID for the seeded tool failure")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be >= 1")
    if not args.regression_id or args.regression_id in {"baseline", "repeat", "prompt-revision"}:
        parser.error("--regression-id must be a distinct run ID")
    if args.out.exists():
        parser.error("--out must be a new directory")

    data_file = HERE / "tasks.yaml"
    data = data_file.read_bytes()
    dataset = yaml.safe_load(data)
    source = json.loads(args.model.read_text(encoding="utf-8"))
    mode = "qwen" if args.endpoint else "scripted"
    configs = {"baseline": (BASELINE_POLICY, SEED, False)}
    if args.endpoint:
        configs["repeat"] = (BASELINE_POLICY, SEED + 10_000, False)
    configs[args.regression_id] = (BASELINE_POLICY, SEED, True)
    if args.endpoint:
        configs["prompt-revision"] = (REVISED_POLICY, SEED, False)

    args.out.mkdir(parents=True)
    summary = {
        "started_utc": datetime.now(timezone.utc).isoformat(), "mode": mode, "samples_per_case": args.samples,
        "dataset_sha256": hashlib.sha256(data).hexdigest(), "python": platform.python_version(),
        "model": source["name"] if args.endpoint else None, "runs": {}, "comparisons": {},
    }
    if args.endpoint:
        summary["model_source"] = source

    with TemporaryDirectory(prefix="fisherman-retail-fixture-") as fixture:
        cases = load_cases(dataset, Path(fixture))
        storage = Storage(str(args.out / "retail.db"))
        try:
            tracer = init_tracing(storage, "fisherman-retail")
            for run_id, (policy, seed, broken_tool) in configs.items():
                print(f"Running {run_id} ({len(cases)} tasks × {args.samples} trials)", flush=True)
                agent = make_agent(args.endpoint, source["name"], policy, seed, broken_tool)
                result = run_cases(agent, cases, storage, tracer, run_id=run_id, samples=args.samples)
                storage.record_run(run_id, f"retail:{mode}", str(data_file.name), result.total, result.passed)
                metrics, failure = export_trials(storage, run_id, args.out / "trials.jsonl")
                summary["runs"][run_id] = {**metrics, "seed_start": seed, "prompt_hash": prompt_version(policy)}
                print(f"{run_id}: {metrics['passed_trials']}/{metrics['trials']} successful trials", flush=True)
                if run_id == args.regression_id and failure:
                    write_json(args.out / "failure.json", failure)
                if run_id != "baseline":
                    cmp = compare_runs(storage, "baseline", run_id)
                    summary["comparisons"][run_id] = {**asdict(cmp), "verdict": cmp.verdict, "exit_code": cmp.exit_code}
                    print(f"  {cmp.verdict}, p={cmp.p_value:.4g}", flush=True)
        finally:
            storage.close()
    write_json(args.out / "summary.json", summary)
    print(f"Results: {args.out / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
