"""Read-only web dashboard over a recorded eval database.

Renders what the CLI computes — the comparison verdict on /compare is produced
by the same `compare_runs` the merge gate uses, so the browser cannot disagree
with CI.

Deliberately read-only: the DB opens with mode=ro and there is no route that
accepts a cases file. `command_exit` assertions run shell commands by design,
so user-submitted cases on a public host would be remote code execution.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import urllib.parse
from functools import lru_cache, partial
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from .compare import DEFAULT_ALPHA, Comparison, compare_runs
from .diff import diff_runs, failure_counts, span_depths
from .storage import Storage

logger = logging.getLogger(__name__)

DB_ENV_VAR = "FISHERMAN_DB"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

app = FastAPI(title="fisherman", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

# FastAPI answers HEAD with 405 unless asked, which fails uptime monitors and
# link previews on pages that work fine.
_route = partial(app.api_route, methods=["GET", "HEAD"], response_class=HTMLResponse)

# Agent output is untrusted and rendered on these pages. Autoescaping is the
# defence; this keeps a missed escape from loading or sending anything.
# Templates position waterfall bars with style attributes, hence unsafe-inline.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';"
        " font-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def db_path() -> str:
    return os.environ.get(DB_ENV_VAR, "eval.db")


def _storage() -> Storage:
    path = db_path()
    if not Path(path).exists():
        # The path goes to the log, not the response: the container binds
        # 0.0.0.0, so a 503 body is readable by anyone who can reach the port
        # and should not disclose server filesystem layout.
        logger.warning("no eval database at %r; set $%s or run the CLI first", path, DB_ENV_VAR)
        raise HTTPException(
            status_code=503,
            detail=f"no eval database available; set ${DB_ENV_VAR} or run the CLI first",
        )
    return Storage(path, read_only=True)


@lru_cache(maxsize=128)
def _cached_comparison(db: str, stamp: tuple, a: str, b: str, alpha: float) -> Comparison:
    """Memoized comparison.

    paired_bootstrap is 10k pure-Python resamples and ~97% of this page's cost,
    but it is deterministic (seed=0), so the same inputs always give the same
    verdict. `stamp` (see _db_stamp) is unused in the body and exists only to
    make the cache self-invalidate when the database changes, so pointing
    FISHERMAN_DB at a DB the CLI is still writing cannot serve a stale verdict.
    """
    storage = Storage(db, read_only=True)
    try:
        return compare_runs(storage, a, b, alpha=alpha)
    finally:
        storage.close()


def _db_stamp(path: str) -> tuple:
    """Changes whenever the database does.

    In WAL mode a commit lands in the -wal file and leaves the main file alone
    until a checkpoint, so the main file on its own says nothing changed.
    """
    stamp = []
    for file in (path, f"{path}-wal"):
        try:
            st = os.stat(file)
            stamp.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            stamp.append((0, 0))
    return tuple(stamp)


def _pair_or_redirect(
    storage: Storage, route: str, a: str | None, b: str | None
) -> tuple[str, str] | RedirectResponse:
    """The two runs a page is about; without any, go to the newest pair."""
    if a and b:
        return a, b
    if a or b:
        raise HTTPException(status_code=422, detail="name both runs: ?a=<baseline>&b=<candidate>")
    runs = storage.list_runs()
    if len(runs) < 2:
        raise HTTPException(status_code=404, detail="record two runs of the same suite to compare them")
    query = urllib.parse.urlencode({"a": runs[1]["run_id"], "b": runs[0]["run_id"]})
    return RedirectResponse(f"{route}?{query}", status_code=307)


def _page(request: Request, template: str, **ctx) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, template, ctx)


_HEADINGS = {
    404: "Not found",
    422: "Invalid request",
    503: "Database unavailable",
}


@app.exception_handler(StarletteHTTPException)
def html_error(request: Request, exc: StarletteHTTPException):
    """Render errors as a page, not raw JSON.

    A browser hitting a stale run id should get something navigable. Clients
    that ask for JSON still get JSON, so the detail stays machine-readable.
    """
    detail = str(exc.detail)
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"detail": detail}, status_code=exc.status_code)
    return TEMPLATES.TemplateResponse(
        request,
        "error.html",
        {
            "status": exc.status_code,
            "heading": _HEADINGS.get(exc.status_code, "Something went wrong"),
            "detail": detail,
        },
        status_code=exc.status_code,
    )


@app.exception_handler(RequestValidationError)
def invalid_query(request: Request, exc: RequestValidationError):
    """A malformed query (?alpha=abc) gets the same error page as everything else."""
    detail = "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors())
    return html_error(request, HTTPException(status_code=422, detail=detail))


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz() -> JSONResponse:
    """Whether the dashboard can read its database, for container health checks."""
    try:
        storage = _storage()
        try:
            storage.list_runs()
        finally:
            storage.close()
    except (HTTPException, sqlite3.Error):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})


@_route("/")
def index(request: Request) -> HTMLResponse:
    """Render the benchmark landing page and a view of the latest recorded runs."""
    path = db_path()
    if not Path(path).exists():
        return _page(request, "index.html", runs=[], latest=None)
    storage = Storage(path, read_only=True)
    try:
        runs = storage.list_runs()
        latest = None
        if len(runs) >= 2:
            # newest against the next-newest: the comparison you most likely want
            try:
                latest = _cached_comparison(path, _db_stamp(path), runs[1]["run_id"], runs[0]["run_id"], DEFAULT_ALPHA)
            except (LookupError, ValueError):
                latest = None
        return _page(request, "index.html", runs=runs, latest=latest)
    finally:
        storage.close()


@_route("/runs")
def runs(request: Request) -> HTMLResponse:
    storage = _storage()
    try:
        return _page(request, "runs.html", runs=storage.list_runs())
    finally:
        storage.close()


@_route("/runs/{run_id:path}")
def run_detail(request: Request, run_id: str) -> HTMLResponse:
    storage = _storage()
    try:
        rows = storage.get_run_results(run_id)
        if not rows:
            raise HTTPException(status_code=404, detail=f"no results for run {run_id!r}")
        # Group samples under their case so pass^k is visible as "2/5 samples".
        cases: dict[str, dict] = {}
        for r in rows:
            c = cases.setdefault(
                r["case_id"],
                {"case_id": r["case_id"], "samples": [], "cost_usd": 0.0, "duration_ms": 0.0},
            )
            c["samples"].append(r)
            c["cost_usd"] += r["cost_usd"]
            c["duration_ms"] += r["duration_ms"]
        for c in cases.values():
            n = len(c["samples"])
            n_ok = sum(1 for s in c["samples"] if s["passed"])
            c["n_samples"] = n
            c["n_passed"] = n_ok
            c["pass_rate"] = n_ok / n if n else 0.0
            c["passed"] = n_ok == n
            # The same assertion usually fails in every sample; say so once.
            c["failures"] = [
                {"name": name, "count": count, "detail": detail}
                for name, (count, detail) in failure_counts(c["samples"]).items()
            ]
        return _page(
            request,
            "run_detail.html",
            run=storage.get_run(run_id),
            run_id=run_id,
            cases=sorted(cases.values(), key=lambda c: (c["passed"], c["case_id"])),
        )
    finally:
        storage.close()


@_route("/compare")
def compare(
    request: Request, a: str | None = None, b: str | None = None, alpha: float = DEFAULT_ALPHA
) -> Response:
    storage = _storage()
    try:
        pair = _pair_or_redirect(storage, "/compare", a, b)
        if isinstance(pair, RedirectResponse):
            return pair
        runs = storage.list_runs()
    finally:
        storage.close()
    try:
        cmp = _cached_comparison(db_path(), _db_stamp(db_path()), *pair, alpha)
    except ValueError as e:  # alpha outside (0, 1), or runs that cannot be paired
        raise HTTPException(status_code=422, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return _page(request, "compare.html", cmp=cmp, pair=pair, runs=runs)


@_route("/diff")
def diff(request: Request, a: str | None = None, b: str | None = None) -> Response:
    storage = _storage()
    try:
        pair = _pair_or_redirect(storage, "/diff", a, b)
        if isinstance(pair, RedirectResponse):
            return pair
        diffs = diff_runs(storage, *pair)
        if not diffs:
            raise HTTPException(status_code=404, detail=f"runs {pair[0]!r} and {pair[1]!r} share no cases")
        return _page(
            request,
            "diff.html",
            run_a=pair[0],
            run_b=pair[1],
            pair=pair,
            runs=storage.list_runs(),
            # Cases that got worse first: that is what the reader came for.
            changed=sorted(
                (d for d in diffs if d.changed), key=lambda d: (d.pass_rate_b - d.pass_rate_a, d.case_id)
            ),
            total=len(diffs),
        )
    finally:
        storage.close()


@_route("/trace/{trace_id}")
def trace(request: Request, trace_id: str) -> HTMLResponse:
    storage = _storage()
    try:
        spans = storage.get_spans(trace_id)
        if not spans:
            raise HTTPException(status_code=404, detail=f"no spans for trace {trace_id!r}")
        # Waterfall geometry: offset and width as percentages of total span.
        t0 = min(s["start_time"] for s in spans)
        t1 = max(s["end_time"] for s in spans)
        total = max(t1 - t0, 1)
        depths = span_depths(spans)
        rows = []
        for s in spans:
            rows.append(
                {
                    "name": s["name"],
                    "depth": depths[s["span_id"]],
                    "status": s["status"],
                    "duration_ms": (s["end_time"] - s["start_time"]) / 1e6,
                    "offset_pct": (s["start_time"] - t0) / total * 100,
                    "width_pct": max((s["end_time"] - s["start_time"]) / total * 100, 0.5),
                    "tool": s["attributes"].get("tool.name"),
                    "attributes": json.dumps(s["attributes"], ensure_ascii=False, indent=2),
                }
            )
        return _page(
            request,
            "trace.html",
            trace_id=trace_id,
            spans=rows,
            total_ms=total / 1e6,
            result=storage.get_trace_result(trace_id),
        )
    finally:
        storage.close()


@_route("/calibration")
def calibration(request: Request) -> HTMLResponse:
    storage = _storage()
    try:
        return _page(request, "calibration.html", calibrations=storage.list_calibrations())
    finally:
        storage.close()
