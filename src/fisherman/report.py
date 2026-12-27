"""Render a gate comparison as text, JSON or Markdown.

Every format is built from the same `Comparison`, so what a pull request shows
is what the exit code decided.
"""

from __future__ import annotations

import json
from dataclasses import asdict

from .compare import IMPROVEMENT, REGRESSION, Comparison


def headline(cmp: Comparison) -> str:
    if cmp.verdict == REGRESSION:
        return f"SIGNIFICANT REGRESSION (alpha={cmp.alpha}) — gate would BLOCK"
    if cmp.verdict == IMPROVEMENT:
        return f"SIGNIFICANT IMPROVEMENT (alpha={cmp.alpha})"
    return f"no significant change (alpha={cmp.alpha}) — gate would PASS"


def render_text(cmp: Comparison) -> str:
    lines = [f"compare  A={cmp.run_a} -> B={cmp.run_b}  ({len(cmp.deltas)} common cases)", ""]
    width = max(len(d.case_id) for d in cmp.deltas)
    for d in cmp.deltas:
        arrow = "  <- changed" if d.changed else ""
        lines.append(f"  {d.case_id:<{width}}  {d.rate_a:.2f} -> {d.rate_b:.2f}{arrow}")
    lines += [
        "",
        f"mean pass-rate delta (B-A): {cmp.mean_diff:+.3f}"
        f"  95% CI [{cmp.ci_low:+.3f}, {cmp.ci_high:+.3f}]  (effect size)",
        f"McNemar: {cmp.regression_flips} regression flips vs"
        f" {cmp.improvement_flips} improvement flips, p={cmp.p_value:.4f}  (gate)",
        f"verdict: {headline(cmp)}",
    ]
    if cmp.underpowered:
        lines += ["", f"WARNING: {cmp.power_warning}"]
    return "\n".join(lines)


def render_json(cmp: Comparison) -> str:
    data = {
        **asdict(cmp),
        "verdict": cmp.verdict,
        "blocks": cmp.blocks,
        "underpowered": cmp.underpowered,
        "exit_code": cmp.exit_code,
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def _cell(text: str) -> str:
    """Case and run IDs are free text; keep one from breaking the table."""
    flat = " ".join(text.replace("`", "'").split())
    return f"`{flat}`".replace("|", "\\|")


def render_markdown(cmp: Comparison) -> str:
    """A summary for $GITHUB_STEP_SUMMARY or a pull request comment."""
    lines = [
        f"### {'❌' if cmp.blocks else '✅'} Fisherman: {headline(cmp)}",
        "",
        f"{_cell(cmp.run_a)} → {_cell(cmp.run_b)}, {len(cmp.deltas)} cases",
        "",
        "| McNemar p | Regressed | Improved | Mean pass-rate change (95% CI) |",
        "| ---: | ---: | ---: | --- |",
        f"| {cmp.p_value:.4f} | {cmp.regression_flips} | {cmp.improvement_flips}"
        f" | {cmp.mean_diff:+.3f} [{cmp.ci_low:+.3f}, {cmp.ci_high:+.3f}] |",
    ]
    if cmp.underpowered:
        lines += ["", f"> [!WARNING]\n> {cmp.power_warning}"]
    changed = [d for d in cmp.ranked_deltas if d.changed]
    if changed:
        lines += ["", "| Changed case | Before | After |", "| --- | ---: | ---: |"]
        lines += [f"| {_cell(d.case_id)} | {d.rate_a:.2f} | {d.rate_b:.2f} |" for d in changed]
    return "\n".join(lines)


RENDERERS = {"text": render_text, "json": render_json, "markdown": render_markdown}
