"""`--agent-cmd`: agents in any language, run as a command."""

import json
import shlex
import sys
import time

import pytest
import yaml

from fisherman.cli import main
from fisherman.command_agent import AgentCommandError, _parse_reply, command_agent
from fisherman.storage import Storage

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="builds POSIX command lines")


def script(tmp_path, code, name="agent.py"):
    path = tmp_path / name
    path.write_text(code, encoding="utf-8")
    return shlex.join([sys.executable, str(path)])


def suite(tmp_path, *assertions, **extra):
    path = tmp_path / "cases.yaml"
    case = {"id": "c", "input": "où est ma commande ?", "assertions": list(assertions), **extra}
    path.write_text(yaml.safe_dump([case]), encoding="utf-8")
    return str(path)


def run(tmp_path, command, cases, *options):
    db = str(tmp_path / "eval.db")
    code = main(["run", "--cases", cases, "--agent-cmd", command, "--run-id", "r", "--db", db, *options])
    storage = Storage(db)
    try:
        return code, storage.get_run("r"), storage.get_run_results("r")
    finally:
        storage.close()


ECHO = "import sys; print('got: ' + sys.stdin.buffer.read().decode('utf-8'))"


def test_task_on_stdin_answer_on_stdout(tmp_path):
    command = script(tmp_path, "import sys; sys.stdout.reconfigure(encoding='utf-8'); " + ECHO)
    code, recorded, results = run(tmp_path, command, suite(tmp_path, {"output_matches": "^got: où est"}))
    assert code == 0
    assert recorded["agent"] == command
    assert results[0]["output"] == "got: où est ma commande ?"


def test_structured_reply_feeds_tool_turn_and_cost_assertions(tmp_path):
    reply = {
        "output": "shipped", "turns": 2, "tools": ["lookup_order"],
        "usage": {"model": "gpt-4o-mini", "input_tokens": 1000, "output_tokens": 100},
    }
    command = script(tmp_path, f"print({json.dumps(reply)!r})")
    checks = [{"output_contains": "shipped"}, {"tool_called": "lookup_order"}, {"max_cost_usd": 0.01}]
    assert run(tmp_path, command, suite(tmp_path, *checks, {"max_turns": 2}))[0] == 0
    assert run(tmp_path, command, suite(tmp_path, {"max_turns": 1}))[0] == 1
    assert run(tmp_path, command, suite(tmp_path, {"tool_called": "issue_refund"}))[0] == 1
    assert run(tmp_path, command, suite(tmp_path, {"max_cost_usd": 0.0000001}))[0] == 1


def test_unreported_usage_cannot_pass_a_budget(tmp_path):
    command = script(tmp_path, "print('hi')")
    assert run(tmp_path, command, suite(tmp_path, {"max_cost_usd": 1}))[0] == 1


@pytest.mark.parametrize(
    "code, message",
    [
        ("import sys; print('fine'); sys.exit('model unreachable')", "model unreachable"),
        ("pass", "printed nothing"),
        ("import time; time.sleep(30)", "timed out after 0.5s"),
        ("print('{\"output\": \"x\", \"tool\": [\"a\"]}')", "unknown keys"),
        ("print('{\"output\": \"x\", \"usage\": {\"model\": \"m\"}}')", "input_tokens"),
    ],
)
def test_broken_agent_stops_the_run(tmp_path, capsys, code, message):
    """A guardrail case must not pass because the agent never answered."""
    timeout = "0.5" if "sleep" in code else "30"
    exit_code, recorded, results = run(
        tmp_path, script(tmp_path, code), suite(tmp_path, {"output_not_contains": "secret"}),
        "--record-only", "--agent-timeout", timeout,
    )
    assert (exit_code, recorded, results) == (1, None, [])
    assert message in capsys.readouterr().err


def test_timeout_kills_what_the_command_started(tmp_path):
    late = tmp_path / "late"
    child = f"import time, pathlib; time.sleep(1.5); pathlib.Path({str(late)!r}).touch()"
    code = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    with pytest.raises(AgentCommandError, match="timed out"):
        command_agent(script(tmp_path, code), timeout=0.7)("task")
    time.sleep(1.3)
    assert not late.exists()


def test_coding_agent_gets_the_workspace(tmp_path):
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "a.txt").write_text("old")
    code = "import os, pathlib; pathlib.Path(os.environ['FISHERMAN_ENV_DIR'], 'a.txt').write_text('new'); print('ok')"
    checks = [{"command_exit": {"cmd": "grep -q new a.txt"}}, {"file_diff_max_files": 1}]
    assert run(tmp_path, script(tmp_path, code), suite(tmp_path, *checks, env="fixture"))[0] == 0
    assert (fixture / "a.txt").read_text() == "old"


def test_simulation_sends_the_messages_as_json(tmp_path):
    code = "import sys, json; m = json.load(sys.stdin); print(f\"{len(m)} {m[-1]['role']} {m[-1]['content']}\")"
    scenarios = tmp_path / "scenarios.yaml"
    scenarios.write_text(yaml.safe_dump([{
        "id": "s", "persona": {"style": "calm", "hidden_goal": "none", "script": ["hello", "again"]}, "max_turns": 2,
        "assertions": [{"output_contains": "1 user hello"}, {"output_contains": "3 user again"}],
    }]))
    assert main([
        "simulate", "--scenarios", str(scenarios), "--agent-cmd", script(tmp_path, code),
        "--db", str(tmp_path / "eval.db"),
    ]) == 0


@pytest.mark.parametrize(
    "text, output",
    [("plain", "plain"), ('{"answer": 1}', '{"answer": 1}'), ("[1]", "[1]"), ("42", "42"), ('{"output": ""}', "")],
)
def test_only_an_object_with_output_is_a_structured_reply(text, output):
    assert _parse_reply(text + "\n")["output"] == output


@pytest.mark.parametrize("options", [[], ["--agent", "m:f", "--agent-cmd", "x"]])
def test_exactly_one_agent_is_required(tmp_path, options):
    with pytest.raises(SystemExit) as error:
        main(["run", "--cases", suite(tmp_path, {"output_contains": "x"}), *options])
    assert error.value.code != 2


def test_empty_command_is_an_error(tmp_path, capsys):
    cases = suite(tmp_path, {"output_contains": "x"})
    assert main(["run", "--cases", cases, "--agent-cmd", " ", "--db", str(tmp_path / "e.db")]) == 1
    assert "must not be empty" in capsys.readouterr().err
