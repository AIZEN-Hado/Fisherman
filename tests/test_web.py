"""Smoke tests for the read-only dashboard.

Every route is exercised against a real seeded DB: the templates are only
checked at render time, so an unrendered route is an untested route.
"""

from __future__ import annotations

import pytest

from agent_eval.storage import Storage

fastapi = pytest.importorskip("fastapi", reason="install agent-eval[web]")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def seeded_db(tmp_path):
    """Two runs sharing cases, one clearly worse, plus a calibration."""
    path = str(tmp_path / "web.db")
    storage = Storage(path)
    try:
        for run_id, passing in (("baseline", True), ("candidate", False)):
            for case_id in ("c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8"):
                for sample_idx in range(2):
                    storage.record_case_result(
                        run_id=run_id,
                        case_id=case_id,
                        passed=passing,
                        output=f"output of {case_id}",
                        assertions=[
                            {
                                "name": "output_contains('x')",
                                "passed": passing,
                                "detail": "" if passing else "substring not found",
                            }
                        ],
                        trace_id="a" * 32,
                        duration_ms=12.5,
                        cost_usd=0.001,
                        sample_idx=sample_idx,
                    )
            total, passed = storage.run_totals(run_id)
            storage.record_run(run_id, "mod:agent", "cases.yaml", total, passed)
        storage.record_calibration(
            judge="stub",
            golden_path="golden.yaml",
            metrics={
                "n": 8.0, "accuracy": 0.75, "kappa": 0.5, "fpr": 0.25, "fnr": 0.25,
                "tpr": 0.75, "tp": 3.0, "tn": 3.0, "fp": 1.0, "fn": 1.0,
            },
            details=[
                {"id": "g1", "label": True, "judge_pass": True, "score": 1.0,
                 "rationale": "fine", "agree": True},
                {"id": "g2", "label": True, "judge_pass": False, "score": 0.1,
                 "rationale": "missed it", "agree": False},
            ],
        )
    finally:
        storage.close()
    return path


@pytest.fixture
def client(seeded_db, monkeypatch):
    from agent_eval import web

    monkeypatch.setenv(web.DB_ENV_VAR, seeded_db)
    return TestClient(web.app, raise_server_exceptions=False)


@pytest.fixture
def trace_db(tmp_path, fake_span):
    path = str(tmp_path / "trace.db")
    storage = Storage(path)
    try:
        storage.insert_span(fake_span(trace_id=1, span_id=1, name="case.c1"))
        storage.insert_span(
            fake_span(trace_id=1, span_id=2, name="tool.lookup", parent_span_id=1,
                      attributes={"tool.name": "lookup"})
        )
    finally:
        storage.close()
    return path


class TestRoutesRender:
    @pytest.mark.parametrize(
        "path",
        [
            "/",
            "/runs",
            "/runs/baseline",
            "/runs/candidate",
            "/compare?a=baseline&b=candidate",
            "/diff?a=baseline&b=candidate",
            "/calibration",
        ],
    )
    def test_renders_ok(self, client, path):
        resp = client.get(path)
        assert resp.status_code == 200, resp.text
        assert "<html" in resp.text


class TestCompare:
    def test_shows_block_verdict_for_regression(self, client):
        """8/8 cases flip pass->fail: McNemar p = 2/2^8, well under alpha."""
        resp = client.get("/compare?a=baseline&b=candidate")
        assert "GATE WOULD BLOCK" in resp.text
        assert "McNemar" in resp.text

    def test_shows_pass_verdict_when_identical(self, client):
        resp = client.get("/compare?a=baseline&b=baseline")
        assert "GATE WOULD PASS" in resp.text

    def test_unknown_run_is_404(self, client):
        assert client.get("/compare?a=baseline&b=nope").status_code == 404

    def test_missing_params_is_422(self, client):
        assert client.get("/compare").status_code == 422


class TestRunDetail:
    def test_lists_failed_assertion_detail(self, client):
        resp = client.get("/runs/candidate")
        assert "substring not found" in resp.text

    def test_unknown_run_is_404(self, client):
        assert client.get("/runs/nope").status_code == 404


class TestTrace:
    def test_renders_span_waterfall(self, trace_db, monkeypatch):
        from agent_eval import web

        monkeypatch.setenv(web.DB_ENV_VAR, trace_db)
        client = TestClient(web.app, raise_server_exceptions=False)
        resp = client.get(f"/trace/{1:032x}")
        assert resp.status_code == 200
        assert "case.c1" in resp.text
        assert "tool.lookup" in resp.text

    def test_unknown_trace_is_404(self, client):
        assert client.get("/trace/deadbeef").status_code == 404


class TestMissingDatabase:
    def test_reports_503_not_a_crash(self, tmp_path, monkeypatch):
        from agent_eval import web

        monkeypatch.setenv(web.DB_ENV_VAR, str(tmp_path / "absent.db"))
        client = TestClient(web.app, raise_server_exceptions=False)
        resp = client.get("/runs")
        assert resp.status_code == 503
        assert "no eval database" in resp.text


class TestReadOnly:
    def test_storage_refuses_writes(self, seeded_db):
        import sqlite3

        storage = Storage(seeded_db, read_only=True)
        try:
            with pytest.raises(sqlite3.OperationalError):
                storage.record_run("x", "a", "c", 1, 1)
        finally:
            storage.close()


class TestAlphaValidation:
    """An alpha that disables the gate must be a 422, not a silent PASS."""

    @pytest.mark.parametrize("alpha", ["-5", "0", "1.5", "1e400"])
    def test_invalid_alpha_is_422(self, client, alpha):
        resp = client.get(f"/compare?a=baseline&b=candidate&alpha={alpha}")
        assert resp.status_code == 422, resp.text

    def test_valid_alpha_still_works(self, client):
        resp = client.get("/compare?a=baseline&b=candidate&alpha=0.01")
        assert resp.status_code == 200
        assert "GATE WOULD BLOCK" in resp.text


class TestComparisonCache:
    """The /compare bootstrap is memoized; a stale verdict must be impossible."""

    def test_repeated_requests_agree(self, client):
        first = client.get("/compare?a=baseline&b=candidate")
        second = client.get("/compare?a=baseline&b=candidate")
        assert first.status_code == second.status_code == 200
        assert ("GATE WOULD BLOCK" in first.text) == ("GATE WOULD BLOCK" in second.text)

    def test_cache_invalidates_when_database_changes(self, seeded_db, monkeypatch):
        from agent_eval import web

        monkeypatch.setenv(web.DB_ENV_VAR, seeded_db)
        client = TestClient(web.app, raise_server_exceptions=False)
        assert "GATE WOULD BLOCK" in client.get("/compare?a=baseline&b=candidate").text

        # Make candidate pass everything; the verdict must follow the new data.
        storage = Storage(seeded_db)
        try:
            storage.delete_run_results("candidate")
            for case_id in ("c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8"):
                for sample_idx in range(2):
                    storage.record_case_result(
                        run_id="candidate", case_id=case_id, passed=True, output="o",
                        assertions=[], trace_id="a" * 32, duration_ms=1.0,
                        cost_usd=0.0, sample_idx=sample_idx,
                    )
        finally:
            storage.close()

        after = client.get("/compare?a=baseline&b=candidate")
        assert "GATE WOULD BLOCK" not in after.text, "served a stale cached verdict"
        assert "GATE WOULD PASS" in after.text

    def test_different_alpha_is_a_different_cache_entry(self, client):
        assert client.get("/compare?a=baseline&b=candidate&alpha=0.01").status_code == 200
        assert client.get("/compare?a=baseline&b=candidate&alpha=0.5").status_code == 200
        assert client.get("/compare?a=baseline&b=candidate&alpha=-1").status_code == 422
