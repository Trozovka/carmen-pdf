from unittest.mock import MagicMock, patch

import pytest

from app import update_check


def _fake_response(payload):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


@pytest.fixture(autouse=True)
def in_process_check(monkeypatch):
    """Production routes every update check through a real child
    process (see app/net.py::run_worker_subprocess) so a hang can never
    freeze the app itself. Tests run _fetch_manifest_entry directly
    in-process instead -- it wouldn't see requests.get mocked here if it
    ran in a real subprocess, since that's a fresh interpreter. The
    hung-call test below overrides this to exercise the real subprocess
    timeout path instead."""
    def _in_process(timeout):
        try:
            return {"ok": True, "data": update_check._fetch_manifest_entry(timeout)}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    monkeypatch.setattr(update_check, "_check_via_worker", _in_process)


def test_update_available_when_manifest_version_is_newer():
    manifest = {update_check.MANIFEST_KEY: {"version": "99.0.0", "url": "https://example.com/download"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result == {"status": "update_available", "latest_version": "99.0.0", "url": "https://example.com/download"}


def test_up_to_date_when_manifest_version_matches_current():
    manifest = {update_check.MANIFEST_KEY: {"version": update_check.APP_VERSION, "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "up_to_date"


def test_up_to_date_when_manifest_version_is_older():
    manifest = {update_check.MANIFEST_KEY: {"version": "0.0.1", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "up_to_date"


def test_network_failure_returns_error_status():
    with patch.object(update_check.requests, "get", side_effect=update_check.requests.RequestException("boom")):
        result = update_check.check_for_update()
    assert result == {"status": "error", "latest_version": None, "url": None}


def test_hung_network_call_returns_error_instead_of_hanging_forever(monkeypatch):
    # Same scenario as test_license.py's equivalent test: the worker
    # subprocess doesn't return within the ceiling (stalled DNS, or an
    # AV product suspending whichever process makes the call) --
    # run_worker_subprocess is what raises this once subprocess.run()'s
    # own timeout fires; see app/net.py.
    def _hang(timeout):
        from app.net import HardTimeoutError
        raise HardTimeoutError("simulated: worker did not return in time")

    monkeypatch.setattr(update_check, "_check_via_worker", _hang)
    result = update_check.check_for_update()
    assert result == {"status": "error", "latest_version": None, "url": None}


def test_missing_manifest_key_returns_error_status():
    manifest = {"some-other-app": {"version": "1.0.0", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "error"


def test_malformed_version_string_in_manifest_returns_error_status():
    manifest = {update_check.MANIFEST_KEY: {"version": "not-a-version", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "error"
