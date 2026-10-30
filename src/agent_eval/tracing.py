from __future__ import annotations

import hashlib
import logging
import os
import pathlib

import yaml
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from .storage import Storage


logger = logging.getLogger(__name__)


class SQLiteSpanExporter(SpanExporter):
    """Exports every finished span into the local trace DB."""

    def __init__(self, storage: Storage):
        self._storage = storage

    def export(self, spans) -> SpanExportResult:
        """Persist spans, logging any that fail.

        A dropped span silently weakens every trace-derived assertion
        (tool_called finds nothing, max_cost_usd sums less), so failures are
        logged loudly. Each span is written independently: one bad span must
        not discard the rest of the batch.
        """
        failed = 0
        for span in spans:
            try:
                self._storage.insert_span(span)
            except Exception:
                failed += 1
                logger.exception(
                    "failed to persist span %r; trace-derived assertions for this"
                    " trace may be incomplete",
                    getattr(span, "name", "<unknown>"),
                )
        return SpanExportResult.FAILURE if failed else SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        # SimpleSpanProcessor exports synchronously, so nothing is ever buffered
        # here. Revisit if this is ever paired with BatchSpanProcessor.
        return True


def init_tracing(storage: Storage, service_name: str = "agent-eval"):
    """Set up a global tracer provider that persists spans to SQLite."""
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(SQLiteSpanExporter(storage)))
    trace.set_tracer_provider(provider)
    return trace.get_tracer(service_name)


def prompt_version(prompt: str) -> str:
    """Stable short hash of a prompt — the hook for 'prompt changed -> rerun regression'."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


# USD per 1M tokens: (prompt, completion). Built-in defaults only — override
# with a pricing YAML (see load_pricing) rather than editing this table.
COST_PER_MTOK = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    # approximate list rates; override with your plan's actual pricing
    "k3": (0.60, 2.50),
}

PRICING_ENV_VAR = "AGENT_EVAL_PRICING"

# Attribute set when a model has no known price, so the unpriced model is
# visible in the trace instead of silently costing $0.
UNPRICED_ATTR = "gen_ai.usage.unpriced_model"


def load_pricing(path: str | None = None) -> dict[str, tuple[float, float]]:
    """Merge a pricing YAML over the built-in table.

    Format — USD per 1M tokens, `model: [prompt_rate, completion_rate]`:

        claude-sonnet-4-5: [3.00, 15.00]
        my-finetune: [0.20, 0.80]

    Path comes from `path`, else $AGENT_EVAL_PRICING. Model prices change often
    and users run models we have never heard of, so pricing is configuration,
    not source code.
    """
    path = path or os.environ.get(PRICING_ENV_VAR)
    pricing = dict(COST_PER_MTOK)
    if not path:
        return pricing
    raw = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"pricing file must be a YAML mapping, got {type(raw).__name__}")
    for model, rates in raw.items():
        if not (isinstance(rates, (list, tuple)) and len(rates) == 2):
            raise ValueError(
                f"pricing for {model!r} must be [prompt_rate, completion_rate], got {rates!r}"
            )
        pricing[str(model)] = (float(rates[0]), float(rates[1]))
    return pricing


def estimate_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    pricing: dict[str, tuple[float, float]] | None = None,
) -> float | None:
    """Cost in USD, or None when the model has no known price.

    None is deliberately not 0.0: a `max_cost_usd` budget compared against a
    silent zero would pass unconditionally, so an unpriced model has to be
    distinguishable from a free one. See MaxCostUsd.
    """
    rates = (pricing if pricing is not None else load_pricing()).get(model)
    if rates is None:
        return None
    return (prompt_tokens * rates[0] + completion_tokens * rates[1]) / 1_000_000


def set_token_usage(
    span,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    pricing: dict[str, tuple[float, float]] | None = None,
) -> None:
    """Record token usage and estimated cost on an LLM span.

    When the model is unpriced, records UNPRICED_ATTR instead of a cost so the
    gap is visible downstream rather than read as $0.
    """
    span.set_attribute("gen_ai.request.model", model)
    span.set_attribute("gen_ai.usage.prompt_tokens", prompt_tokens)
    span.set_attribute("gen_ai.usage.completion_tokens", completion_tokens)
    cost = estimate_cost(model, prompt_tokens, completion_tokens, pricing=pricing)
    if cost is None:
        span.set_attribute(UNPRICED_ATTR, model)
    else:
        span.set_attribute("gen_ai.usage.cost_usd", cost)


def cost_from_spans(spans: list[dict]) -> tuple[float, list[str]]:
    """Total recorded cost of a trace, plus any models that could not be priced.

    Returns (cost_usd, unpriced_models). A non-empty second element means the
    cost is a lower bound — MaxCostUsd fails rather than trusting it.
    """
    cost = 0.0
    unpriced: list[str] = []
    for s in spans:
        attrs = s["attributes"]
        cost += float(attrs.get("gen_ai.usage.cost_usd", 0.0))
        model = attrs.get(UNPRICED_ATTR)
        if model and model not in unpriced:
            unpriced.append(str(model))
    return cost, unpriced
