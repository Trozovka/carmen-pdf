import subprocess
from unittest.mock import MagicMock, patch

import pytest

from app import net


def _fake_completed(stdout="", stderr="", returncode=0):
    return MagicMock(stdout=stdout, stderr=stderr, returncode=returncode)


def test_run_worker_subprocess_parses_ok_result():
    with patch.object(net.subprocess, "run", return_value=_fake_completed('{"ok": true, "data": {"x": 1}}\n')):
        result = net.run_worker_subprocess("some-task", ["arg"], timeout=5)
    assert result == {"ok": True, "data": {"x": 1}}


def test_run_worker_subprocess_parses_last_json_line():
    # Some unrelated stray output (e.g. a stray print from an import)
    # could land before the real result line -- only the last valid JSON
    # line should be trusted.
    stdout = "warming up...\n{\"ok\": false, \"error\": \"nope\"}\n"
    with patch.object(net.subprocess, "run", return_value=_fake_completed(stdout)):
        result = net.run_worker_subprocess("some-task", [], timeout=5)
    assert result == {"ok": False, "error": "nope"}


def test_run_worker_subprocess_raises_hard_timeout_on_subprocess_timeout():
    with patch.object(net.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="x", timeout=5)):
        with pytest.raises(net.HardTimeoutError):
            net.run_worker_subprocess("some-task", [], timeout=5)


def test_run_worker_subprocess_raises_worker_call_error_on_no_output():
    with patch.object(net.subprocess, "run", return_value=_fake_completed(stdout="", stderr="boom", returncode=1)):
        with pytest.raises(net.WorkerCallError):
            net.run_worker_subprocess("some-task", [], timeout=5)


def test_worker_command_uses_sys_executable_and_worker_flag():
    cmd = net._worker_command(net.WORKER_FLAG, "verify-license", "KEY123")
    assert cmd[0] == net.sys.executable
    assert net.WORKER_FLAG in cmd
    assert "verify-license" in cmd
    assert "KEY123" in cmd
