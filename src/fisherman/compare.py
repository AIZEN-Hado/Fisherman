"""Statistical comparison of two runs — the CI gate's decision logic.

Shared by `fisherman compare` and the web dashboard so the verdict shown in a
browser is computed by exactly the same code that blocks a merge.
"""

from __future__ import annotations

from dataclasses import dataclass

from .stats import mcnemar_exact, paired_bootstrap
from .storage import Storage

DEFAULT_ALPHA = 0.05

# Verdicts, in gate terms.
REGRESSION = "regression"
IMPROVEMENT = "improvement"
NO_CHANGE = "no_change"


class ComparisonDataError(ValueError):
    """The recorded results cannot support a paired comparison."""


@dataclass
class CaseDelta:
    case_id: str
    rate_a: float
    rate_b: float

    @property
    def changed(self) -> bool:
        return self.rate_a != self.rate_b

    @property
    def shift(self) -> float:
        return self.rate_b - self.rate_a


def min_flips_to_block(alpha: float) -> int:
    """Fewest one-directional flips McNemar can call significant at `alpha`.

    With b regressions and no improvements the exact p-value is 2/2^b, so at
    alpha=0.05 it takes 6 flips to clear the bar. A suite with fewer cases than
    that can never block, however badly the agent breaks: 5 of 5 cases failing
    still gives p=0.0625.
    """
    for b in range(1, 64):
        if mcnemar_exact(b, 0) < alpha:
            return b
    return 64


@dataclass
class Comparison:
    run_a: str
    run_b: str
    deltas: list[CaseDelta]
    mean_diff: float
    ci_low: float
    ci_high: float
    p_value: float
    regression_flips: int
    improvement_flips: int
    alpha: float

    @property
    def significant(self) -> bool:
        """McNemar alone decides significance.

        OR-ing the exact test with "bootstrap CI excludes zero" is two chances
        to declare significance, which pushes the real false-block rate above
        `alpha`. The CI is reported as effect size instead.
        """
        return self.p_value < self.alpha

    @property
    def verdict(self) -> str:
        if not self.significant:
            return NO_CHANGE
        if self.regression_flips > self.improvement_flips:
            return REGRESSION
        if self.improvement_flips > self.regression_flips:
            return IMPROVEMENT
        return NO_CHANGE

    @property
    def min_flips(self) -> int:
        """Flips this comparison would need before the gate could ever block."""
        return min_flips_to_block(self.alpha)

    @property
    def blockable(self) -> int:
        """Cases that fully pass at baseline, the only ones that can regress."""
        return sum(1 for d in self.deltas if d.rate_a == 1.0)

    @property
    def power_warning(self) -> str:
        """Why this comparison could not have blocked, or "" when it could."""
        if not self.underpowered:
            return ""
        return (
            f"only {self.blockable} of {len(self.deltas)} cases pass at baseline, but McNemar needs"
            f" {self.min_flips} one-directional flips to reach p < {self.alpha}. This comparison"
            " cannot block a regression at any severity: even every one of them failing would not"
            f" be significant. Add or fix cases until at least {self.min_flips} pass at baseline."
        )

    @property
    def underpowered(self) -> bool:
        """True when no outcome of the candidate could have reached significance.

        Only a case that passes at baseline can flip to failing, so what counts
        is the passing cases, not the size of the suite: 30 cases with 4
        passing can never block. The gate reports "no significant change"
        either way, so this has to be surfaced, not inferred.
        """
        return self.blockable < self.min_flips

    @property
    def blocks(self) -> bool:
        """Whether the CI gate would block the merge (exit code 2)."""
        return self.verdict == REGRESSION

    @property
    def exit_code(self) -> int:
        return 2 if self.blocks else 0

    @property
    def ranked_deltas(self) -> list[CaseDelta]:
        """Worst regressions first, then improvements, then unchanged cases."""
        return sorted(
            self.deltas,
            key=lambda d: (d.shift == 0, d.shift > 0, -abs(d.shift), d.case_id),
        )


def per_case_pass_rate(rows: list[dict]) -> dict[str, float]:
    rates: dict[str, list[bool]] = {}
    for r in rows:
        rates.setdefault(r["case_id"], []).append(bool(r["passed"]))
    return {cid: sum(v) / len(v) for cid, v in rates.items()}


def _sample_counts(rows: list[dict], run_id: str) -> dict[str, int]:
    indices: dict[str, list[int]] = {}
    for row in rows:
        indices.setdefault(row["case_id"], []).append(row["sample_idx"])
    for case_id, samples in indices.items():
        if samples != list(range(len(samples))):
            raise ComparisonDataError(f"run {run_id} has missing or duplicate sample indices for case {case_id!r}")
    return {case_id: len(samples) for case_id, samples in indices.items()}


def validate_alpha(alpha: float) -> float:
    """Reject a significance level that would disable the gate.

    alpha <= 0 makes `p < alpha` unsatisfiable, so the gate can never block and
    reports "no significant change" on any regression. alpha >= 1 makes it
    always true, so everything blocks. Both are silent: a typo like
    `--alpha -0.05` in a CI config would switch regression blocking off and the
    output would still look normal.
    """
    if not isinstance(alpha, (int, float)) or alpha != alpha:  # NaN fails both
        raise ValueError(f"alpha must be a number in (0, 1), got {alpha!r}")
    if not 0 < alpha < 1:
        raise ValueError(
            f"alpha must be in (0, 1), got {alpha}."
            " alpha <= 0 can never block a regression and alpha >= 1 blocks"
            " everything; either silently breaks the gate."
        )
    return float(alpha)


def compare_runs(storage: Storage, run_a: str, run_b: str, alpha: float = DEFAULT_ALPHA) -> Comparison:
    """Compare two recorded runs.

    Both runs must cover the same cases with equal sample counts per case.
    Missing runs or disjoint suites raise LookupError. Inconsistent results
    raise ComparisonDataError.
    """
    alpha = validate_alpha(alpha)
    rows_a = storage.get_run_results(run_a)
    rows_b = storage.get_run_results(run_b)
    if not rows_a or not rows_b:
        missing = run_a if not rows_a else run_b
        raise LookupError(f"no case results for run {missing}")

    rates_a = per_case_pass_rate(rows_a)
    rates_b = per_case_pass_rate(rows_b)
    if not rates_a.keys() & rates_b.keys():
        raise LookupError("runs have no cases in common")
    if rates_a.keys() != rates_b.keys():
        only_a = ", ".join(sorted(rates_a.keys() - rates_b.keys())) or "none"
        only_b = ", ".join(sorted(rates_b.keys() - rates_a.keys())) or "none"
        raise ComparisonDataError(
            f"case IDs differ between runs (only in {run_a}: {only_a}; only in {run_b}: {only_b})"
        )

    counts_a = _sample_counts(rows_a, run_a)
    counts_b = _sample_counts(rows_b, run_b)
    case_ids = sorted(rates_a)
    mismatches = [
        f"{case_id} ({counts_a[case_id]} vs {counts_b[case_id]})"
        for case_id in case_ids
        if counts_a[case_id] != counts_b[case_id]
    ]
    if mismatches:
        raise ComparisonDataError(f"sample counts differ between {run_a} and {run_b}: {', '.join(mismatches)}")

    va = [rates_a[c] for c in case_ids]
    vb = [rates_b[c] for c in case_ids]
    # A "flip" is a case that was fully passing and no longer is, or vice versa.
    b_flips = sum(1 for a, b in zip(va, vb, strict=True) if a == 1.0 and b < 1.0)
    c_flips = sum(1 for a, b in zip(va, vb, strict=True) if a < 1.0 and b == 1.0)
    mean_diff, lo, hi = paired_bootstrap(va, vb)

    return Comparison(
        run_a=run_a,
        run_b=run_b,
        deltas=[CaseDelta(c, rates_a[c], rates_b[c]) for c in case_ids],
        mean_diff=mean_diff,
        ci_low=lo,
        ci_high=hi,
        p_value=mcnemar_exact(b_flips, c_flips),
        regression_flips=b_flips,
        improvement_flips=c_flips,
        alpha=alpha,
    )
