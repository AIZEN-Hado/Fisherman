import hashlib
import logging

from opentelemetry.sdk.trace.export import SpanExportResult

import pytest

from agent_eval.tracing import (
    COST_PER_MTOK,
    PRICING_ENV_VAR,
    UNPRICED_ATTR,
    SQLiteSpanExporter,
    cost_from_spans,
    estimate_cost,
    init_tracing,
    load_pricing,
    prompt_version,
    set_token_usage,
)


class RecordingSpan:
    def __init__(self):
        self.attributes = {}

    def set_attribute(self, key, value):
        self.attributes[key] = value


class TestPromptVersion:
    def test_stable_for_same_input(self):
        assert prompt_version("same prompt") == prompt_version("same prompt")

    def test_changes_with_input(self):
        assert prompt_version("v1") != prompt_version("v2")

    def test_matches_sha256_prefix(self):
        expected = hashlib.sha256("hello".encode("utf-8")).hexdigest()[:12]
        assert prompt_version("hello") == expected
        assert len(prompt_version("anything")) == 12

    def test_unicode(self):
        assert prompt_version("退款政策") == prompt_version("退款政策")


class TestEstimateCost:
    def test_unknown_model_is_none_not_zero(self):
        """Unpriced must be distinguishable from free.

        Returning 0.0 here used to make `max_cost_usd` pass unconditionally for
        any model outside the built-in table — a budget gate that silently
        stopped gating. See TestMaxCostUsdUnpriced.
        """
        assert estimate_cost("no-such-model", 1_000_000, 1_000_000) is None

    def test_known_model(self):
        p_rate, c_rate = COST_PER_MTOK["gpt-4o-mini"]
        cost = estimate_cost("gpt-4o-mini", 2_000_000, 1_000_000)
        assert cost == (2_000_000 * p_rate + 1_000_000 * c_rate) / 1_000_000

    def test_zero_tokens(self):
        assert estimate_cost("gpt-4o", 0, 0) == 0.0


class TestSetTokenUsage:
    def test_sets_all_attributes(self):
        span = RecordingSpan()
        set_token_usage(span, "gpt-4o-mini", 1000, 500)
        attrs = span.attributes
        assert attrs["gen_ai.request.model"] == "gpt-4o-mini"
        assert attrs["gen_ai.usage.prompt_tokens"] == 1000
        assert attrs["gen_ai.usage.completion_tokens"] == 500
        assert attrs["gen_ai.usage.cost_usd"] == estimate_cost("gpt-4o-mini", 1000, 500)
        assert UNPRICED_ATTR not in attrs

    def test_unpriced_model_records_marker_not_cost(self):
        span = RecordingSpan()
        set_token_usage(span, "no-such-model", 1000, 500)
        assert "gen_ai.usage.cost_usd" not in span.attributes
        assert span.attributes[UNPRICED_ATTR] == "no-such-model"


def _span(attrs):
    return {"attributes": attrs}


class TestCostFromSpans:
    def test_sums_priced_spans(self):
        cost, unpriced = cost_from_spans(
            [_span({"gen_ai.usage.cost_usd": 0.5}), _span({"gen_ai.usage.cost_usd": 0.25})]
        )
        assert cost == 0.75
        assert unpriced == []

    def test_collects_unpriced_models_deduped(self):
        cost, unpriced = cost_from_spans(
            [
                _span({"gen_ai.usage.cost_usd": 1.0}),
                _span({UNPRICED_ATTR: "mystery-v1"}),
                _span({UNPRICED_ATTR: "mystery-v1"}),
                _span({UNPRICED_ATTR: "mystery-v2"}),
            ]
        )
        assert cost == 1.0  # a lower bound; the unpriced spans contribute nothing
        assert unpriced == ["mystery-v1", "mystery-v2"]

    def test_no_spans(self):
        assert cost_from_spans([]) == (0.0, [])


class TestLoadPricing:
    def test_defaults_without_override(self, monkeypatch):
        monkeypatch.delenv(PRICING_ENV_VAR, raising=False)
        assert load_pricing() == COST_PER_MTOK

    def test_yaml_overrides_and_extends(self, tmp_path, monkeypatch):
        f = tmp_path / "pricing.yaml"
        f.write_text("my-finetune: [0.2, 0.8]\ngpt-4o: [1.0, 2.0]\n", encoding="utf-8")
        monkeypatch.setenv(PRICING_ENV_VAR, str(f))
        pricing = load_pricing()
        assert pricing["my-finetune"] == (0.2, 0.8)
        assert pricing["gpt-4o"] == (1.0, 2.0)  # built-in overridden
        assert estimate_cost("my-finetune", 1_000_000, 0, pricing=pricing) == 0.2

    def test_rejects_malformed_rates(self, tmp_path, monkeypatch):
        f = tmp_path / "pricing.yaml"
        f.write_text("bad: 1.0\n", encoding="utf-8")
        monkeypatch.setenv(PRICING_ENV_VAR, str(f))
        with pytest.raises(ValueError, match="prompt_rate, completion_rate"):
            load_pricing()

    def test_rejects_non_mapping(self, tmp_path, monkeypatch):
        f = tmp_path / "pricing.yaml"
        f.write_text("- not-a-mapping\n", encoding="utf-8")
        monkeypatch.setenv(PRICING_ENV_VAR, str(f))
        with pytest.raises(ValueError, match="must be a YAML mapping"):
            load_pricing()


class TestInitTracing:
    def test_spans_exported_to_sqlite(self, storage):
        tracer = init_tracing(storage)
        with tracer.start_as_current_span("root") as root:
            root.set_attribute("k", "v")
            trace_id = f"{root.get_span_context().trace_id:032x}"
            with tracer.start_as_current_span("child"):
                pass
        spans = storage.get_spans(trace_id)
        assert [s["name"] for s in spans] == ["root", "child"]
        assert spans[0]["attributes"] == {"k": "v"}
        assert spans[1]["parent_span_id"] == spans[0]["span_id"]

    def test_exporter_failure_returns_failure_result(self, storage):
        exporter = SQLiteSpanExporter(storage)
        # a bogus object without the span interface makes insert_span raise
        result = exporter.export([object()])
        assert result is SpanExportResult.FAILURE

    def test_exporter_success(self, storage, fake_span):
        exporter = SQLiteSpanExporter(storage)
        result = exporter.export([fake_span(trace_id=7, span_id=1)])
        assert result is SpanExportResult.SUCCESS
        assert len(storage.get_spans(f"{7:032x}")) == 1

    def test_one_bad_span_does_not_discard_the_batch(self, storage, fake_span):
        """A dropped span silently weakens trace-derived assertions, so the
        good spans in a batch must still land and the failure must be logged."""
        exporter = SQLiteSpanExporter(storage)
        result = exporter.export(
            [fake_span(trace_id=8, span_id=1), object(), fake_span(trace_id=8, span_id=2)]
        )
        assert result is SpanExportResult.FAILURE
        assert len(storage.get_spans(f"{8:032x}")) == 2

    def test_export_failure_is_logged(self, storage, caplog):
        exporter = SQLiteSpanExporter(storage)
        with caplog.at_level(logging.ERROR, logger="agent_eval.tracing"):
            exporter.export([object()])
        assert "failed to persist span" in caplog.text
