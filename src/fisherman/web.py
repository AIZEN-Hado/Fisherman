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
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from .compare import Comparison, compare_runs
from .diff import diff_runs
from .storage import Storage

logger = logging.getLogger(__name__)

DB_ENV_VAR = "FISHERMAN_DB"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

app = FastAPI(title="fisherman", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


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
    verdict. `stamp` is the DB's (mtime, size): it is unused in the body and
    exists only to make the cache self-invalidate when the database changes, so
    pointing FISHERMAN_DB at a DB the CLI is still writing cannot serve a stale
    verdict.
    """
    storage = Storage(db, read_only=True)
    try:
        return compare_runs(storage, a, b, alpha=alpha)
    finally:
        storage.close()


def _db_stamp(path: str) -> tuple:
    st = Path(path).stat()
    return (st.st_mtime_ns, st.st_size)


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


@app.get("/", response_class=HTMLResponse)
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
                latest = _cached_comparison(path, _db_stamp(path), runs[1]["run_id"], runs[0]["run_id"], 0.05)
            except (LookupError, ValueError):
                latest = None
        return _page(request, "index.html", runs=runs, latest=latest)
    finally:
        storage.close()


@app.get("/runs", response_class=HTMLResponse)
def runs(request: Request) -> HTMLResponse:
    storage = _storage()
    try:
        return _page(request, "runs.html", runs=storage.list_runs())
    finally:
        storage.close()


@app.get("/runs/{run_id}", response_class=HTMLResponse)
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
            c["failures"] = [
                a
                for s in c["samples"]
                for a in s["assertions"]
                if not a["passed"]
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


@app.get("/compare", response_class=HTMLResponse)
def compare(request: Request, a: str, b: str, alpha: float = 0.05) -> HTMLResponse:
    _storage().close()  # surfaces the 503 when the database is absent
    try:
        cmp = _cached_comparison(db_path(), _db_stamp(db_path()), a, b, alpha)
    except ValueError as e:  # alpha outside (0, 1)
        raise HTTPException(status_code=422, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return _page(request, "compare.html", cmp=cmp)


@app.get("/diff", response_class=HTMLResponse)
def diff(request: Request, a: str, b: str) -> HTMLResponse:
    storage = _storage()
    try:
        diffs = diff_runs(storage, a, b)
        if not diffs:
            raise HTTPException(status_code=404, detail=f"runs {a!r} and {b!r} share no cases")
        return _page(
            request,
            "diff.html",
            run_a=a,
            run_b=b,
            changed=[d for d in diffs if d.changed],
            total=len(diffs),
        )
    finally:
        storage.close()


@app.get("/trace/{trace_id}", response_class=HTMLResponse)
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
        rows = []
        for s in spans:
            rows.append(
                {
                    "name": s["name"],
                    "depth": 0 if s["parent_span_id"] is None else 1,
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


@app.get("/calibration", response_class=HTMLResponse)
def calibration(request: Request) -> HTMLResponse:
    storage = _storage()
    try:
        return _page(request, "calibration.html", calibrations=storage.list_calibrations())
    finally:
        storage.close()
