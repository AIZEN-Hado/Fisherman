import json
import subprocess
import sys
from pathlib import Path


def test_offline_benchmark_blocks_a_refund_that_was_never_written(tmp_path):
    output = tmp_path / "retail"
    subprocess.run(
        [sys.executable, "-m", "benchmarks.retail", "--samples", "1", "--out", str(output)],
        cwd=Path(__file__).resolve().parents[1], check=True,
    )
    results = json.loads((output / "summary.json").read_text())
    assert results["runs"]["baseline"]["passed_trials"] == results["runs"]["baseline"]["trials"] == 36
    assert results["comparisons"]["tool-regression"]["exit_code"] == 2
    assert results["comparisons"]["tool-regression"]["regression_flips"] == 12

    failure = json.loads((output / "failure.json").read_text())
    assert failure["output"].startswith("Refund issued")
    assert {item["name"] for item in failure["assertions"] if not item["passed"]} == {"refund_ledger"}
    tool = next(span for span in failure["spans"] if span["name"] == "tool.issue_refund")
    assert json.loads(tool["attributes"]["tool.output"])["status"] == "issued"
    assert json.loads(tool["attributes"]["retail.ledger_after"]) == []
