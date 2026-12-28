# Release checklist

Fisherman can be installed from a checkout and run locally with the CLI or
Docker. The [quickstart](README.md#-quickstart) exercises both a passing baseline
and a deliberately regressed candidate without API keys.

## Repository setup

- Merge the reviewed release changes and confirm that the GitHub Actions jobs pass.
- Enable private vulnerability reporting (Settings, Security), which
  [SECURITY.md](SECURITY.md) points to.
- To gate merges, configure `regression-gate` as a required check on the target branch.
- For a real agent, replay representative cases from past incidents and use
  the same fixtures and sample counts for both revisions. At the default
  significance level, the statistical gate can only block with at least six
  one-directional flips. Critical individual assertions can also run as a
  dedicated required check.

## Public release

- Follow the [publishing guide](docs/PUBLISHING.md) to configure the maintainer's
  PyPI Trusted Publisher and release `0.4.0` as `fisherman-agent-eval`.
- A hosted dashboard demo is optional. The [deployment guide](docs/DEPLOY.md)
  describes how to run the read-only demo container.
