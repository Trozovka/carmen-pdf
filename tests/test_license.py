import json
from unittest.mock import MagicMock, patch

import pytest

from app import license as license_mod


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    """Never touch the real per-user app data folder during tests."""
    fake_dir = tmp_path / "app_data"
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    fake_dir.mkdir(parents=True, exist_ok=True)
    yield fake_dir


@pytest.fixture(autouse=True)
def in_process_verification(monkeypatch):
    """Production routes every license check through a real child
    process (see app/net.py::run_worker_subprocess) so a hang can never
    freeze the app itself. Tests don't want to actually spawn a
    subprocess (it wouldn't see requests.post mocked here anyway, since
    it's a fresh interpreter) -- this runs _do_gumroad_request directly
    in-process instead, translating its LicenseError into the same
    {"ok": ...} shape the real worker's JSON output uses. Tests that
    specifically cover the subprocess/timeout mechanism override this
    themselves (see test_activate_hung_network_call_times_out_instead_of_hanging_forever)."""
    def _in_process(license_key):
        # the worker's own code, so its answer is the real one
        import contextlib
        import io
        from app import worker
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            worker.run("verify-license", [license_key])
        return json.loads(out.getvalue())
    monkeypatch.setattr(license_mod, "_verify_via_worker", _in_process)


def _fake_response(payload, status=200):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status
    return resp


def test_get_machine_fingerprint_is_stable():
    fp1 = license_mod.get_machine_fingerprint()
    fp2 = license_mod.get_machine_fingerprint()
    assert fp1 == fp2
    assert len(fp1) == 64  # sha256 hex digest


def test_no_local_activation_by_default():
    assert license_mod.has_valid_local_activation() is False


def test_activate_first_use_saves_local_record():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FAKE-LICENSE-KEY-1234")

    assert license_mod.has_valid_local_activation() is True

    record = json.loads((license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).read_text())
    assert record["license_key"] == "FAKE-LICENSE-KEY-1234"
    assert record["fingerprint"] == license_mod.get_machine_fingerprint()


def test_activate_already_used_elsewhere_is_refused():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 2})):
        with pytest.raises(license_mod.LicenseError, match="already active on another computer"):
            license_mod.activate("FAKE-LICENSE-KEY-USED")

    assert license_mod.has_valid_local_activation() is False


def test_activate_invalid_key_shows_the_programs_own_sentence(caplog):
    server_text = "That license does not exist for the provided product. (NOT-A-REAL-KEY)"
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": False, "message": server_text})):
        with caplog.at_level("INFO", logger="app.license"):
            with pytest.raises(license_mod.LicenseError) as caught:
                license_mod.activate("NOT-A-REAL-KEY")
    assert str(caught.value) == "This key is not valid. Check it and try again."
    # the server's sentence is kept for the log, without the key
    assert "does not exist for the provided product" in caplog.text
    assert "NOT-A-REAL-KEY" not in caplog.text


def test_no_message_for_the_user_is_in_us_spelling():
    import inspect
    import re
    from app import worker
    for module in (license_mod, worker):
        source = inspect.getsource(module)
        shown = re.findall(r'(?:LicenseError|"error":)\s*\(?\s*f?"([^"]*)"', source)
        assert shown
        assert not [text for text in shown if "license" in text.lower()], shown


def test_activate_network_failure_raises_clear_error():
    with patch.object(license_mod.requests, "post", side_effect=license_mod.requests.RequestException("boom")):
        with pytest.raises(license_mod.LicenseError, match="internet"):
            license_mod.activate("ANY-KEY")


def test_activate_hung_network_call_times_out_instead_of_hanging_forever(monkeypatch):
    # Simulates the worker subprocess not returning within the ceiling
    # -- a stalled DNS resolution, or (the actual bug this now guards
    # against) security software suspending whichever process makes the
    # outbound call. run_worker_subprocess is what raises this once
    # subprocess.run()'s own timeout fires; see app/net.py. Without this
    # ceiling, this would hang the activation screen indefinitely.
    def _hang(license_key):
        raise license_mod.HardTimeoutError("simulated: worker did not return in time")

    monkeypatch.setattr(license_mod, "_verify_via_worker", _hang)

    with pytest.raises(license_mod.LicenseError, match="timed out"):
        license_mod.activate("ANY-KEY")

    assert license_mod.has_valid_local_activation() is False


def test_activate_worker_produces_no_output_raises_clear_error(monkeypatch):
    # The child process crashed / exited without a parseable JSON line
    # (distinct from a timeout -- this is what run_worker_subprocess
    # raises when the subprocess ran but gave nothing usable back).
    def _broken(license_key):
        raise license_mod.WorkerCallError("simulated: worker exited 1 with no usable output")

    monkeypatch.setattr(license_mod, "_verify_via_worker", _broken)

    with pytest.raises(license_mod.LicenseError, match="internet"):
        license_mod.activate("ANY-KEY")

    assert license_mod.has_valid_local_activation() is False


def test_ensure_licensed_skips_network_when_local_record_matches():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FAKE-LICENSE-KEY-5678")

    with patch.object(license_mod.requests, "post", side_effect=AssertionError("should not call network")):
        assert license_mod.ensure_licensed() is True


def test_local_record_with_wrong_fingerprint_is_not_trusted(monkeypatch):
    # Simulates the activation file existing but not matching this machine
    # (e.g. copied from another PC).
    record = {"license_key": "SOME-KEY", "fingerprint": "not-this-machines-fingerprint"}
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(record))
    assert license_mod.has_valid_local_activation() is False


def test_empty_license_key_rejected_before_network_call():
    with patch.object(license_mod.requests, "post", side_effect=AssertionError("should not call network")):
        with pytest.raises(license_mod.LicenseError, match="Type your licence key first"):
            license_mod.verify_license_online("")


def test_owner_override_key_activates_without_network_call(monkeypatch):
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY", "owner-key-for-this-test")
    with patch.object(license_mod.requests, "post", side_effect=AssertionError("should not call network")):
        license_mod.activate(license_mod.OWNER_OVERRIDE_KEY)

    assert license_mod.has_valid_local_activation() is True
    record = json.loads((license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).read_text())
    assert record["license_key"] == license_mod.OWNER_OVERRIDE_KEY


def test_owner_override_key_is_exact_match_only(monkeypatch):
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY", "owner-key-for-this-test")
    # A near-miss (extra char, wrong case, substring) must fall through to
    # the normal (network) path, not fuzzy-match the bypass.
    almost = license_mod.OWNER_OVERRIDE_KEY + "x"
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": False, "message": "no"})):
        with pytest.raises(license_mod.LicenseError):
            license_mod.activate(almost)
    assert license_mod.has_valid_local_activation() is False


# --- Anti-piracy: "copied the installed app to a different computer" ---
#
# Two ways someone could try this, both exercised explicitly below:
#   1. Copy just the app's install folder (e.g. Program Files) to a USB
#      stick and run it on another PC. That PC's own %APPDATA% has no
#      activation.json at all, since that file was never part of the
#      install folder in the first place.
#   2. Copy the app AND the %APPDATA%\CarmenPDF\activation.json
#      file, trying to bring the "this device is activated" record along.
#      This still fails, because has_valid_local_activation() recomputes
#      the fingerprint fresh from the machine it's actually running on —
#      a copied record only matches if it happens to land back on the
#      exact same machine.
# In both cases the app falls back to the online path, where Gumroad's
# own uses-count refuses a second device on the same key.

def test_copying_app_only_to_new_machine_shows_license_gate_again(tmp_path, monkeypatch):
    # "Machine A": activate for real.
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FAKE-LICENSE-KEY-MACHINE-A")
    assert license_mod.has_valid_local_activation() is True

    # "Machine B": a different computer's %APPDATA% -- the app's install
    # folder was copied over (e.g. via USB), but nothing ever wrote an
    # activation.json here, because that file never lived inside the
    # install folder to begin with.
    fresh_app_data = tmp_path / "machine_b_app_data"
    fresh_app_data.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fresh_app_data)

    assert license_mod.has_valid_local_activation() is False
    assert license_mod.ensure_licensed() is False


def test_copying_app_and_activation_file_to_new_machine_still_fails(monkeypatch):
    # "Machine A": activate for real, then read back exactly what got
    # written to disk -- this is the file someone would have to smuggle
    # along with the app to have any hope of impersonating an activated
    # install.
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FAKE-LICENSE-KEY-MACHINE-A2")
    stolen_activation_json = (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).read_text()

    # "Machine B": the exact same activation.json bytes are placed at the
    # same relative path here too. Only the machine's own hardware
    # identity differs, which get_machine_fingerprint() picks up fresh --
    # not from the file -- every time it's called.
    real_fingerprint_fn = license_mod.get_machine_fingerprint
    monkeypatch.setattr(license_mod, "get_machine_fingerprint", lambda: "machine-b-different-fingerprint")
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(stolen_activation_json)

    assert license_mod.has_valid_local_activation() is False
    assert license_mod.ensure_licensed() is False

    # And if they then try to activate machine B for real with the same
    # key, Gumroad's own uses-count (already incremented to 2 by machine
    # A's earlier activation call) correctly refuses it.
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 2})):
        with pytest.raises(license_mod.LicenseError, match="already active on another computer"):
            license_mod.activate("FAKE-LICENSE-KEY-MACHINE-A2")
    assert license_mod.has_valid_local_activation() is False

    monkeypatch.setattr(license_mod, "get_machine_fingerprint", real_fingerprint_fn)


def test_owner_override_is_off_when_no_key_is_set(monkeypatch):
    # With no owner key on this computer, an empty or any typed key must never take the owner path.
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY", "")
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": False, "message": "no"})):
        with pytest.raises(license_mod.LicenseError):
            license_mod.activate("anything")
    assert license_mod.has_valid_local_activation() is False
