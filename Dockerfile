# Read-only demo of the dashboard: the eval database is generated at build time
# by the offline retail benchmark, so the image needs no API keys, no volume and no
# migrations, and the running container never writes.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
COPY examples/ examples/
COPY benchmarks/retail/ benchmarks/retail/
# Not editable: an image wants the package in site-packages, not an egg-link
# that needs setuptools at runtime. Generous timeout/retries because a slow or
# flaky package index is the most common build failure.
RUN pip install --no-cache-dir --timeout 120 --retries 10 ".[web]"

# Seed the same missing-refund case study shown on the landing page.
RUN set -eu; \
    python -m benchmarks.retail --out /tmp/retail-demo --regression-id candidate; \
    mv /tmp/retail-demo/retail.db demo.db; \
    python -m fisherman.cli calibrate --golden examples/golden.yaml \
        --judge-backend stub --db demo.db; \
    status=0; \
    python -m fisherman.cli compare baseline candidate --db demo.db || status=$?; \
    test "$status" -eq 2

# The CLI writes in WAL mode, which needs to create a -shm file beside the
# database — impossible for a reader that cannot write the directory. This
# artifact is never written again, so checkpoint the WAL into the main file and
# drop back to a rollback journal; otherwise every page 500s under a non-root
# user or a read-only filesystem.
RUN python -c "import sqlite3; c = sqlite3.connect('demo.db'); \
    c.execute('PRAGMA wal_checkpoint(TRUNCATE)'); \
    c.execute('PRAGMA journal_mode=delete'); c.close()" \
 && rm -f demo.db-wal demo.db-shm

# Drop root. No chown: the dashboard only ever reads, and demo.db is
# world-readable already, so leaving /app root-owned means a compromised
# process cannot rewrite the application code or the database it serves.
RUN useradd --create-home --uid 10001 fisherman
USER fisherman

ENV FISHERMAN_DB=/app/demo.db
EXPOSE 8080
# Probes the database as well as the server. python, because slim has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD \
    python -c "import os, urllib.request as u; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8080') + '/healthz', timeout=4)"
CMD ["sh", "-c", "exec uvicorn fisherman.web:app --host 0.0.0.0 --port ${PORT:-8080}"]
