"""Check a running copy of the demo: python deploy/check_site.py http://127.0.0.1:8787"""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/")
BLOCK = "GATE WOULD BLOCK"
CHECKS = [
    # method, path, expected status, text the body must hold
    ("GET", "/", 200, "Merge blocked"),
    ("GET", "/docs", 200, "/assets/site.css?v="),
    ("GET", "/assets/site.css", 200, "body"),
    ("GET", "/assets/hero.js", 200, "canvas"),
    ("GET", "/sitemap.xml", 200, "/docs"),
    ("HEAD", "/", 200, ""),
    ("GET", "/healthz", 200, '"ok"'),
    ("GET", "/runs", 200, "candidate"),
    ("GET", "/runs/candidate", 200, "refund_before_deadline"),
    ("GET", "/calibration", 200, "Judge calibration"),
    ("GET", "/compare", 200, BLOCK),
    ("GET", "/compare?a=baseline&b=candidate", 200, BLOCK),
    ("HEAD", "/compare?a=baseline&b=candidate", 200, ""),
    ("GET", "/compare?a=candidate&b=baseline", 200, "candidate</code> → <code>baseline"),
    ("GET", "/diff?a=baseline&b=candidate", 200, "refund_ledger"),
    ("GET", "/static/base.css", 200, "body"),
    ("GET", "/compare?a=baseline&b=nope", 404, "Fisherman"),
    ("GET", "/compare?a=baseline", 404, "Fisherman"),
    ("GET", "/compare?a=baseline&b=candidate&alpha=0.0001", 404, "Fisherman"),
    ("GET", "/compare?a=..&b=runs", 404, "Fisherman"),
    ("GET", "/no-such-page", 404, "Fisherman"),
    ("POST", "/compare", 405, ""),
]

failed = 0
for method, path, status, text in CHECKS:
    request = urllib.request.Request(BASE + path, method=method, headers={"User-Agent": "fisherman-check"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            got, body, headers = response.status, response.read().decode(), response.headers
    except urllib.error.HTTPError as e:
        got, body, headers = e.code, e.read().decode(), e.headers
    problems = []
    if got != status:
        problems.append(f"status {got}, expected {status}")
    if text not in body:
        problems.append(f"{text!r} not in body")
    if "text/html" in headers.get("Content-Type", "") and len(headers.get_all("Content-Security-Policy", [])) != 1:
        problems.append("needs exactly one Content-Security-Policy")
    print(f"{'FAIL' if problems else 'ok  '} {method} {path} {'; '.join(problems)}")
    failed += bool(problems)
sys.exit(1 if failed else 0)
