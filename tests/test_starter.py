"""`fisherman init`: the files work as written, and nothing is overwritten."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from fisherman.cli import main

LANGUAGES = [
    "python",
    pytest.param("js", marks=pytest.mark.skipif(not shutil.which("node"), reason="needs node")),
]
AGENT = {"python": "agent_evals/agent.py", "js": "agent_evals/agent.mjs"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


def gate_script(root: Path) -> str:
    workflow = yaml.safe_load((root / ".github/workflows/fisherman.yml").read_text())
    return workflow["jobs"]["regression-gate"]["steps"][-1]["run"]


@pytest.mark.parametrize("package_json, agent", [(False, "agent.py"), (True, "agent.mjs")])
def test_language_follows_the_project(project, package_json, agent):
    if package_json:
        (project / "package.json").write_text("{}")
    assert main(["init"]) == 0
    assert (project / "agent_evals" / agent).is_file()


def test_existing_files_are_kept(project, capsys):
    (project / "agent_evals").mkdir()
    (project / "agent_evals/cases.yaml").write_text("mine")
    assert main(["init"]) == 0
    assert (project / "agent_evals/cases.yaml").read_text() == "mine"
    assert "kept     agent_evals/cases.yaml" in capsys.readouterr().out
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    assert main(["init"]) == 0
    assert before == {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}


@pytest.mark.parametrize("language", LANGUAGES)
def test_workflow_has_no_leftover_markers(project, language):
    main(["init", "--language", language])
    text = (project / ".github/workflows/fisherman.yml").read_text()
    assert "__" not in text
    assert yaml.safe_load(text)[True] == {"pull_request": None}  # YAML reads `on` as true


@pytest.mark.skipif(sys.platform == "win32", reason="the workflow runs on Linux")
@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("change, expected", [("none", 0), ("broken", 2), ("suite", 2), ("first", 0)])
def test_the_generated_gate(project, tmp_path, language, change, expected):
    """Runs the workflow's own script, with only the installs replaced."""
    main(["init", "--language", language])
    baseline, candidate = tmp_path / "ws/baseline", tmp_path / "ws/candidate"
    shutil.copytree(project, baseline)
    shutil.copytree(project, candidate)
    if change in ("broken", "suite"):
        agent = candidate / AGENT[language]
        source = agent.read_text()
        agent.write_text(source.replace("30 days", "90 days").replace("pass you to a person", "guess"))
        assert agent.read_text() != source
    if change == "suite":  # weakening the suite in the same pull request must not help
        (candidate / "agent_evals/cases.yaml").write_text("- {id: x, input: x, assertions: [{output_matches: .}]}")
    if change == "first":
        shutil.rmtree(baseline / "agent_evals")

    # Stand-ins for the installs: this environment, found through PATH
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "fisherman").write_text(f'#!/bin/sh\nexec "{sys.executable}" -m fisherman.cli "$@"\n')
    (tools / "python").write_text("#!/bin/sh\nexit 0\n")
    (tools / "pip").write_text("#!/bin/sh\nexit 0\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    for venv in ("baseline", "candidate", "fisherman"):
        (tmp_path / "temp" / venv / "bin").mkdir(parents=True)
        (tmp_path / "temp" / venv / "bin/activate").touch()
    summary = tmp_path / "summary.md"
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", gate_script(project)],
        cwd=tmp_path / "ws", capture_output=True, text=True,
        env={
            **os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "SAMPLES": "2",
            "GITHUB_WORKSPACE": str(tmp_path / "ws"), "RUNNER_TEMP": str(tmp_path / "temp"),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
    )
    assert result.returncode == expected, result.stdout + result.stderr
    assert summary.exists() == (change != "first")
