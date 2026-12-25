"""The clock control: a clock set back more than 48 hours against the
latest time the program has seen pauses Pro for that start. The same
rules as PassPlan (its tests "clock set back"). A stand-in server
answers; nothing goes over the network."""
import calendar
import json

import pytest

from app import licence_server as ls
from app import license as license_mod
from app.api import Api
from app.net import WorkerCallError
from test_shop_licence import SHOP_KEY, _b64u, _keys, make_token

HOUR, DAY = 3600, 86400
SEEN_AT = calendar.timegm((2027, 3, 1, 0, 0, 0))   # a remembered time
ISSUED = calendar.timegm((2027, 2, 1, 0, 0, 0))
LINE = ("The computer's clock looks set back. Set the date and time right, then start Carmen PDF "
        "again. If they are right, go online once and Carmen PDF puts it right by itself.")


@pytest.fixture
def d(tmp_path, monkeypatch):
    d = tmp_path / "app_data"
    d.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: d)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    monkeypatch.setattr(license_mod, "_shop_via_worker",
                        lambda path, body: (_ for _ in ()).throw(WorkerCallError("offline")))
    return d


def save(d, seen=SEEN_AT, iat=ISSUED, **more):
    data = {"license_key": SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint(),
            "token": make_token(iat=iat), **more}
    if seen is not None:
        data["seen"] = seen
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(data), encoding="utf-8")
    return data


def record(d):
    f = d / license_mod.ACTIVATION_FILENAME
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def start(now):
    """A new start of the program at that time."""
    license_mod._seen, license_mod._clock_back = None, False
    return license_mod.begin_session(now)


def online(monkeypatch, date=None, path_answers=None):
    calls = []

    def call(path, body):
        calls.append(path)
        data = dict((path_answers or {}).get(path, {"status": "ok"}))
        if date is not None:
            data["_date"] = date
        return {"ok": True, "status": 200, "data": data}

    monkeypatch.setattr(license_mod, "_shop_via_worker", call)
    return calls


def test_more_than_48_hours_back_pauses_pro_nothing_deleted_and_it_comes_back(d):
    before = save(d)
    now = SEEN_AT - 49 * HOUR
    assert start(now) == LINE
    assert license_mod.status(now)["plan"] == "trial", "a fresh folder: the trial, not Pro"
    assert license_mod.has_valid_local_activation(now) is False
    lines = license_mod.licence_lines(now)
    assert lines["clock_line"] == LINE and not lines["can_move_away"] and not lines["offline_line"]
    assert record(d) == before, "key, token and the remembered time stay as they were"
    assert start(now) == LINE, "said at every start while it lasts"
    right = SEEN_AT + 3 * HOUR
    assert start(right) is None
    assert license_mod.status(right)["plan"] == "pro"
    assert license_mod.licence_lines(right)["clock_line"] == ""


def test_47_hours_back_keeps_pro(d):
    save(d)
    now = SEEN_AT - 47 * HOUR
    assert start(now) is None
    assert license_mod.status(now)["plan"] == "pro"
    assert record(d)["seen"] == SEEN_AT, "the remembered time is never pulled back by the local clock"


def test_the_remembered_time_moves_on_at_start_and_every_hour(d):
    save(d)
    start(SEEN_AT + 10 * DAY)
    assert record(d)["seen"] == SEEN_AT + 10 * DAY
    license_mod.note_local_time(SEEN_AT + 10 * DAY + HOUR)
    assert record(d)["seen"] == SEEN_AT + 10 * DAY + HOUR
    license_mod.note_local_time(SEEN_AT)  # behind: nothing
    assert record(d)["seen"] == SEEN_AT + 10 * DAY + HOUR


def test_no_remembered_time_yet_the_tokens_issue_time_counts(d):
    save(d, seen=None, iat=SEEN_AT)
    assert start(SEEN_AT - 3 * DAY) == LINE
    assert "seen" not in record(d)
    assert start(SEEN_AT + DAY) is None
    assert license_mod.status(SEEN_AT + DAY)["plan"] == "pro"
    assert record(d)["seen"] == SEEN_AT + DAY


def test_clock_set_forward_then_put_right_the_servers_time_corrects_it(d, monkeypatch):
    save(d)
    ahead = SEEN_AT + 300 * DAY
    assert start(ahead) is None
    assert license_mod.status(ahead)["plan"] == "pro" and record(d)["seen"] == ahead
    # The clock is put right; the daily check answers with the server's time.
    real = SEEN_AT + DAY
    assert start(real) == LINE, "paused until the server is heard"
    calls = online(monkeypatch, date=real)
    assert license_mod.check_quietly(real) == "ok" and calls == ["/api/check"]
    assert record(d)["seen"] == real
    assert license_mod.status(real)["plan"] == "pro", "Pro is back as soon as the server put the time right"
    assert license_mod.licence_lines(real)["clock_line"] == ""
    assert start(real + HOUR) is None
    assert license_mod.status(real + HOUR)["plan"] == "pro"


def test_while_paused_the_check_is_not_held_back_by_the_once_a_day_rule(d, monkeypatch):
    save(d)
    real = SEEN_AT + DAY
    (d / license_mod.CHECK_FILENAME).write_text(json.dumps({"last": real - HOUR, "tried": real - 2 * HOUR}))
    license_mod.note_local_time(SEEN_AT + 300 * DAY)   # the clock was forward for a while
    assert start(real) == LINE
    calls = online(monkeypatch, date=real)
    assert license_mod.check_quietly(real) == "ok" and calls == ["/api/check"]
    assert license_mod.status(real)["plan"] == "pro"
    assert license_mod.check_quietly(real + HOUR) == "none", "back to once a day"


def test_a_later_server_time_is_taken_and_a_clock_really_set_back_stays_paused(d, monkeypatch):
    save(d)
    now, server_now = SEEN_AT - 20 * DAY, SEEN_AT + 5 * DAY
    assert start(now) == LINE
    online(monkeypatch, date=server_now)
    assert license_mod.check_quietly(now) == "ok"
    assert record(d)["seen"] == server_now
    assert license_mod.clock_is_back() and license_mod.status(now)["plan"] != "pro"


def test_server_answer_without_a_time_does_not_trust_a_set_back_clock(d, monkeypatch):
    save(d)
    now = SEEN_AT - 20 * DAY
    assert start(now) == LINE
    online(monkeypatch)
    assert license_mod.check_quietly(now) == "ok"
    assert record(d)["seen"] == SEEN_AT
    assert license_mod.clock_is_back()


def test_pro_is_never_taken_away_in_the_middle_of_a_session(d, monkeypatch):
    save(d)
    now = SEEN_AT + HOUR
    assert start(now) is None
    online(monkeypatch, date=SEEN_AT + 90 * DAY)  # the server is far ahead of this clock
    assert license_mod.check_quietly(now) == "ok"
    assert license_mod.status(now)["plan"] == "pro"
    assert start(now + HOUR) == LINE, "from the next start"


@pytest.mark.parametrize("seen", ["2027-03-01", True, None, -5, 1e300, float("nan"), [1], {"a": 1}])
def test_a_spoiled_remembered_time_never_breaks_the_start(d, seen):
    save(d, seen=None)
    data = record(d)
    data["seen"] = seen
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(data), encoding="utf-8")
    now = ISSUED + DAY
    assert start(now) is None
    assert license_mod.status(now)["plan"] == "pro"


def test_the_remembered_time_stays_through_renewal_end_mark_and_a_new_activation(d, monkeypatch):
    save(d)
    now = SEEN_AT + 40 * DAY
    start(now)
    new = make_token(iat=now)
    online(monkeypatch, path_answers={"/api/renew": {"token": new}, "/api/activate": {"token": new},
                                      "/api/check": {"status": "freed"}})
    assert license_mod.renew_quietly(now) == "renewed"
    assert record(d)["token"] == new and record(d)["seen"] == now
    assert license_mod.check_quietly(now) == "ended"
    assert record(d)["ended"] == "freed" and record(d)["seen"] == now
    license_mod.activate(SHOP_KEY)
    assert record(d)["seen"] == now and "ended" not in record(d)


def test_a_free_version_gets_no_licence_file_from_the_clock(d, monkeypatch):
    assert start(SEEN_AT) is None
    license_mod.note_local_time(SEEN_AT + HOUR)
    online(monkeypatch, date=SEEN_AT + DAY, path_answers={"/api/activate": {"error": "key", "message": "no"}})
    license_mod._heard({"_date": SEEN_AT + DAY}, SEEN_AT + DAY)
    assert record(d) is None
    assert license_mod.status(SEEN_AT)["plan"] == "trial"


def test_owner_code_record_is_paused_by_a_clock_set_back_too(d):
    """Review of 24 Dec 2026: an old record without a signed licence was
    not held to the clock, so a clock set back kept it past its last
    day. Now it pauses like a shop licence; the record stays."""
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": "an older record", "fingerprint": license_mod.get_machine_fingerprint(),
         "seen": SEEN_AT, "owner_code_until": SEEN_AT + 10 * DAY}))
    now = SEEN_AT - 5 * DAY
    assert start(now) == LINE
    assert license_mod.status(now)["plan"] != "pro"
    assert "token" not in record(d) and record(d)["license_key"] == "an older record"
    assert start(SEEN_AT + DAY) is None
    assert license_mod.status(SEEN_AT + DAY)["plan"] == "pro"


def test_a_token_of_another_computer_is_not_paused_it_is_just_no_licence(d):
    data = save(d)
    data["token"] = make_token(mid="e" * 64, iat=ISSUED)
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(data))
    assert start(SEEN_AT - 30 * DAY) is None
    assert not license_mod.clock_is_back()


def test_a_licence_ended_by_the_server_goes_first(d):
    save(d, ended="refunded")
    assert start(SEEN_AT - 30 * DAY) == ls.ENDED_REFUNDED
    assert record(d) is None and not license_mod.clock_is_back()


def test_the_screen_gets_the_line_at_the_start_and_in_settings(d):
    save(d)
    now = SEEN_AT - 30 * DAY
    api = Api()
    api.start_notice = start(now) or ""
    st = api.get_licence_status()
    assert st["start_notice"] == LINE and st["clock_line"] == LINE and st["plan"] != "pro"
    assert api.get_licence_status()["start_notice"] == ""
    assert "—" not in LINE and "simply" not in LINE


def test_background_round_notes_the_time(d, monkeypatch):
    save(d)
    noted = []
    monkeypatch.setattr(license_mod, "note_local_time", lambda: noted.append(1))
    monkeypatch.setattr(license_mod, "renew_quietly", lambda: "none")
    monkeypatch.setattr(license_mod, "check_quietly", lambda: "none")
    license_mod.start_quiet_renewal(first_wait=0, every=0, rounds=2).join(5)
    assert noted == [1, 1]
