# Read-only demo of the dashboard: the eval database is generated at build time
# by the offline toy agents, so the image needs no API keys, no volume and no
# migrations, and the running container never writes.
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
COPY examples/ examples/
# Not editable: an image wants the package in site-packages, not an egg-link
# that needs setuptools at runtime. Generous timeout/retries because a slow or
# flaky package index is the most common build failure.
RUN pip install --no-cache-dir --timeout 120 --retries 10 ".[web]"

# `python -m` (not the agent-eval script) so WORKDIR lands on sys.path and
# `examples.*` resolves — examples/ is not an installed package.
# Trailing `test -s`: run/simulate exit non-zero when cases fail, and the
# regressed and leaky agents are meant to fail. The DB is the artifact.
RUN python -m agent_eval.cli run --cases examples/cases.yaml \
        --agent examples.toy_agent:agent --judge-backend stub \
        --samples 5 --run-id baseline --db demo.db; \
    python -m agent_eval.cli run --cases examples/cases.yaml \
        --agent examples.toy_agent_regressed:agent --judge-backend stub \
        --samples 5 --run-id candidate --db demo.db; \
    python -m agent_eval.cli simulate --scenarios examples/scenarios.yaml \
        --agent examples.toy_chat_agent:agent --judge-backend stub \
        --samples 3 --run-id baseline --db demo.db; \
    python -m agent_eval.cli simulate --scenarios examples/scenarios.yaml \
        --agent examples.toy_chat_agent_leaky:agent --judge-backend stub \
        --samples 3 --run-id candidate --db demo.db; \
    python -m agent_eval.cli calibrate --golden examples/golden.yaml \
        --judge-backend stub --db demo.db; \
    test -s demo.db

ENV AGENT_EVAL_DB=/app/demo.db
EXPOSE 8080
CMD ["sh", "-c", "uvicorn agent_eval.web:app --host 0.0.0.0 --port ${PORT:-8080}"]
