# Packaging and publishing

The distribution name is `fisherman-agent-eval`. The command and import are
both `fisherman`. PyPI already has an unrelated distribution named
[`fisherman`](https://pypi.org/project/fisherman/).

## Install

```bash
python -m pip install "fisherman-agent-eval[web]"
# or the latest unreleased code
python -m pip install "fisherman-agent-eval[web] @ git+https://github.com/AIZEN-Hado/Fisherman"
```

Pin a version for reproducible installs. From
a checkout, `python -m pip install -e ".[web]"` installs the local changes.
The optional extras are `web` for the dashboard and `llm` for LiteLLM.

## Verify release artifacts

From a clean checkout with `build` and `twine` installed:

```bash
python -m build
python -m twine check --strict dist/*
```

The `package` job in CI does the same on every pull request and runs the
installed wheel outside the checkout. To repeat it by hand, install the wheel in
a fresh virtual environment. For version `0.5.1`:

```bash
python -m venv .venv-release
.venv-release/bin/python -m pip install "dist/fisherman_agent_eval-0.5.1-py3-none-any.whl[web]"
.venv-release/bin/fisherman --version
```

Run the [offline regression demo](../README.md#-quickstart) with that environment
active. It should classify the bundled candidate as a significant regression
and exit `2`.

## Publish with GitHub Actions

1. A maintainer configures a [pending PyPI Trusted Publisher](https://pypi.org/manage/account/publishing/)
   for project `fisherman-agent-eval`, owner `AIZEN-Hado`, repository `Fisherman`,
   workflow `release.yml`, and environment `pypi`.
2. Configure the `pypi` GitHub environment with the repository's release approvals.
   Merge the reviewed release commit and check that its CI passes.
3. Tag that commit with the matching version, `v0.5.1` for this release, and
   push the tag. [The release workflow](../.github/workflows/release.yml)
   validates the version, checks the wheel and source distribution, and
   publishes through Trusted Publishing.
4. Verify the release on PyPI and test `python -m pip install fisherman-agent-eval`
   in a clean environment. PyPI version numbers cannot be reused after publishing.
