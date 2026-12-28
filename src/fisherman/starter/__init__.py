"""Files that `fisherman init` writes into a project."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from fisherman import __version__

# Pinned, so a new Fisherman release never changes a gate by itself.
PACKAGE = f"fisherman-agent-eval=={__version__}"
FOLDER = "agent_evals"

# Each version gets its own dependencies: changing one is a change to the agent.
_PYTHON_INSTALL = f"""\
              python -m venv "$RUNNER_TEMP/$version"
              . "$RUNNER_TEMP/$version/bin/activate"
              pip install -q "{PACKAGE}"
              if [ -f requirements.txt ]; then pip install -q -r requirements.txt
              elif [ -f pyproject.toml ]; then pip install -q -e .; fi"""
_NODE_SETUP = f"""\
      - uses: actions/setup-node@v7
        with:
          node-version: 22
      - name: Install Fisherman
        run: |
          python -m venv "$RUNNER_TEMP/fisherman"
          "$RUNNER_TEMP/fisherman/bin/pip" install -q "{PACKAGE}\""""
_NODE_INSTALL = """\
              . "$RUNNER_TEMP/fisherman/bin/activate"
              if [ -f package-lock.json ]; then npm ci; fi"""


def agent_option(language: str) -> str:
    if language == "js":
        return f'--agent-cmd "node {FOLDER}/agent.mjs"'
    return f"--agent {FOLDER}.agent:agent"


def _template(name: str) -> str:
    return files(__name__).joinpath(name + ".tmpl").read_text(encoding="utf-8")


def starter_files(language: str) -> dict[str, str]:
    """Relative path -> content, for `python` or `js`."""
    js = language == "js"
    workflow = _template("workflow.yml")
    for mark, text in {
        "__SETUP__\n": _NODE_SETUP + "\n" if js else "",
        "__INSTALL__": _NODE_INSTALL if js else _PYTHON_INSTALL,
        "__AGENT__": agent_option(language),
        "__VENV__": "fisherman" if js else "baseline",
    }.items():
        workflow = workflow.replace(mark, text)
    agent = "agent.mjs" if js else "agent.py"
    return {
        f"{FOLDER}/{agent}": _template(agent),
        f"{FOLDER}/cases.yaml": _template("cases.yaml"),
        f"{FOLDER}/.gitignore": "*.db\n",
        ".github/workflows/fisherman.yml": workflow,
    }


def write_starter(root: Path, language: str) -> tuple[list[str], list[str]]:
    """Create the files that are missing. Returns (written, kept); never overwrites."""
    written, kept = [], []
    for name, content in starter_files(language).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as f:
                f.write(content)
        except FileExistsError:
            kept.append(name)
        else:
            written.append(name)
    return written, kept
