"""Pre-render the read-only demo dashboard into static files.

    python deploy/build_site.py [output-dir]    # default: site/

The demo database never changes after it is built, so every page can be rendered
once by the real FastAPI app and served as a file. The pages are therefore the
ones `fisherman serve` shows, verdict included. deploy/worker.mjs maps the two
routes that take query parameters to their files.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PAIR_ROUTES = ("/compare", "/diff")


def seed(workdir: Path) -> Path:
    """Record the offline retail benchmark, and refuse a demo that does not block."""

    def run(*args: str) -> int:
        return subprocess.run([sys.executable, "-m", *args], cwd=ROOT).returncode

    out = workdir / "retail"
    db = out / "retail.db"
    if run("benchmarks.retail", "--out", str(out), "--regression-id", "candidate") != 0:
        raise SystemExit("the retail benchmark failed")
    if run("fisherman.cli", "calibrate", "--golden", "examples/golden.yaml", "--judge-backend", "stub",
           "--db", str(db)) != 0:
        raise SystemExit("calibration failed")
    if run("fisherman.cli", "compare", "baseline", "candidate", "--db", str(db)) != 2:
        raise SystemExit("the gate no longer blocks the broken refund tool")
    return db


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.found += [v for k, v in attrs if k in ("href", "src") and v and v.startswith("/")]


def file_for(url: str) -> str:
    """Where a page lives. Cloudflare serves /runs from runs.html by itself."""
    parts = urlsplit(url)
    if parts.path in PAIR_ROUTES:
        query = parse_qs(parts.query)
        pair = [query["a"][0], query["b"][0]] if query else ["latest"]
        if not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in pair):
            raise SystemExit(f"run id cannot be used as a file name: {url}")
        return f"{parts.path[1:]}/{'/'.join(pair)}.html"
    return "index.html" if parts.path == "/" else f"{parts.path[1:]}.html"


def render(out: Path) -> int:
    from fastapi.testclient import TestClient

    from fisherman.storage import Storage
    from fisherman.web import SECURITY_HEADERS, app, db_path

    storage = Storage(db_path(), read_only=True)
    runs = [r["run_id"] for r in storage.list_runs()]
    storage.close()

    client = TestClient(app)
    queue = ["/", *PAIR_ROUTES, *(f"{r}?a={a}&b={b}" for r in PAIR_ROUTES for a in runs for b in runs)]
    seen: set[str] = set()
    while queue:
        url = queue.pop()
        if url in seen or url.startswith("/static/"):
            continue
        seen.add(url)
        response = client.get(url)
        if response.status_code != 200:
            raise SystemExit(f"{url} answered {response.status_code}")
        target = out / file_for(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(response.text, encoding="utf-8")
        links = _Links()
        links.feed(response.text)
        queue += [link.partition("#")[0] for link in links.found]

    missing = client.get("/no-such-page")
    (out / "404.html").write_text(missing.text, encoding="utf-8")
    shutil.copytree(ROOT / "src/fisherman/static", out / "static")
    headers = "".join(f"  {name}: {value}\n" for name, value in SECURITY_HEADERS.items())
    (out / "_headers").write_text(f"/*\n{headers}", encoding="utf-8")
    return len(seen)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "site").resolve()
    if out.exists():
        if any(out.iterdir()) and not (out / "_headers").is_file():
            raise SystemExit(f"{out} exists and is not a previous build; not replacing it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FISHERMAN_DB"] = str(seed(Path(tmp)))
        print(f"{render(out)} pages -> {out}")


if __name__ == "__main__":
    main()
