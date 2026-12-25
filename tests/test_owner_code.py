"""The owner code is gone (2.2.1). No environment variable unlocks Pro.
A record saved by the old owner code keeps Pro for 30 days from the
first start of this version, with one line in Settings > Licence, then
counts as no licence. Shop licences are unchanged."""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from app import license as license_mod
from tests.test_shop_licence import SHOP_KEY, make_token, setup  # noqa: F401

DAY = 86400
# A fixed day for the tests of the old records: they end for good on
# license_mod.OLD_RECORD_LAST_DAY, whatever the day the tests run.
NOW = time.mktime((2027, 1, 10, 12, 0, 0, 0, 0, -1))
ROOT = Path(__file__).resolve().parent.parent
OLD_SHOP_KEY = "0A1B2C3D-4E5F6A7B-8C9D0E1F-2A3B4C5D"  # the old shop's key form, made up
# The shape of the old owner codes: 43 letters, digits, - and _
OWNER_CODE = "Xy7_" + "a1B2-c3D4" * 4 + "e5f"


@pytest.fixture
def d(setup):
    """The settings folder of the (autouse) shop-licence setup."""
    return setup[0]


def write(folder, **record):
    (folder / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(record), encoding="utf-8")


def read(folder):
    return json.loads((folder / license_mod.ACTIVATION_FILENAME).read_text(encoding="utf-8"))


def started_trial(folder, days_ago, now):
    (folder / license_mod.TRIAL_FILENAME).write_text(json.dumps({"started": now - days_ago * DAY}))


# --- the environment variables do nothing -------------------------------------

def test_source_has_no_owner_variable_or_override():
    source = (ROOT / "app" / "license.py").read_text(encoding="utf-8")
    for name in ("SPE_OWNER_KEY", "KANTAN_OWNER_KEY", "CARMEN_OWNER_KEY", "OWNER_OVERRIDE"):
        assert name not in source
    assert not any(n.startswith("OWNER_OVERRIDE") for n in dir(license_mod))


def test_owner_variables_set_give_no_pro(tmp_path):
    """A fresh program with all three old variables set: typing the same
    value goes to the normal key check (refused here) and Pro stays off."""
    home = tmp_path / "home"
    home.mkdir()
    value = "made-up-owner-value-for-this-test"
    env = dict(os.environ, SPE_OWNER_KEY=value, KANTAN_OWNER_KEY=value, CARMEN_OWNER_KEY=value,
               HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData"))
    script = textwrap.dedent(f"""
        import json, time
        from app import license as L
        L._verify_via_worker = lambda key: {{"ok": False, "refused": True, "server_text": "no"}}
        try:
            L.activate({value!r})
            print("ACTIVATED")
        except L.LicenseError:
            print("REFUSED")
        later = time.time() + 40 * 86400
        print(json.dumps({{"valid": L.has_valid_local_activation(), "plan": L.status(later)["plan"]}}))
    """)
    out = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()
    assert lines[0] == "REFUSED"
    # no licence: a fresh install only has its normal 30-day trial
    assert json.loads(lines[-1]) == {"valid": False, "plan": "trial"}


# --- telling the records apart --------------------------------------------------

def test_record_kinds():
    fp = "f" * 64
    assert license_mod.is_owner_code_record({"license_key": OWNER_CODE, "fingerprint": fp})
    # a record of the old shop's key form has no special place any more
    assert license_mod.is_owner_code_record({"license_key": OLD_SHOP_KEY, "fingerprint": fp})
    assert not license_mod.is_owner_code_record({"license_key": SHOP_KEY, "fingerprint": fp})
    assert not license_mod.is_owner_code_record({"license_key": OWNER_CODE, "fingerprint": fp, "token": "t"})
    assert not license_mod.is_owner_code_record(None)


# --- an old owner-code record ---------------------------------------------------

def test_owner_code_record_keeps_pro_30_days_with_the_line(d):
    now = NOW
    started_trial(d, 400, now)
    write(d, license_key=OWNER_CODE, fingerprint=license_mod.get_machine_fingerprint())

    assert license_mod.status(now)["plan"] == "pro"
    until = read(d)["owner_code_until"]
    assert until == pytest.approx(now + 30 * DAY)
    t = time.localtime(until)
    months = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")
    date = f"{t.tm_mday} {months[t.tm_mon - 1]} {t.tm_year}"
    assert license_mod.licence_lines(now)["owner_line"] == (
        "This computer was unlocked with an owner code. "
        f"Enter a licence key before {date} to keep Pro.")

    # later starts keep the first date
    assert license_mod.status(now + 29 * DAY)["plan"] == "pro"
    assert read(d)["owner_code_until"] == until

    # after the date: no licence, the trial (long over) decides -> free
    after = now + 30 * DAY + 60
    assert license_mod.has_valid_local_activation(after) is False
    assert license_mod.status(after) == {"plan": "free", "trial_days_left": 0}
    assert license_mod.licence_lines(after)["owner_line"] == ""


def test_owner_code_record_after_the_date_follows_the_trial_rules(d):
    now = NOW
    started_trial(d, 5, now)  # a trial with days left stays a trial
    write(d, license_key=OWNER_CODE, fingerprint=license_mod.get_machine_fingerprint(),
          owner_code_until=now - 1)
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 25}


def test_owner_code_record_of_another_computer_gives_nothing(d):
    write(d, license_key=OWNER_CODE, fingerprint="not-this-computer")
    assert license_mod.has_valid_local_activation() is False
    assert "owner_code_until" not in read(d)
    assert license_mod.licence_lines()["owner_line"] == ""


def test_entering_a_key_replaces_the_owner_code_record(d, monkeypatch):
    write(d, license_key=OWNER_CODE, fingerprint=license_mod.get_machine_fingerprint())
    license_mod.status()
    token = make_token()
    monkeypatch.setattr(license_mod, "_shop_via_worker",
                        lambda path, body: {"ok": True, "status": 200, "data": {"token": token}})
    license_mod.activate(SHOP_KEY)
    assert read(d)["license_key"] == SHOP_KEY and read(d)["token"] == token
    assert "owner_code_until" not in read(d)
    assert license_mod.status(time.time() + 300 * DAY)["plan"] == "pro"
    assert license_mod.licence_lines()["owner_line"] == ""


# --- the fixed last day for records without a signed licence ------------------

def test_last_day_is_one_fixed_date_in_the_program():
    assert license_mod.OLD_RECORD_LAST_DAY == (2027, 3, 31)
    end = license_mod.old_record_end()
    assert time.localtime(end - 1)[:5] == (2027, 3, 31, 23, 59)
    assert time.localtime(end)[:3] == (2027, 4, 1)


def test_a_date_typed_into_the_record_cannot_pass_the_last_day(d):
    end = license_mod.old_record_end()
    write(d, license_key=OWNER_CODE, fingerprint=license_mod.get_machine_fingerprint(),
          owner_code_until=end + 3650 * DAY)
    started_trial(d, 400, NOW)
    assert license_mod.status(NOW)["plan"] == "pro"
    assert license_mod.status(end - 60)["plan"] == "pro"
    assert license_mod.licence_lines(end - 60)["owner_line"].endswith("before 1 April 2027 to keep Pro.")
    assert license_mod.status(end + 60) == {"plan": "free", "trial_days_left": 0}
    assert license_mod.status(end + 3000 * DAY) == {"plan": "free", "trial_days_left": 0}
    assert license_mod.licence_lines(end + 60)["owner_line"] == ""


def test_a_record_first_seen_near_the_last_day_ends_on_it(d):
    end = license_mod.old_record_end()
    write(d, license_key=OWNER_CODE, fingerprint=license_mod.get_machine_fingerprint())
    assert license_mod.status(end - 5 * DAY)["plan"] == "pro"
    assert read(d)["owner_code_until"] == end
    assert license_mod.status(end + 1)["plan"] != "pro"


@pytest.mark.parametrize("key", [OWNER_CODE, OLD_SHOP_KEY, "x"])
def test_after_the_last_day_such_a_record_gives_nothing(d, key):
    """Also a record made by hand, and one whose date was taken out to
    get a new 30 days."""
    end = license_mod.old_record_end()
    for extra in ({}, {"owner_code_until": "soon"}, {"owner_code_until": float("inf")},
                  {"owner_code_until": end + 30 * DAY}):
        write(d, license_key=key, fingerprint=license_mod.get_machine_fingerprint(), **extra)
        started_trial(d, 400, end)
        before = (d / license_mod.ACTIVATION_FILENAME).read_bytes()
        assert license_mod.has_valid_local_activation(end + 1) is False
        assert license_mod.status(end + 40 * DAY) == {"plan": "free", "trial_days_left": 0}
        assert (d / license_mod.ACTIVATION_FILENAME).read_bytes() == before


def test_a_signed_licence_is_not_touched_by_the_last_day(setup):
    folder, _, _ = setup
    end = license_mod.old_record_end()
    write(folder, license_key=SHOP_KEY, fingerprint=license_mod.get_machine_fingerprint(),
          token=make_token(iat=end + 10 * DAY))
    assert license_mod.status(end + 20 * DAY)["plan"] == "pro"


# --- a record of the old shop, and shop licences ---------------------------------

def test_a_record_with_a_key_of_the_old_shop_gets_the_same_30_days(d):
    """Nobody bought on the old shop (records of October and December
    2026). Should such a record exist all the same, it is not cut off at
    once: it is treated like every other record without a server
    licence."""
    write(d, license_key=OLD_SHOP_KEY, fingerprint=license_mod.get_machine_fingerprint())
    now = NOW
    assert license_mod.status(now)["plan"] == "pro"
    assert license_mod.licence_lines(now)["owner_line"]
    assert license_mod.status(now + 29 * DAY)["plan"] == "pro"
    assert license_mod.status(now + 31 * DAY)["plan"] != "pro"


def test_shop_licence_unchanged(setup):
    folder, _, _ = setup
    token = make_token()
    write(folder, license_key=SHOP_KEY, fingerprint=license_mod.get_machine_fingerprint(), token=token)
    before = (folder / license_mod.ACTIVATION_FILENAME).read_bytes()
    assert license_mod.status()["plan"] == "pro"
    lines = license_mod.licence_lines()
    assert lines["owner_line"] == "" and lines["can_move_away"] is True
    assert (folder / license_mod.ACTIVATION_FILENAME).read_bytes() == before
    # a shop key without its token is still no licence (as before)
    write(folder, license_key=SHOP_KEY, fingerprint=license_mod.get_machine_fingerprint())
    assert license_mod.has_valid_local_activation() is False


@pytest.mark.parametrize("key", [OWNER_CODE, OLD_SHOP_KEY])
def test_a_clock_set_back_does_not_stretch_an_old_record_past_the_last_day(d, key):
    """A record with no signed licence keeps the latest time seen too: a
    start with the clock more than 48 hours behind it pauses Pro, as for
    a shop licence, so setting the clock back before 1 April 2027 does
    not keep Pro going."""
    started_trial(d, 400, NOW)
    write(d, license_key=key, fingerprint=license_mod.get_machine_fingerprint())

    def start(now):
        license_mod._seen, license_mod._clock_back = None, False
        license_mod.begin_session(now)
        return license_mod.status(now)["plan"]

    try:
        assert start(NOW) == "pro"
        assert read(d)["seen"] == int(NOW)
        assert start(NOW + 5 * DAY) == "pro"
        assert start(NOW - 3 * DAY) == "free"       # set back: paused, nothing deleted
        assert read(d)["license_key"] == key and read(d)["seen"] == int(NOW + 5 * DAY)
        assert start(NOW + 5 * DAY - 47 * 3600) == "pro"  # within 48 hours: no pause
        assert start(NOW + 6 * DAY) == "pro"
    finally:
        license_mod._seen, license_mod._clock_back = None, False
