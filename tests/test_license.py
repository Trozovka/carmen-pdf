"""The licence on this computer: the computer's code, the record on
disk, calls that hang or fail, and a program or record copied to
another computer. Nothing goes over the network."""
import json

import pytest

from app import licence_server as ls
from app import license as license_mod
from test_shop_licence import SHOP_KEY, _b64u, _keys, make_token


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    """Never touch the real per-user app data folder during tests."""
    fake_dir = tmp_path / "app_data"
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    fake_dir.mkdir(parents=True, exist_ok=True)
    yield fake_dir


@pytest.fixture
def server(monkeypatch):
    """Stands in for the licence server: every activation is accepted."""
    calls = []

    def call(path, body):
        calls.append((path, body))
        return {"ok": True, "status": 200, "data": {"token": make_token(mid=body["mid"])}}

    monkeypatch.setattr(license_mod, "_shop_via_worker", call)
    return calls


def _no_call(path, body):
    raise AssertionError("should not call the network")


def test_get_machine_fingerprint_is_stable():
    a = license_mod.get_machine_fingerprint()
    assert a == license_mod.get_machine_fingerprint()
    assert len(a) == 64


def test_no_local_activation_by_default():
    assert license_mod.has_valid_local_activation() is False


def test_no_message_for_the_user_is_in_us_spelling():
    import inspect
    import re
    from app import worker
    for module in (license_mod, worker, ls):
        source = inspect.getsource(module)
        shown = re.findall(r'(?:LicenseError|"error":|[A-Z_]+ =)\s*\(?\s*f?"([^"]*)"', source)
        assert shown
        assert not [text for text in shown if "license" in text.lower()], shown


def test_activate_hung_network_call_times_out_instead_of_hanging_forever(monkeypatch):
    # The worker subprocess did not return within the ceiling (a stalled
    # DNS lookup, or security software holding the process that makes
    # the call). run_worker_subprocess raises this; see app/net.py.
    def _hang(path, body):
        raise license_mod.HardTimeoutError("simulated: worker did not return in time")

    monkeypatch.setattr(license_mod, "_shop_via_worker", _hang)
    with pytest.raises(license_mod.LicenseError, match="timed out"):
        license_mod.activate(SHOP_KEY)
    assert license_mod.has_valid_local_activation() is False


def test_activate_worker_produces_no_output_raises_clear_error(monkeypatch):
    def _broken(path, body):
        raise license_mod.WorkerCallError("simulated: worker exited 1 with no usable output")

    monkeypatch.setattr(license_mod, "_shop_via_worker", _broken)
    with pytest.raises(license_mod.LicenseError, match="internet"):
        license_mod.activate(SHOP_KEY)
    assert license_mod.has_valid_local_activation() is False


def test_ensure_licensed_skips_network_when_local_record_matches(server, monkeypatch):
    license_mod.activate(SHOP_KEY)
    monkeypatch.setattr(license_mod, "_shop_via_worker", _no_call)
    assert license_mod.ensure_licensed() is True


def test_local_record_with_wrong_fingerprint_is_not_trusted():
    record = {"license_key": "SOME-KEY", "fingerprint": "not-this-machines-fingerprint"}
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(record))
    assert license_mod.has_valid_local_activation() is False


def test_empty_licence_key_rejected_before_network_call(monkeypatch):
    monkeypatch.setattr(license_mod, "_shop_via_worker", _no_call)
    with pytest.raises(license_mod.LicenseError, match="Type your licence key first"):
        license_mod.activate("")


# --- the installed program copied to another computer -------------------------
# 1. Only the program folder is copied: the other computer has no
#    activation.json, that file never was in the program folder.
# 2. The program AND activation.json are copied: the signed licence in
#    it names the first computer, and the computer's code is worked out
#    fresh on the computer the program runs on.

def test_copying_app_only_to_new_machine_shows_free_version_again(tmp_path, server, monkeypatch):
    license_mod.activate(SHOP_KEY)
    assert license_mod.has_valid_local_activation() is True
    fresh_app_data = tmp_path / "machine_b_app_data"
    fresh_app_data.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fresh_app_data)
    assert license_mod.has_valid_local_activation() is False
    assert license_mod.ensure_licensed() is False


def test_copying_app_and_activation_file_to_new_machine_still_fails(server, monkeypatch):
    license_mod.activate(SHOP_KEY)
    copied = (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).read_text()
    monkeypatch.setattr(license_mod, "get_machine_fingerprint", lambda: "b" * 64)
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(copied)
    assert license_mod.has_valid_local_activation() is False
    assert license_mod.ensure_licensed() is False
    # Entering the key there: the server says it is active on another computer.
    monkeypatch.setattr(license_mod, "_shop_via_worker", lambda path, body: {
        "ok": True, "status": 409,
        "data": {"error": "seats", "message": "old sentence", "can_move": True, "moves_left": 3}})
    with pytest.raises(license_mod.MoveQuestion, match="active on another computer"):
        license_mod.activate(SHOP_KEY)
    assert license_mod.has_valid_local_activation() is False
