from __future__ import annotations

import hashlib
import logging
import os
import pathlib
import weakref

import yaml
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

from .storage import Storage

logger = logging.getLogger(__name__)


class SQLiteSpanExporter(SpanExporter):
    """Exports every finished span into the local trace DB."""

    def __init__(self, storage: Storage):
        self._storage = storage

    def redirect(self, storage: Storage) -> None:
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


# One exporter per provider, so calling init_tracing again redirects spans to
# the new database instead of stacking a second exporter on the old one.
_EXPORTERS: weakref.WeakKeyDictionary[TracerProvider, SQLiteSpanExporter] = weakref.WeakKeyDictionary()


def init_tracing(storage: Storage, service_name: str = "fisherman"):
    """Persist every span of this process to `storage` and return a tracer.

    OpenTelemetry accepts one global provider per process, and an agent that
    ships its own instrumentation has usually installed it by the time we get
    here. A second provider is refused with only a log line, which would leave
    every trace empty: tool assertions fail for no reason and cost budgets pass
    at $0. So an existing SDK provider is extended, not replaced.
    """
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        # ALWAYS_ON: $OTEL_TRACES_SAMPLER is meant for production traffic. An
        # evaluation that drops traces has nothing to assert on.
        provider = TracerProvider(sampler=ALWAYS_ON)
        trace.set_tracer_provider(provider)
    exporter = _EXPORTERS.get(provider)
    if exporter is None:
        exporter = _EXPORTERS[provider] = SQLiteSpanExporter(storage)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        exporter.redirect(storage)
    return provider.get_tracer(service_name)


class TraceNotRecordedError(RuntimeError):
    """A sample finished without leaving a trace to evaluate."""


def recorded_spans(storage: Storage, trace_id: str) -> list[dict]:
    """Spans of a finished sample, refusing to evaluate an unrecorded one.

    The harness opens the root span itself, so an empty trace always means that
    tracing is broken (sampled out, disabled, or owned by a foreign provider),
    never that the agent did nothing.
    """
    spans = storage.get_spans(trace_id)
    if not any(s["parent_span_id"] is None for s in spans):
        raise TraceNotRecordedError(
            f"trace {trace_id} was not recorded, so its assertions cannot be trusted. Check that"
            " $OTEL_SDK_DISABLED is unset and that the agent's own OpenTelemetry setup samples every trace."
        )
    return spans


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

PRICING_ENV_VAR = "FISHERMAN_PRICING"

# Attribute set when a model has no known price, so the unpriced model is
# visible in the trace instead of silently costing $0.
UNPRICED_ATTR = "gen_ai.usage.unpriced_model"


def load_pricing(path: str | None = None) -> dict[str, tuple[float, float]]:
    """Merge a pricing YAML over the built-in table.

    Format — USD per 1M tokens, `model: [prompt_rate, completion_rate]`:

        claude-sonnet-4-5: [3.00, 15.00]
        my-finetune: [0.20, 0.80]

    Path comes from `path`, else $FISHERMAN_PRICING. Model prices change often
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


# Token counts as `set_token_usage` writes them, then as the current
# OpenTelemetry GenAI conventions (and most auto-instrumentation) spell them.
_PROMPT_TOKEN_ATTRS = ("gen_ai.usage.prompt_tokens", "gen_ai.usage.input_tokens")
_COMPLETION_TOKEN_ATTRS = ("gen_ai.usage.completion_tokens", "gen_ai.usage.output_tokens")
_COST_ATTR = "gen_ai.usage.cost_usd"


def _tokens(attrs: dict, names: tuple[str, ...]) -> int | None:
    return next((int(attrs[n]) for n in names if attrs.get(n) is not None), None)


def _reports_usage(attrs: dict) -> bool:
    return _COST_ATTR in attrs or UNPRICED_ATTR in attrs or any(
        attrs.get(n) is not None for n in _PROMPT_TOKEN_ATTRS + _COMPLETION_TOKEN_ATTRS
    )


def has_cost_data(spans: list[dict]) -> bool:
    """Whether any span measured usage. Without it, a $0 total means nothing."""
    return any(_reports_usage(s["attributes"]) for s in spans)


def cost_from_spans(spans: list[dict]) -> tuple[float, list[str]]:
    """Total recorded cost of a trace, plus any models that could not be priced.

    Spans with token counts but no cost, which is what auto-instrumentation
    emits, are priced here. A wrapper span that repeats the usage of the calls
    inside it is not counted twice.

    Returns (cost_usd, unpriced_models). A non-empty second element means the
    cost is a lower bound — MaxCostUsd fails rather than trusting it.
    """
    cost = 0.0
    unpriced: list[str] = []
    model: str | None
    pricing: dict[str, tuple[float, float]] | None = None
    parents = {s["span_id"]: s["parent_span_id"] for s in spans if "span_id" in s}
    attrs_by_id = {s["span_id"]: s["attributes"] for s in spans if "span_id" in s}

    def ancestors(span: dict) -> list[str]:
        chain: list[str] = []
        current: str | None = span.get("parent_span_id")
        while current is not None and current in parents and current not in chain:
            chain.append(current)
            current = parents[current]
        return chain

    # Every span that has a usage-reporting span somewhere below it.
    wrappers = {a for s in spans if _reports_usage(s["attributes"]) for a in ancestors(s)}

    for s in spans:
        attrs = s["attributes"]
        if _COST_ATTR in attrs or UNPRICED_ATTR in attrs:
            cost += float(attrs.get(_COST_ATTR, 0.0))
            model = str(attrs.get(UNPRICED_ATTR) or "") or None
        elif (
            not _reports_usage(attrs)
            or s.get("span_id") in wrappers
            or any(_COST_ATTR in attrs_by_id[a] or UNPRICED_ATTR in attrs_by_id[a] for a in ancestors(s))
        ):
            continue
        else:
            pricing = load_pricing() if pricing is None else pricing
            name = str(attrs.get("gen_ai.response.model") or attrs.get("gen_ai.request.model") or "unknown model")
            requested = str(attrs.get("gen_ai.request.model") or name)
            tokens = (_tokens(attrs, _PROMPT_TOKEN_ATTRS) or 0, _tokens(attrs, _COMPLETION_TOKEN_ATTRS) or 0)
            # Providers answer with a dated snapshot name; the price list has the alias.
            estimate = estimate_cost(name, *tokens, pricing=pricing)
            if estimate is None:
                estimate = estimate_cost(requested, *tokens, pricing=pricing)
            model = requested if estimate is None else None
            cost += estimate or 0.0
        if model and model not in unpriced:
            unpriced.append(model)
    return cost, unpriced
