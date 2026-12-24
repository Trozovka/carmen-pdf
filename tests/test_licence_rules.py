"""Licence rules of December 2026: one computer per key, the move from
the new computer, 12 months offline with a warning from 60 days before
the end, and the silent daily check. Pro ends only on a clear
"refunded" or "freed", and only at the next start."""
import base64
import json
import time

import pytest

from app import licence_server as ls
from app import license as license_mod
from tests.test_shop_licence import SHOP_KEY, _b64u, _keys, _sign, setup  # noqa: F401

DAY = 86400


def token(iat=None, days=365, **extra):
    iat = int(time.time()) if iat is None else int(iat)
    payload = {"v": 1, "p": "carmenpdf", "lid": "abc", "plan": "premium",
               "mid": license_mod.get_machine_fingerprint(), "pf": "windows",
               "iat": iat, "exp": iat + days * DAY, **extra}
    body = _b64u(json.dumps(payload).encode("utf-8"))
    return body + "." + _b64u(_sign(body.encode("ascii")))


def save(d, tok, **more):
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint(), "token": tok, **more}))


def record(d):
    f = d / license_mod.ACTIVATION_FILENAME
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


SEATS = {"error": "seats", "message": "This licence is already active on another computer. On that computer: "
         "Settings > Licence > Move to another computer.", "seat_limit": 1}


# --- computer ID -------------------------------------------------------------

def test_computer_id_is_a_sha256_hex_never_the_raw_id():
    mid = license_mod.get_machine_fingerprint()
    assert len(mid) == 64 and all(c in "0123456789abcdef" for c in mid)


# --- move from the new computer ---------------------------------------------

def test_seats_with_can_move_asks_the_buyer_and_moves_nothing(setup):
    d, calls, answers = setup
    answers["/api/activate"] = {"ok": True, "status": 409,
                                "data": {**SEATS, "can_move": True, "moves_left": 2, "next_move_at": None}}
    with pytest.raises(license_mod.MoveQuestion) as e:
        license_mod.activate(SHOP_KEY)
    assert str(e.value) == ("This licence is active on another computer. Move it to this computer? "
                            "The other computer goes back to the free version. Moves left in 12 months: 2 of 3.")
    assert "move" not in calls[0][1]
    assert record(d) is None


def test_move_it_here_sends_move_and_saves_the_token(setup):
    d, calls, answers = setup
    tok = token()
    answers["/api/activate"] = {"ok": True, "status": 200,
                                "data": {"token": tok, "how": "moved", "moves_left": 1, "next_move_at": None}}
    license_mod.activate(SHOP_KEY, move=True)
    assert calls[0][1]["move"] is True
    assert set(calls[0][1]) == {"key", "mid", "platform", "product", "move", "caps"}
    assert record(d)["token"] == tok


def test_move_wait_says_the_date(setup):
    _, _, answers = setup
    at = 1803000000  # 2027-02-19 UTC
    answers["/api/activate"] = {"ok": True, "status": 409,
                                "data": {**SEATS, "can_move": False, "moves_left": 2, "next_move_at": at}}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert not isinstance(e.value, license_mod.MoveQuestion)
    assert str(e.value) == ("The next move is possible from 2027-02-19. Need it sooner? "
                            "Write to hello@captainmunar.com with your key.")


def test_three_moves_used(setup):
    _, _, answers = setup
    answers["/api/activate"] = {"ok": True, "status": 409,
                                "data": {**SEATS, "can_move": False, "moves_left": 0, "next_move_at": 1803000000}}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert str(e.value) == ls.MOVES_USED


def test_server_sentence_after_move_is_shown(setup):
    _, _, answers = setup
    msg = "This licence was moved on 2026-12-11. The next move is possible from 2027-01-10. Need it sooner? Write to hello@captainmunar.com with your key."
    answers["/api/activate"] = {"ok": True, "status": 409, "data": {"error": "move_wait", "message": msg}}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY, move=True)
    assert str(e.value) == msg


def test_old_server_answer_without_can_move_shows_a_sentence(setup):
    # The server before the new rules sent no can_move: no question.
    _, _, answers = setup
    answers["/api/activate"] = {"ok": True, "status": 409, "data": dict(SEATS)}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert not isinstance(e.value, license_mod.MoveQuestion)
    assert str(e.value)


def test_move_away_frees_this_computer(setup):
    d, calls, answers = setup
    save(d, token())
    answers["/api/release"] = {"ok": True, "status": 200, "data": {"ok": True}}
    assert license_mod.move_away() == ls.RELEASE_DONE
    assert calls[0] == ("/api/release", {"key": SHOP_KEY, "mid": license_mod.get_machine_fingerprint(),
                                         "platform": "windows"})
    assert record(d) is None


@pytest.mark.parametrize("answer", [
    {"ok": False, "error": "unreachable"},
    {"ok": True, "status": 409, "data": {"error": "move_wait", "message": "The next move is possible from 2027-01-10."}},
    {"ok": True, "status": 503, "data": {"error": "busy", "message": "The licence server is busy."}},
    license_mod.HardTimeoutError("slow"),
])
def test_move_away_keeps_pro_on_any_error(setup, answer):
    d, _, answers = setup
    tok = token()
    save(d, tok)
    answers["/api/release"] = answer
    with pytest.raises(license_mod.LicenseError):
        license_mod.move_away()
    assert record(d)["token"] == tok


# --- offline allowance -------------------------------------------------------

def test_no_line_before_the_warning_window(setup):
    d, _, _ = setup
    save(d, token(wd=60))
    lines = license_mod.licence_lines()
    assert lines["offline_line"] == "" and lines["renew_line"] == "" and lines["can_move_away"] is True


def test_warning_from_60_days_before_the_end(setup):
    d, _, _ = setup
    now = time.time()
    save(d, token(iat=now - 300 * DAY, wd=60))  # 65 days left
    assert license_mod.licence_lines(now)["offline_line"] == ""
    later = now + 5 * DAY + 3600  # a little under 60 days left
    assert license_mod.licence_lines(later)["offline_line"] == "Pro needs to go online once in the next 60 days."
    assert license_mod.status(later)["plan"] == "pro"  # never blocks


def test_last_day_and_rounding_up():
    now = 1_000_000.0
    assert ls.offline_days_left({"exp": now + 3600, "wd": 60}, now) == 1
    assert ls.offline_line(1) == "Pro needs to go online once in the next 1 day."
    assert ls.offline_days_left({"exp": now + 10.5 * DAY, "wd": 60}, now) == 11
    assert ls.offline_days_left({"exp": now + 10 * DAY}, now) == 10  # no wd: 60
    assert ls.offline_days_left({"exp": now - 1, "wd": 60}, now) is None


def test_after_the_end_go_online_line_and_free(setup):
    d, _, _ = setup
    now = time.time()
    save(d, token(iat=now - 400 * DAY))
    lines = license_mod.licence_lines(now)
    assert lines["renew_line"] == "Connect to the internet once to renew your licence (no charge)."
    assert license_mod.has_valid_local_activation() is False
    assert record(d) is not None  # kept: the next renewal brings Pro back


def test_old_730_day_token_stays_good_until_its_end(setup):
    d, _, _ = setup
    save(d, token(iat=time.time() - 500 * DAY, days=730))
    assert license_mod.has_valid_local_activation() is True


# --- daily silent check ------------------------------------------------------

def _check_answer(answers, status=200, data=None, ok=True):
    answers["/api/check"] = {"ok": ok, "status": status, "data": data if data is not None else {}}


def test_check_sends_only_key_hashed_id_platform_product(setup):
    d, calls, answers = setup
    save(d, token())
    _check_answer(answers, data={"status": "ok"})
    assert license_mod.check_quietly() == "ok"
    path, body = calls[0]
    assert path == "/api/check"
    assert body == {"key": SHOP_KEY, "mid": license_mod.get_machine_fingerprint(),
                    "platform": "windows", "product": "carmenpdf"}


def test_check_at_most_once_a_day(setup):
    d, calls, answers = setup
    save(d, token())
    _check_answer(answers, data={"status": "ok"})
    now = time.time()
    assert license_mod.check_quietly(now) == "ok"
    assert license_mod.check_quietly(now + 3 * 3600) == "none"
    assert license_mod.check_quietly(now + DAY + 1) == "ok"
    assert len(calls) == 2


@pytest.mark.parametrize("reason", ["refunded", "freed"])
def test_refunded_or_freed_ends_pro_only_at_the_next_start(setup, reason):
    d, _, answers = setup
    save(d, token())
    _check_answer(answers, data={"status": reason})
    assert license_mod.check_quietly() == "ended"
    assert license_mod.status()["plan"] == "pro"  # this session goes on
    assert record(d)["ended"] == reason
    line = license_mod.begin_session()
    assert line == ls.ended_line(reason)
    assert record(d) is None
    assert license_mod.has_valid_local_activation() is False
    assert license_mod.licence_lines()["notice"] == line
    assert license_mod.begin_session() is None  # said once


def test_ended_lines_words():
    assert ls.ended_line("refunded") == "This licence has ended. Questions: hello@captainmunar.com."
    assert ls.ended_line("freed") == ("This licence is now active on another computer. To use Pro here, "
                                      "enter the key again (Settings > Licence).")


@pytest.mark.parametrize("status,data", [
    (200, {"status": "ok"}),
    (200, {"status": "unknown"}),
    (200, {"status": "REFUNDED"}),
    (200, {"status": "refunded "}),
    (200, {}),
    (200, {"error": "refunded"}),
    (404, {"status": "refunded"}),   # not a 200: changes nothing
    (429, {"error": "rate", "message": "Too many tries. Wait an hour."}),
    (500, {"error": "server"}),
    (503, {"status": "freed"}),
])
def test_any_other_answer_keeps_pro(setup, status, data):
    d, _, answers = setup
    tok = token()
    save(d, tok)
    _check_answer(answers, status=status, data=data)
    assert license_mod.check_quietly() in ("ok", "error")
    kept = record(d)
    kept.pop("seen", None)  # the latest time seen (the clock control) may be noted
    assert kept == {"license_key": SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint(), "token": tok}
    assert license_mod.begin_session() is None
    assert license_mod.has_valid_local_activation() is True


@pytest.mark.parametrize("failure", [
    {"ok": False, "error": "unreachable"},          # DNS, blocked port, no network
    license_mod.HardTimeoutError("slow"),           # the hard time limit
    license_mod.WorkerCallError("broken output"),   # a firewall page, not JSON
])
def test_network_failure_keeps_pro_and_tries_again_in_an_hour(setup, failure):
    d, calls, answers = setup
    tok = token()
    save(d, tok)
    answers["/api/check"] = failure
    now = time.time()
    assert license_mod.check_quietly(now) == "error"
    assert record(d)["token"] == tok
    assert license_mod.check_quietly(now + 600) == "none"
    _check_answer(answers, data={"status": "ok"})
    assert license_mod.check_quietly(now + 3601) == "ok"
    assert license_mod.has_valid_local_activation() is True


def test_firewall_page_reaches_the_worker_as_no_json(monkeypatch):
    # A captive portal page: status 200 but HTML. post() gives {}; no end.
    class R:
        status_code = 200

        def json(self):
            raise ValueError("not json")
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: R())
    code, data = ls.post("/api/check", {})
    assert (code, data) == (200, {})
    assert ls.check_says_ended(code, data) is None


def test_no_check_without_a_shop_licence(setup):
    d, calls, answers = setup
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": "owner-or-older-key", "fingerprint": license_mod.get_machine_fingerprint()}))
    assert license_mod.check_quietly() == "none"
    assert calls == []


def test_no_check_with_an_expired_token(setup):
    d, calls, _ = setup
    save(d, token(iat=time.time() - 400 * DAY))
    assert license_mod.check_quietly() == "none"
    assert calls == []


def test_mark_is_not_put_on_a_key_entered_again_meanwhile(setup):
    d, _, answers = setup
    old = token(iat=time.time() - 10)
    save(d, old)
    new = token()
    answers["/api/check"] = {"ok": True, "status": 200, "data": {"status": "freed"}}

    real = license_mod._shop_via_worker

    def swap_then_answer(path, body):
        save(d, new)  # the buyer entered the key again while the check ran
        return real(path, body)
    license_mod._shop_via_worker = swap_then_answer
    try:
        assert license_mod.check_quietly() == "ok"
    finally:
        license_mod._shop_via_worker = real
    assert "ended" not in record(d)


def test_activation_clears_the_old_notice(setup):
    d, _, answers = setup
    save(d, token(), ended="freed")
    license_mod.begin_session()
    assert license_mod.licence_lines()["notice"]
    answers["/api/activate"] = {"ok": True, "status": 200, "data": {"token": token()}}
    license_mod.activate(SHOP_KEY)
    assert license_mod.licence_lines()["notice"] == ""


def test_background_round_runs_renewal_then_check(setup, monkeypatch):
    order = []
    monkeypatch.setattr(license_mod, "renew_quietly", lambda: order.append("renew") or "none")
    monkeypatch.setattr(license_mod, "check_quietly", lambda: order.append("check") or "none")
    t = license_mod.start_quiet_renewal(first_wait=0, every=0, rounds=2)
    t.join(5)
    assert order == ["renew", "check", "renew", "check"]


def test_worker_allows_the_check_path(monkeypatch):
    import contextlib
    import io
    from app import worker
    monkeypatch.setattr(ls, "post", lambda path, body: (200, {"status": "ok"}))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        worker.run("shop-call", ["/api/check", "{}"])
    assert json.loads(out.getvalue()) == {"ok": True, "status": 200, "data": {"status": "ok"}}


# --- the sandbox switch and the help line -----------------------------------

def test_server_is_live_unless_the_sandbox_switch_is_set(monkeypatch):
    monkeypatch.delenv(ls.SERVER_SWITCH, raising=False)
    assert ls.server_url() == "https://licence.captainmunar.com"
    monkeypatch.setenv(ls.SERVER_SWITCH, "sandbox")
    assert ls.server_url() == ls.SANDBOX_URL
    monkeypatch.setenv(ls.SERVER_SWITCH, "https://somewhere.example")
    assert ls.server_url() == "https://licence.captainmunar.com"

def test_the_packed_program_never_uses_the_sandbox(monkeypatch):
    """The program the installer puts on a computer (packed by
    PyInstaller: sys.frozen is set) always talks to the live server."""
    import sys
    monkeypatch.setenv(ls.SERVER_SWITCH, "sandbox")
    assert ls.server_url() == ls.SANDBOX_URL  # a run from the source
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert ls.server_url() == "https://licence.captainmunar.com"
    for value in ("SANDBOX", " sandbox ", ls.SANDBOX_URL, "1"):
        monkeypatch.setenv(ls.SERVER_SWITCH, value)
        assert ls.server_url() == "https://licence.captainmunar.com"


def test_lost_key_door_and_wording():
    assert ls.LOST_KEY_URL == "https://captainmunar.com/trimstab/thanks.html"
    assert ls.LOST_KEY_BUTTON == "Send email in case you lost your keys"


def test_no_em_dash_and_no_accusing_words_in_the_sentences():
    texts = [v for k, v in vars(ls).items() if k.isupper() and isinstance(v, str)]
    for t in texts:
        assert "—" not in t and "–" not in t
        for bad in ("stolen", "piracy", "pirate", "illegal", "shared"):
            assert bad not in t.lower()
