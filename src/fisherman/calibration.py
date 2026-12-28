from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import yaml

from .judge import Judge, JudgeVerdict
from .stats import calibration_metrics
from .storage import Storage


@dataclass
class GoldenItem:
    id: str
    input: str
    output: str
    rubric: str
    label: bool  # human label: does the output satisfy the rubric?
    note: str = ""


@dataclass
class CalibrationItem:
    item: GoldenItem
    verdict: JudgeVerdict

    @property
    def agree(self) -> bool:
        """An unusable reply agrees with nobody, even when the human said fail."""
        return self.verdict.valid and self.verdict.passed == self.item.label


@dataclass
class CalibrationReport:
    items: list[CalibrationItem]
    metrics: dict[str, float]

    @property
    def invalid(self) -> int:
        """Replies that held no usable verdict."""
        return sum(1 for r in self.items if not r.verdict.valid)


def load_golden(path: str | Path) -> list[GoldenItem]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"golden set {path} must be a non-empty YAML list")
    items = []
    for entry in raw:
        if not isinstance(entry, dict) or not {"id", "output", "rubric", "label"} <= entry.keys():
            raise ValueError(f"golden item needs id, output, rubric and label, got: {entry!r}")
        label = entry["label"]
        if label not in ("pass", "fail"):
            raise ValueError(f"golden item {entry.get('id')!r}: label must be 'pass' or 'fail'")
        items.append(
            GoldenItem(
                id=entry["id"],
                input=entry.get("input", ""),
                output=entry["output"],
                rubric=entry["rubric"],
                label=label == "pass",
                note=entry.get("note", ""),
            )
        )
    return items


# Below this many golden items, kappa is too noisy to justify gating on.
MIN_GOLDEN_ITEMS = 20


def run_calibration(
    items: list[GoldenItem], judge: Judge, concurrency: int = 1
) -> CalibrationReport:
    """Score a judge against human labels.

    Same threading model as run_cases: judge calls are IO-bound, so a golden
    set of any size would otherwise be one sequential round-trip per item.
    Results keep input order regardless of completion order.
    """
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")

    def _judge(item: GoldenItem) -> CalibrationItem:
        return CalibrationItem(item, judge.judge(item.input, item.output, item.rubric))

    if concurrency == 1 or len(items) < 2:
        results = [_judge(item) for item in items]
    else:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(_judge, items))

    metrics = calibration_metrics(
        [r.item.label for r in results],
        [r.item.label if r.agree else not r.item.label for r in results],
    )
    return CalibrationReport(items=results, metrics=metrics)


def store_calibration(
    storage: Storage, report: CalibrationReport, judge_name: str, golden_path: str
) -> int:
    return storage.record_calibration(
        judge=judge_name,
        golden_path=golden_path,
        metrics=report.metrics,
        details=[
            {
                "id": r.item.id,
                "label": r.item.label,
                "judge_pass": r.verdict.passed,
                "score": r.verdict.score,
                "rationale": r.verdict.rationale,
                "agree": r.agree,
            }
            for r in report.items
        ],
    )
