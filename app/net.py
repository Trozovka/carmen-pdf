"""
Runs a blocking network call in a separate child process, with a hard
time limit enforced by the parent.

A timer thread is not enough: `requests`' timeout does not cover DNS, and
antivirus software can pause a whole process (timer thread included) while
it inspects a new connection. The parent never makes the call itself, so it
can always time out and kill the child.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

WORKER_FLAG = "--headless-worker"


class HardTimeoutError(Exception):
    """The call did not return within the enforced ceiling."""


class WorkerCallError(Exception):
    """The child process exited without producing a usable result."""


def _worker_command(*worker_args: str) -> list[str]:
    if getattr(sys, "frozen", False):
        # The frozen .exe IS the entry point -- re-invoke it with the
        # worker flag rather than looking for a separate interpreter.
        return [sys.executable, *worker_args]
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main_py), *worker_args]


def run_worker_subprocess(task: str, args: list[str], timeout: float) -> dict:
    """
    Runs `task` (see app/worker.py) in a brand-new child process and
    enforces `timeout` here in the parent. Always returns the worker's
    parsed {"ok": bool, ...} dict, or raises HardTimeoutError /
    WorkerCallError if the child didn't produce one in time.
    """
    cmd = _worker_command(WORKER_FLAG, task, *args)
    kwargs = {}
    if os.name == "nt":
        # No console flash -- the built app is --noconsole anyway, but
        # this also matters for `python main.py` dev runs.
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired as e:
        raise HardTimeoutError(str(e)) from e

    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except ValueError:
            continue

    raise WorkerCallError(f"worker exited {proc.returncode} with no usable output: {proc.stderr[:500]}")
