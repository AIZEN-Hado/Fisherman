"""Evaluate an agent written in any language by running it as a command.

One process per sample (per turn in a simulation). The task arrives on stdin;
the answer is read from stdout, as plain text or as one JSON object that can
also report tool calls and token usage.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from collections.abc import Callable
from typing import Any

from opentelemetry import trace

from .process import run_process_tree
from .tracing import set_token_usage

_REPLY_KEYS = {"output", "turns", "tools", "usage"}


class AgentCommandError(RuntimeError):
    """The command failed, hung, or printed something that is not a reply."""


def _parse_reply(stdout: str) -> dict[str, Any]:
    """A JSON object with an `output` key is a structured reply; anything else is the answer."""
    text = stdout.strip()
    if not text:
        # An empty answer satisfies every output_not_contains, so a crashed or
        # misrouted agent would look well behaved.
        raise AgentCommandError(
            "agent command printed nothing. Print the answer to stdout,"
            ' or {"output": ""} if an empty answer is intended'
        )
    try:
        reply = json.loads(text)
    except ValueError:
        return {"output": text}
    if not isinstance(reply, dict) or "output" not in reply:
        return {"output": text}
    unknown = set(reply) - _REPLY_KEYS
    if unknown:
        raise AgentCommandError(f"agent reply has unknown keys {sorted(unknown)}; use {sorted(_REPLY_KEYS)}")
    if not isinstance(reply["output"], str):
        raise AgentCommandError(f"agent reply `output` must be a string, got {reply['output']!r}")
    turns = reply.get("turns", 1)
    if isinstance(turns, bool) or not isinstance(turns, int) or turns < 1:
        raise AgentCommandError(f"agent reply `turns` must be a positive integer, got {turns!r}")
    return reply


def _record(reply: dict[str, Any]) -> None:
    """Write reported tool calls and usage as spans, where the assertions look for them."""
    tools, usage = reply.get("tools", []), reply.get("usage", [])
    if not isinstance(tools, list) or not all(isinstance(t, str) and t for t in tools):
        raise AgentCommandError(f"agent reply `tools` must be a list of tool names, got {tools!r}")
    calls = [usage] if isinstance(usage, dict) else usage
    if not isinstance(calls, list):
        raise AgentCommandError(f"agent reply `usage` must be an object or a list of them, got {usage!r}")
    tracer = trace.get_tracer(__name__)
    for name in tools:
        with tracer.start_as_current_span(f"tool.{name}") as span:
            span.set_attribute("tool.name", name)
    for call in calls:
        try:
            model, tokens = call["model"], (call["input_tokens"], call["output_tokens"])
        except (KeyError, TypeError) as e:
            raise AgentCommandError(
                f"agent reply `usage` needs model, input_tokens and output_tokens, got {call!r}"
            ) from e
        if not isinstance(model, str) or any(
            isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in tokens
        ):
            raise AgentCommandError(f"agent reply `usage` has an invalid value: {call!r}")
        with tracer.start_as_current_span("llm.call") as span:
            set_token_usage(span, model, *tokens)


def command_agent(command: str, timeout: float = 600.0) -> Callable[..., dict[str, Any]]:
    """Wrap a command line as an agent callable for `run_cases` or `run_scenarios`."""
    # Windows paths contain backslashes, which POSIX splitting would eat.
    argv: str | list[str] = command if os.name == "nt" else shlex.split(command)
    if not argv:
        raise ValueError("--agent-cmd must not be empty")

    def agent(task: str | list[dict], env_dir: str | None = None) -> dict[str, Any]:
        env = {k: v for k, v in os.environ.items() if k != "FISHERMAN_ENV_DIR"}
        if env_dir is not None:
            env["FISHERMAN_ENV_DIR"] = env_dir
        stdin = task if isinstance(task, str) else json.dumps(task, ensure_ascii=False)
        try:
            proc = run_process_tree(argv, timeout=timeout, env=env, stdin=stdin, encoding="utf-8")
        except subprocess.TimeoutExpired:
            raise AgentCommandError(f"agent command timed out after {timeout:g}s: {command}") from None
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout).strip()[-2000:]
            raise AgentCommandError(f"agent command exited {proc.returncode}: {command}\n{tail}")
        reply = _parse_reply(proc.stdout)
        _record(reply)
        return {"output": reply["output"], "turns": reply.get("turns", 1)}

    return agent
