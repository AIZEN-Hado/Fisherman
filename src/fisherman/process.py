"""Run a command with a time limit that covers every process it starts."""

from __future__ import annotations

import os
import signal
import subprocess
from typing import Any


def run_process_tree(
    cmd: str | list[str],
    *,
    timeout: float,
    shell: bool = False,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    encoding: str | None = None,
) -> subprocess.CompletedProcess:
    """`subprocess.run`, except that a timeout kills the whole process tree.

    Killing only the direct child would orphan the real command behind a shell
    or a launcher such as `npx`. Raises `subprocess.TimeoutExpired`.
    """
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        cmd, shell=shell, cwd=cwd, env=env,
        stdin=None if stdin is None else subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding=encoding, **kwargs,
    )
    try:
        stdout, stderr = proc.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
