"""Smoke tests for the read-only dashboard.

Every route is exercised against a real seeded DB: the templates are only
checked at render time, so an unrendered route is an untested route.
"""

from __future__ import annotations

import pytest

from fisherman.storage import Storage

fastapi = pytest.importorskip("fastapi", reason="install fisherman[web]")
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
    from fisherman import web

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

    def test_incomplete_candidate_has_no_verdict(self, client, seeded_db):
        storage = Storage(seeded_db)
        try:
            storage.delete_run_results("candidate", case_ids=["c1"])
        finally:
            storage.close()
        resp = client.get("/compare?a=baseline&b=candidate")
        assert resp.status_code == 422
        assert "case IDs differ" in resp.text
        assert "GATE WOULD PASS" not in resp.text

    @pytest.mark.parametrize("route", ["/compare", "/diff"])
    def test_without_runs_opens_the_newest_pair(self, client, route):
        resp = client.get(route, follow_redirects=False)
        assert resp.status_code == 307
        assert resp.headers["location"] == f"{route}?a=baseline&b=candidate"

    def test_one_run_is_422(self, client):
        assert client.get("/compare?a=baseline").status_code == 422

    def test_regressions_are_listed_before_unchanged_cases(self, tmp_path, monkeypatch):
        from fisherman import web

        path = str(tmp_path / "order.db")
        storage = Storage(path)
        try:
            for run_id in ("A", "B"):
                for case_id in ("aaa_same", "zzz_broken"):
                    storage.record_case_result(
                        run_id=run_id, case_id=case_id, passed=run_id == "A" or case_id == "aaa_same",
                        output="o", assertions=[], trace_id="t", duration_ms=1.0, cost_usd=0.0,
                    )
        finally:
            storage.close()
        monkeypatch.setenv(web.DB_ENV_VAR, path)
        html = TestClient(web.app).get("/compare?a=A&b=B").text
        assert html.index("zzz_broken") < html.index("aaa_same")


class TestRunDetail:
    def test_lists_failed_assertion_detail(self, client):
        resp = client.get("/runs/candidate")
        assert "substring not found" in resp.text

    def test_unknown_run_is_404(self, client):
        assert client.get("/runs/nope").status_code == 404


class TestTrace:
    def test_renders_span_waterfall(self, trace_db, monkeypatch):
        from fisherman import web

        monkeypatch.setenv(web.DB_ENV_VAR, trace_db)
        client = TestClient(web.app, raise_server_exceptions=False)
        resp = client.get(f"/trace/{1:032x}")
        assert resp.status_code == 200
        assert "case.c1" in resp.text
        assert "tool.lookup" in resp.text

    def test_unknown_trace_is_404(self, client):
        assert client.get("/trace/deadbeef").status_code == 404

    def test_trace_links_to_evaluation_and_renders_failed_assertion(self, trace_db, monkeypatch):
        from fisherman import web

        trace_id = f"{1:032x}"
        storage = Storage(trace_db)
        try:
            storage.record_case_result(
                run_id="trial", case_id="c1", passed=False, output="Refund issued.", trace_id=trace_id,
                duration_ms=1, cost_usd=0,
                assertions=[{"name": "refund_ledger", "passed": False, "detail": "expected entry, observed []"}],
            )
        finally:
            storage.close()
        monkeypatch.setenv(web.DB_ENV_VAR, trace_db)
        response = TestClient(web.app).get(f"/trace/{trace_id}")
        assert "Sample failed" in response.text
        assert "expected entry, observed []" in response.text
        assert 'href="/runs/trial"' in response.text


class TestMissingDatabase:
    def test_reports_503_not_a_crash(self, tmp_path, monkeypatch):
        from fisherman import web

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
        from fisherman import web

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

    def test_cache_sees_a_commit_that_is_still_in_the_wal(self, seeded_db):
        """The CLI holds the database open while it records, so its commits
        reach the main file only at a checkpoint."""
        from fisherman import web

        storage = Storage(seeded_db)
        try:
            before = web._db_stamp(seeded_db)
            storage.delete_run_results("candidate", case_ids=["c1"])
            assert web._db_stamp(seeded_db) != before
        finally:
            storage.close()

    def test_different_alpha_is_a_different_cache_entry(self, client):
        assert client.get("/compare?a=baseline&b=candidate&alpha=0.01").status_code == 200
        assert client.get("/compare?a=baseline&b=candidate&alpha=0.5").status_code == 200
        assert client.get("/compare?a=baseline&b=candidate&alpha=-1").status_code == 422


class TestPageChrome:
    """Accessibility and navigation affordances that are easy to silently lose."""

    @pytest.mark.parametrize(
        "path", ["/", "/runs", "/runs/baseline", "/compare?a=baseline&b=candidate",
                 "/diff?a=baseline&b=candidate", "/calibration"]
    )
    def test_has_skip_link_and_landmarks(self, client, path):
        html = client.get(path).text
        assert 'class="skip"' in html, "keyboard users need a skip-to-content link"
        assert 'id="content"' in html
        assert "<main" in html and "</main>" in html
        assert "<nav" in html

    @pytest.mark.parametrize(
        "path", ["/", "/runs", "/compare?a=baseline&b=candidate", "/calibration"]
    )
    def test_no_dead_links(self, client, path):
        html = client.get(path).text
        assert 'href="#"' not in html, "placeholder link left in the markup"

    def test_nav_marks_current_page(self, client):
        assert 'aria-current="page"' in client.get("/runs").text
        assert 'aria-current="page"' in client.get("/calibration").text

    def test_has_title_description_and_favicon(self, client):
        html = client.get("/").text
        assert "<title>" in html
        assert 'name="description"' in html
        assert 'rel="icon"' in html

    def test_templates_fully_render(self, client):
        """An unrendered {{ }} means a template variable was renamed away."""
        for path in ["/", "/runs", "/runs/candidate", "/compare?a=baseline&b=candidate",
                     "/diff?a=baseline&b=candidate", "/calibration"]:
            html = client.get(path).text
            assert "{{" not in html and "{%" not in html, f"unrendered jinja in {path}"


class TestHttpBehaviour:
    @pytest.mark.parametrize("path", ["/", "/runs", "/runs/baseline", "/calibration", "/healthz"])
    def test_head_works(self, client, path):
        """The production proxy and uptime monitors send HEAD."""
        assert client.head(path).status_code == 200

    def test_security_headers_on_every_response(self, client):
        for path in ("/", "/runs/nope", "/static/base.css"):
            headers = client.get(path).headers
            assert "script-src 'self'" in headers["content-security-policy"]
            assert headers["x-content-type-options"] == "nosniff"

    def test_pages_need_no_inline_script(self, client):
        """The policy blocks inline scripts, so a template must not add one."""
        import re

        for path in ("/", "/runs", "/compare?a=baseline&b=candidate"):
            assert not re.search(r"<script(?![^>]*\bsrc=)|\son[a-z]+=", client.get(path).text)

    def test_health_reports_a_missing_database(self, tmp_path, monkeypatch):
        from fisherman import web

        monkeypatch.setenv(web.DB_ENV_VAR, str(tmp_path / "absent.db"))
        resp = TestClient(web.app).get("/healthz")
        assert (resp.status_code, resp.json()) == (503, {"status": "unavailable"})

    def test_malformed_query_renders_the_error_page(self, client):
        resp = client.get("/compare?a=baseline&b=candidate&alpha=abc")
        assert resp.status_code == 422
        assert "<html" in resp.text and "alpha" in resp.text


class TestAwkwardIds:
    def test_reserved_characters_survive_every_link(self, tmp_path, monkeypatch):
        import html
        import re

        from fisherman import web

        path = str(tmp_path / "ids.db")
        storage = Storage(path)
        ids = ("feat/a&b=c", "feat/a#2?")
        try:
            for run_id in ids:
                storage.record_case_result(
                    run_id=run_id, case_id="c 1/x", passed=run_id == ids[0], output="o", assertions=[],
                    trace_id="t", duration_ms=1.0, cost_usd=0.0,
                )
                storage.record_run(run_id, "m:a", "c.yaml", 1, 1)
        finally:
            storage.close()
        monkeypatch.setenv(web.DB_ENV_VAR, path)
        client = TestClient(web.app)
        for page in ("/", "/runs", "/compare", "/diff"):
            body = client.get(page).text
            links = {html.unescape(h) for h in re.findall(r'href="(/(?:runs/|compare\?|diff\?)[^"]*)"', body)}
            assert links, page
            for link in links:
                assert client.get(link).status_code == 200, f"{page} links to {link}"


class TestErrorPages:
    def test_404_renders_html_for_browsers(self, client):
        resp = client.get("/runs/nope")
        assert resp.status_code == 404
        assert "<html" in resp.text
        assert "Not found" in resp.text

    def test_404_stays_json_for_api_clients(self, client):
        resp = client.get("/runs/nope", headers={"accept": "application/json"})
        assert resp.status_code == 404
        assert resp.json()["detail"].startswith("no results for run")

    def test_missing_database_page_shows_recovery_command(self, tmp_path, monkeypatch):
        from fisherman import web

        monkeypatch.setenv(web.DB_ENV_VAR, str(tmp_path / "absent.db"))
        client = TestClient(web.app, raise_server_exceptions=False)
        resp = client.get("/runs")
        assert resp.status_code == 503
        assert "fisherman run" in resp.text, "a dead end should say how to fix it"


class TestEmptyStates:
    def test_empty_database_explains_what_to_do(self, tmp_path, monkeypatch):
        from fisherman import web

        path = str(tmp_path / "empty.db")
        Storage(path).close()  # schema only, no rows
        monkeypatch.setenv(web.DB_ENV_VAR, path)
        client = TestClient(web.app, raise_server_exceptions=False)
        html = client.get("/runs").text
        assert "No runs recorded yet" in html
        assert "fisherman run" in html

    def test_no_calibrations_explains_what_to_do(self, tmp_path, monkeypatch):
        from fisherman import web

        path = str(tmp_path / "empty2.db")
        Storage(path).close()
        monkeypatch.setenv(web.DB_ENV_VAR, path)
        client = TestClient(web.app, raise_server_exceptions=False)
        html = client.get("/calibration").text
        assert "No calibrations recorded" in html
        assert "fisherman calibrate" in html


class TestUnderpoweredWarning:
    def test_small_suite_warns_on_compare_page(self, tmp_path, monkeypatch):
        from fisherman import web

        path = str(tmp_path / "small.db")
        storage = Storage(path)
        try:
            for run_id, passing in (("A", True), ("B", False)):
                for case_id in ("c1", "c2", "c3"):
                    storage.record_case_result(
                        run_id=run_id, case_id=case_id, passed=passing, output="o",
                        assertions=[], trace_id="t" * 32, duration_ms=1.0, cost_usd=0.0,
                    )
                total, passed = storage.run_totals(run_id)
                storage.record_run(run_id, "m:a", "c.yaml", total, passed)
        finally:
            storage.close()

        monkeypatch.setenv(web.DB_ENV_VAR, path)
        client = TestClient(web.app, raise_server_exceptions=False)
        html = client.get("/compare?a=A&b=B").text
        assert "GATE CANNOT BLOCK" in html
        assert "GATE WOULD BLOCK" not in html
        assert "GATE WOULD PASS" not in html, "green would hide that nothing was gated"

    def test_adequate_suite_has_no_warning(self, client):
        html = client.get("/compare?a=baseline&b=candidate").text
        assert "GATE CANNOT BLOCK" not in html


class TestIndexShowsData:
    """The home page must report this database's state, not a static pitch."""

    def test_shows_latest_verdict_when_runs_exist(self, client):
        html = client.get("/").text
        assert "Latest gate result" in html
        assert "GATE WOULD BLOCK" in html
        assert "Recent runs" in html
        assert 'id="signal-field"' in html
        assert 'href="/compare?a=baseline&amp;b=candidate"' in html

    def test_landing_assets_are_served(self, client):
        for name in ("base.css", "landing.css", "signal.js", "geist-latin.woff2"):
            assert client.get(f"/static/{name}").status_code == 200

    def test_falls_back_to_explainer_when_empty(self, tmp_path, monkeypatch):
        from fisherman import web

        path = str(tmp_path / "blank.db")
        Storage(path).close()
        monkeypatch.setenv(web.DB_ENV_VAR, path)
        client = TestClient(web.app, raise_server_exceptions=False)
        html = client.get("/").text
        assert "No runs in this database yet" in html
        assert "fisherman run" in html

    def test_index_survives_a_missing_database(self, tmp_path, monkeypatch):
        from fisherman import web

        monkeypatch.setenv(web.DB_ENV_VAR, str(tmp_path / "gone.db"))
        client = TestClient(web.app, raise_server_exceptions=False)
        assert client.get("/").status_code == 200
