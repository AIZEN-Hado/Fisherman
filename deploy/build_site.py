"""Build fisherman.fizzmoth.dev: the product site and a read-only demo dashboard.

    python deploy/build_site.py [output-dir]    # default: site/

The product site is website/, filled in with the recorded benchmark results.

The demo database never changes after it is built, so every page can be rendered
once by the real FastAPI app and served as a file. The pages are therefore the
ones `fisherman serve` shows, verdict included. deploy/worker.mjs maps the two
routes that take query parameters to their files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PAIR_ROUTES = ("/compare", "/diff")
ORIGIN = "https://fisherman.fizzmoth.dev"
RESULTS = ROOT / "benchmarks/retail/results/qwen-32b"
CONDITIONS = {"repeat": "repeat", "prompt": "prompt-revision", "tool": "tool-regression"}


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


def themed(html: str) -> str:
    """Give the demo dashboard the product site's dark look and logo."""
    html = html.replace("<html", '<html data-theme="dark"', 1)
    return html.replace("</head>", '<link rel="stylesheet" href="/assets/demo.css">\n</head>', 1)


def render(out: Path) -> int:
    from fastapi.testclient import TestClient

    from fisherman.storage import Storage
    from fisherman.web import SECURITY_HEADERS, app, db_path

    storage = Storage(db_path(), read_only=True)
    runs = [r["run_id"] for r in storage.list_runs()]
    storage.close()

    client = TestClient(app)
    queue = [*PAIR_ROUTES, *(f"{r}?a={a}&b={b}" for r in PAIR_ROUTES for a in runs for b in runs)]
    seen: set[str] = set()
    while queue:
        url = queue.pop()
        # "/" is the product site here, not the dashboard's own front page.
        if url in seen or url == "/" or url.startswith("/static/"):
            continue
        seen.add(url)
        response = client.get(url)
        if response.status_code != 200:
            raise SystemExit(f"{url} answered {response.status_code}")
        target = out / file_for(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(themed(response.text), encoding="utf-8")
        links = _Links()
        links.feed(response.text)
        queue += [link.partition("#")[0] for link in links.found]

    missing = client.get("/no-such-page")
    (out / "404.html").write_text(themed(missing.text), encoding="utf-8")
    shutil.copytree(ROOT / "src/fisherman/static", out / "static")
    headers = "".join(f"  {name}: {value}\n" for name, value in SECURITY_HEADERS.items())
    (out / "_headers").write_text(f"/*\n{headers}", encoding="utf-8")
    return len(seen)


def benchmark() -> dict:
    """Every test and verdict the home page shows, from the recorded results."""
    passed: dict[str, dict[str, bool]] = defaultdict(lambda: defaultdict(lambda: True))
    for line in (RESULTS / "trials.jsonl").read_text(encoding="utf-8").splitlines():
        trial = json.loads(line)
        passed[trial["case_id"]][trial["run_id"]] &= bool(trial["passed"])
    summary = json.loads((RESULTS / "summary.json").read_text(encoding="utf-8"))

    def state(case: dict[str, bool], run: str) -> str:
        return {(1, 1): "ok", (0, 0): "bad", (1, 0): "lost", (0, 1): "won"}[case["baseline"], case[run]]

    # Scatter the tests over a 9 x 4 grid (6 x 6 on phones), the same way in every build.
    school = []
    for n, (name, case) in enumerate(passed.items()):
        slot = n * 23 % 36
        column, row = slot % 9, slot // 9
        school.append({
            "name": name,
            "x": round(column * 11 + (row % 2) * 3 + n * 7 % 3, 1),
            "y": row * 25 + n * 5 % 6 + 2,
            "mx": round(slot % 6 * 16.4 + slot // 6 % 2 * 3 + n * 7 % 2, 1),
            "my": slot // 6 * 16.5 + n * 5 % 3,
            **{key: state(case, run) for key, run in CONDITIONS.items()},
        })
    results = {}
    for key, run in CONDITIONS.items():
        c = summary["comparisons"][run]
        worse, better = c["regression_flips"], c["improvement_flips"]
        results[key] = {
            "exit_code": c["exit_code"], "p": f"{c['p_value']:.2g}",
            "text": f"{worse} tests stopped passing and {better} started." if worse or better
            else "Every test gave the same result.",
        }
    return {"school": school, "results": results}


def render_product_site(out: Path) -> None:
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    source = ROOT / "website"
    env = Environment(loader=FileSystemLoader(source), autoescape=True, undefined=StrictUndefined)
    pages = {"index.html": "/", "docs.html": "/docs"}
    context = {"origin": ORIGIN, "repo": "https://github.com/AIZEN-Hado/Fisherman", **benchmark()}
    for name, path in pages.items():
        (out / name).write_text(env.get_template(name).render(path=path, **context), encoding="utf-8")
    shutil.copytree(source / "assets", out / "assets")
    urls = "".join(f"<url><loc>{ORIGIN}{path}</loc></url>" for path in pages.values())
    (out / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n', encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {ORIGIN}/sitemap.xml\n", encoding="utf-8")


def fingerprint(out: Path) -> None:
    """Put a hash of each file in its address, so a cached copy never meets a newer page."""
    def stamp(match: re.Match[str]) -> str:
        file = out / match[0].lstrip("/")
        return f"{match[0]}?v={hashlib.sha256(file.read_bytes()).hexdigest()[:10]}" if file.is_file() else match[0]

    # Stylesheets first: their own hash has to cover the addresses inside them.
    for page in [*out.glob("assets/*.css"), *out.rglob("*.html")]:
        text = page.read_text(encoding="utf-8")
        page.write_text(re.sub(r"/(?:assets|static)/[\w.-]+", stamp, text), encoding="utf-8")


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "site").resolve()
    if out.exists():
        if any(out.iterdir()) and not (out / "_headers").is_file():
            raise SystemExit(f"{out} exists and is not a previous build; not replacing it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FISHERMAN_DB"] = str(seed(Path(tmp)))
        print(f"{render(out)} demo pages -> {out}")
    render_product_site(out)
    fingerprint(out)


if __name__ == "__main__":
    main()
