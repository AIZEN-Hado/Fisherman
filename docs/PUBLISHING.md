# Publishing — the install gap, and how to close it

## The blocker is the name, not the tooling

`fisherman` is **already taken on PyPI** by an unrelated project:

```
$ curl -s https://pypi.org/pypi/fisherman/json
  version:  0.1.55
  summary:  Agent evaluation toolkit
  releases: 54
```

PyPI names are first-come and permanent. `pip install fisherman` will install
someone else's package forever, and `twine upload` with `name = "fisherman"`
will be rejected with `403 The user ... isn't allowed to upload to project`.

Everything else is ready: the package builds, the wheel carries all 8 templates,
the release workflow is wired for Trusted Publishing, and the version is tagged
0.2.0. Only the name blocks it.

## Status: renamed to `fisherman`

Done. `pyproject.toml` declares `name = "fisherman"`, the import package
is still `fisherman`, and the console script is still `fisherman`. `python -m build` and `twine check` both pass. What remains is yours: configure
Trusted Publishing and push a `v0.2.0` tag.

## Step 1 — pick an available name (for reference)

Checked against PyPI at the time of writing:

| Name | Status |
|---|---|
| `fisherman` | **taken** (0.1.55, unrelated) |
| `fisherman-harness` | **taken** |
| `fisherman` | **chosen** |
| `fisherman-ci` | available |
| `llm-fisherman` | available |
| `agent-regression-eval` | available |
| `agenteval` | available |

`fisherman` is the recommendation: the gate *is* the product, and it reads
naturally in the one command that matters (`fisherman compare`).

Re-check before committing to one — availability changes:

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://pypi.org/pypi/YOUR-NAME/json
# 404 = available, 200 = taken
```

## Step 2 — rename

Only the distribution name changes. The import package stays `fisherman`, so
no code, no imports and no docs examples need touching.

In `pyproject.toml`:

```toml
[project]
name = "fisherman"        # was fisherman

[project.scripts]
fisherman = "fisherman.cli:main"   # keep the short command name
```

The console script name is independent of the distribution name, so users still
type `fisherman`. Then verify:

```bash
python -m build && python -m twine check dist/*
```

## Step 3 — publish

```bash
# One-time: create the PyPI project via Trusted Publishing, no token needed
#   https://pypi.org/manage/account/publishing/
#   publisher: GitHub, repo: AIZEN-Hado/Fisherman,
#   workflow: release.yml, environment: pypi

git tag v0.2.0 && git push origin v0.2.0
```

`.github/workflows/release.yml` builds, asserts the tag matches the packaged
version, and publishes. Rehearse against TestPyPI first by adding
`repository-url: https://test.pypi.org/legacy/` to the publish step.

**Publishing is irreversible.** A released version number can be yanked but
never reused or replaced. Check `twine check` output and install the built wheel
in a clean venv before tagging.

---

## Workarounds that need no PyPI at all

### 1. Install from git — recommended, verified working

```bash
pip install "fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman"

# pin a tag or commit for reproducibility
pip install "fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman@v0.2.0"
```

This was tested end to end against a real git remote: the console script works,
all 8 templates ship, the dashboard's 8 routes register, and the CLI gate still
exits 2 on a regression. It is the same code path pip uses for GitHub URLs.

Note the syntax. `#egg=fisherman[web]` is **rejected** by modern pip — extras
must come before the `@`:

```bash
pip install "fisherman[web] @ git+https://..."   # correct
pip install "git+https://...#egg=fisherman[web]" # fails, no module installed
```

In a `requirements.txt`:

```
fisherman[web] @ git+https://github.com/AIZEN-Hado/Fisherman@v0.2.0
```

### 2. Attach the wheel to a GitHub Release

```bash
python -m build
gh release create v0.2.0 dist/* --notes-file CHANGELOG.md
```

Users then install a stable URL with no git client required:

```bash
pip install "https://github.com/AIZEN-Hado/Fisherman/releases/download/v0.2.0/fisherman-0.2.0-py3-none-any.whl[web]"
```

### 3. Run the dashboard with Docker — no Python install

```bash
docker build -t fisherman .
docker run -p 8080:8080 fisherman
```

Verified: serves all 8 routes with a build-time seeded demo database, no API
keys and no volume.

### 4. Zero-install trial

```bash
uvx --from "git+https://github.com/AIZEN-Hado/Fisherman" fisherman --help
pipx run --spec "git+https://github.com/AIZEN-Hado/Fisherman" fisherman --help
```

## Which to use

- **Just trying it** → option 4
- **Using it in your own CI** → option 1, pinned to a tag
- **Only want the dashboard** → option 3
- **Want `pip install <name>` to work for strangers** → rename and publish

Option 1 is not a lesser substitute. Pinning a git tag is arguably *more*
reproducible than a PyPI version, and plenty of internal CI tooling ships this
way permanently.
