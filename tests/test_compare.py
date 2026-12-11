"""The gate's decision logic, shared by the CLI and the dashboard."""

from __future__ import annotations

import pytest

from fisherman.compare import (
    IMPROVEMENT,
    NO_CHANGE,
    REGRESSION,
    ComparisonDataError,
    compare_runs,
    min_flips_to_block,
    per_case_pass_rate,
    validate_alpha,
)
from fisherman.storage import Storage


def _seed(path, run_id, rates, samples=2):
    """rates: {case_id: number of passing samples}"""
    storage = Storage(path)
    try:
        for case_id, n_pass in rates.items():
            for sample_idx in range(samples):
                storage.record_case_result(
                    run_id=run_id, case_id=case_id, passed=sample_idx < n_pass,
                    output="o", assertions=[], trace_id="t",
                    duration_ms=1.0, cost_usd=0.0, sample_idx=sample_idx,
                )
    finally:
        storage.close()


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "cmp.db")


class TestPerCasePassRate:
    def test_averages_samples(self):
        rows = [
            {"case_id": "a", "passed": 1},
            {"case_id": "a", "passed": 0},
            {"case_id": "b", "passed": 1},
        ]
        assert per_case_pass_rate(rows) == {"a": 0.5, "b": 1.0}


class TestCompareRuns:
    def test_detects_significant_regression(self, db):
        cases = {f"c{i}": 2 for i in range(8)}
        _seed(db, "A", cases)
        _seed(db, "B", {k: 0 for k in cases})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.regression_flips == 8
        assert cmp.improvement_flips == 0
        assert cmp.verdict == REGRESSION
        assert cmp.blocks is True
        assert cmp.exit_code == 2

    def test_detects_significant_improvement(self, db):
        cases = {f"c{i}": 0 for i in range(8)}
        _seed(db, "A", cases)
        _seed(db, "B", {k: 2 for k in cases})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.verdict == IMPROVEMENT
        assert cmp.blocks is False
        assert cmp.exit_code == 0

    def test_verdict_follows_mcnemar_flips_when_mean_moves_in_opposite_direction(self, db):
        fully_passing = {f"c{i}": 10 for i in range(6)}
        degraded = dict.fromkeys(fully_passing, 9)
        _seed(db, "A", {**fully_passing, "partial": 0}, samples=10)
        _seed(db, "B", {**degraded, "partial": 9}, samples=10)
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.mean_diff > 0
        assert cmp.regression_flips == 6
        assert cmp.verdict == REGRESSION

    def test_identical_runs_are_no_change(self, db):
        cases = {f"c{i}": 2 for i in range(8)}
        _seed(db, "A", cases)
        _seed(db, "B", cases)
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.verdict == NO_CHANGE
        assert cmp.p_value == 1.0
        assert cmp.mean_diff == 0.0

    def test_mcnemar_alone_gates_even_when_ci_excludes_zero(self, db):
        """Three cases drop 1.00 -> 0.50.

        Every bootstrap resample yields -0.5 so the CI excludes zero, but only
        3 discordant pairs gives p=0.25. OR-ing the two tests would block here
        and inflate the false-block rate above alpha.
        """
        _seed(db, "A", {"c1": 2, "c2": 2, "c3": 2})
        _seed(db, "B", {"c1": 1, "c2": 1, "c3": 1})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.mean_diff == pytest.approx(-0.5)
        assert cmp.ci_low == pytest.approx(-0.5)
        assert cmp.ci_high == pytest.approx(-0.5)
        assert cmp.p_value == pytest.approx(0.25)
        assert cmp.significant is False
        assert cmp.blocks is False

    def test_alpha_is_respected(self, db):
        _seed(db, "A", {"c1": 2, "c2": 2, "c3": 2})
        _seed(db, "B", {"c1": 1, "c2": 1, "c3": 1})
        storage = Storage(db)
        try:
            lenient = compare_runs(storage, "A", "B", alpha=0.5)
            strict = compare_runs(storage, "A", "B", alpha=0.05)
        finally:
            storage.close()
        assert lenient.blocks is True   # p=0.25 < 0.5
        assert strict.blocks is False   # p=0.25 > 0.05

    def test_missing_run_raises_lookup_error(self, db):
        _seed(db, "A", {"c1": 2})
        storage = Storage(db)
        try:
            with pytest.raises(LookupError, match="no case results for run B"):
                compare_runs(storage, "A", "B")
        finally:
            storage.close()

    def test_no_common_cases_raises_lookup_error(self, db):
        _seed(db, "A", {"only_in_a": 2})
        _seed(db, "B", {"only_in_b": 2})
        storage = Storage(db)
        try:
            with pytest.raises(LookupError, match="no cases in common"):
                compare_runs(storage, "A", "B")
        finally:
            storage.close()

    def test_partially_overlapping_suites_raise_comparison_data_error(self, db):
        _seed(db, "A", {"shared": 2, "a_only": 2})
        _seed(db, "B", {"shared": 0, "b_only": 0})
        storage = Storage(db)
        try:
            with pytest.raises(ComparisonDataError, match="only in A: a_only; only in B: b_only"):
                compare_runs(storage, "A", "B")
        finally:
            storage.close()

    def test_unequal_sample_counts_raise_comparison_data_error(self, db):
        _seed(db, "A", {"shared": 2})
        _seed(db, "B", {"shared": 1}, samples=1)
        storage = Storage(db)
        try:
            with pytest.raises(ComparisonDataError, match=r"sample counts differ.*shared \(2 vs 1\)"):
                compare_runs(storage, "A", "B")
        finally:
            storage.close()

    def test_duplicate_sample_indices_raise_comparison_data_error(self, db):
        _seed(db, "A", {"shared": 2})
        _seed(db, "B", {"shared": 2})
        _seed(db, "B", {"shared": 2})
        storage = Storage(db)
        try:
            with pytest.raises(ComparisonDataError, match="run B has missing or duplicate sample indices"):
                compare_runs(storage, "A", "B")
        finally:
            storage.close()


class TestValidateAlpha:
    """A bad alpha must be loud.

    alpha <= 0 makes `p < alpha` unsatisfiable, so the gate silently stops
    blocking and still prints "no significant change". A CI config typo like
    `--alpha -0.05` would disable regression blocking indefinitely.
    """

    @pytest.mark.parametrize("alpha", [0.05, 0.01, 0.5, 0.999])
    def test_accepts_valid(self, alpha):
        assert validate_alpha(alpha) == alpha

    @pytest.mark.parametrize("alpha", [0, -0.05, -5, 1, 1.5, 1e400, float("nan")])
    def test_rejects_invalid(self, alpha):
        with pytest.raises(ValueError, match="alpha must be"):
            validate_alpha(alpha)

    def test_compare_runs_rejects_invalid_alpha(self, db):
        cases = {f"c{i}": 2 for i in range(8)}
        _seed(db, "A", cases)
        _seed(db, "B", {k: 0 for k in cases})
        storage = Storage(db)
        try:
            # Without validation this returned a PASS verdict on a total regression.
            with pytest.raises(ValueError, match=r"alpha must be in \(0, 1\)"):
                compare_runs(storage, "A", "B", alpha=-5)
            with pytest.raises(ValueError, match=r"alpha must be in \(0, 1\)"):
                compare_runs(storage, "A", "B", alpha=0)
        finally:
            storage.close()


class TestStatisticalPower:
    """A suite too small to ever reach significance must say so.

    With b regressions and no improvements McNemar's exact p is 2/2^b, so at
    alpha=0.05 it takes 6 flips. A 5-case suite failing every case still gives
    p=0.0625 and reports "no significant change" — indistinguishable from a
    genuinely healthy run unless the tool flags it.
    """

    @pytest.mark.parametrize("alpha,expected", [(0.10, 5), (0.05, 6), (0.01, 8)])
    def test_min_flips_threshold(self, alpha, expected):
        assert min_flips_to_block(alpha) == expected

    def test_small_suite_is_flagged_underpowered(self, db):
        _seed(db, "A", {"c1": 2, "c2": 2, "c3": 2, "c4": 2})
        _seed(db, "B", {"c1": 0, "c2": 0, "c3": 0, "c4": 0})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        # every case fully regressed, yet the gate cannot block
        assert cmp.regression_flips == 4
        assert cmp.blocks is False
        assert cmp.underpowered is True
        assert cmp.min_flips == 6

    def test_adequate_suite_is_not_flagged(self, db):
        cases = {f"c{i}": 2 for i in range(8)}
        _seed(db, "A", cases)
        _seed(db, "B", {k: 0 for k in cases})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.underpowered is False
        assert cmp.blocks is True

    def test_exactly_at_threshold_is_adequate(self, db):
        cases = {f"c{i}": 2 for i in range(6)}
        _seed(db, "A", cases)
        _seed(db, "B", {k: 0 for k in cases})
        storage = Storage(db)
        try:
            cmp = compare_runs(storage, "A", "B")
        finally:
            storage.close()
        assert cmp.underpowered is False
        assert cmp.blocks is True
