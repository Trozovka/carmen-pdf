"""Free, trial and Pro: what each may do."""
import json

import pytest

from app import license as license_mod
from app.api import Api

DAY = 86400


def _start_trial(days_ago: float, now: float = 1_000_000_000.0) -> float:
    (license_mod.app_data_dir() / license_mod.TRIAL_FILENAME).write_text(
        json.dumps({"started": now - days_ago * DAY}))
    return now


def test_first_start_begins_a_30_day_trial():
    assert license_mod.TRIAL_DAYS == 30
    assert license_mod.status(now=1000.0) == {"plan": "trial", "trial_days_left": 30}
    saved = json.loads((license_mod.app_data_dir() / license_mod.TRIAL_FILENAME).read_text())
    assert saved["started"] == 1000.0


def test_trial_counts_down_and_ends():
    now = _start_trial(29.5)
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 1}
    now = _start_trial(30)
    assert license_mod.status(now) == {"plan": "free", "trial_days_left": 0}
    assert not license_mod.pro_allowed(now)


def test_clock_set_back_does_not_extend_the_trial():
    now = _start_trial(-5)
    assert license_mod.status(now)["plan"] == "free"


def test_damaged_trial_file_means_free_not_a_crash():
    (license_mod.app_data_dir() / license_mod.TRIAL_FILENAME).write_text("not json")
    assert license_mod.status() == {"plan": "free", "trial_days_left": 0}


def test_activated_key_is_pro_even_after_the_trial():
    now = _start_trial(400)
    license_mod._save_activation("KEY", license_mod.get_machine_fingerprint())
    assert license_mod.status(now) == {"plan": "pro", "trial_days_left": 0}
    assert license_mod.pro_allowed(now)


def test_key_from_another_computer_is_not_pro():
    now = _start_trial(400)
    license_mod._save_activation("KEY", "another-machine")
    assert license_mod.status(now)["plan"] == "free"


# --- the second copy of the trial start date ---------------------------------

def _trial_files():
    return license_mod._trial_file(), license_mod._trial_copy_file()


def test_first_start_writes_the_start_date_twice_and_calls_no_server(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("the trial never calls the server")
    monkeypatch.setattr(license_mod, '_shop_via_worker', no_call)
    now = 1_700_000_000.0
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 30}
    main, copy = _trial_files()
    assert main.parent != copy.parent and license_mod.app_data_dir() not in copy.parents
    assert json.loads(main.read_text())["started"] == now
    assert json.loads(copy.read_text())["started"] == now


def test_deleting_one_copy_does_not_restart_the_trial():
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    later = now + 31 * DAY
    main.unlink()
    assert license_mod.status(later) == {"plan": "free", "trial_days_left": 0}
    assert json.loads(main.read_text())["started"] == now  # put back
    copy.unlink()
    assert license_mod.status(later) == {"plan": "free", "trial_days_left": 0}
    assert json.loads(copy.read_text())["started"] == now


def test_the_earlier_date_wins_and_both_copies_agree_again():
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    # the plain file is given a later start by hand
    main.write_text(json.dumps({"started": now + 25 * DAY}))
    assert license_mod.status(now + 29.5 * DAY) == {"plan": "trial", "trial_days_left": 1}
    assert license_mod.status(now + 30 * DAY)["plan"] == "free"
    assert json.loads(main.read_text())["started"] == now
    # the plain file is the earlier one: the copy follows it
    main.write_text(json.dumps({"started": now - 10 * DAY}))
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 20}
    assert json.loads(copy.read_text())["started"] == now - 10 * DAY
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 20}


def test_trial_of_an_earlier_version_goes_on_unchanged():
    now = _start_trial(12)  # only the plain file, as earlier versions wrote it
    main, copy = _trial_files()
    before = main.read_bytes()
    assert not copy.exists()
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 18}
    assert main.read_bytes() == before
    assert json.loads(copy.read_text())["started"] == now - 12 * DAY


def test_a_changed_or_borrowed_second_copy_ends_the_trial(monkeypatch):
    now = 1_700_000_000.0
    license_mod.status(now)
    main, copy = _trial_files()
    good = copy.read_text()
    # the date in the copy changed by hand
    copy.write_text(json.dumps(dict(json.loads(good), started=now + 20 * DAY)))
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}
    # not readable at all: free, not a crash
    copy.write_text("not json")
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}
    # the genuine copy again: the trial goes on
    copy.write_text(good)
    assert license_mod.status(now + DAY) == {"plan": "trial", "trial_days_left": 29}
    # a copy brought over from another computer
    monkeypatch.setattr(license_mod, "get_machine_fingerprint", lambda: "9" * 64)
    assert license_mod.status(now + DAY) == {"plan": "free", "trial_days_left": 0}


def test_second_copy_that_cannot_be_written_never_costs_the_trial(tmp_path, monkeypatch):
    blocker = tmp_path / "a-file-not-a-folder"
    blocker.write_text("x")
    monkeypatch.setattr(license_mod, "_trial_copy_file", lambda: blocker / "inside" / "start.json")
    now = 1_700_000_000.0
    assert license_mod.status(now) == {"plan": "trial", "trial_days_left": 30}
    assert license_mod.status(now + 3 * DAY) == {"plan": "trial", "trial_days_left": 27}


def _expire_trial(monkeypatch):
    monkeypatch.setattr(license_mod, "trial_days_left", lambda now=None: 0)


EDIT_CALLS = [
    ("edit_add_text", (0, 10, 10, "x", 12, "#000000")),
    ("edit_add_shape", (0, "rect", 1, 1, 9, 9, "#000000", None, 1)),
    ("edit_add_redaction", (0, 1, 1, 9, 9, "#000000")),
    ("edit_add_highlight", (0, 1, 1, 9, 9, "#ffff00")),
    ("edit_find_and_replace", ("a", "b")),
    ("edit_save", ()),
]


@pytest.mark.parametrize("name,args", EDIT_CALLS)
def test_free_version_refuses_the_page_editor(monkeypatch, name, args):
    _expire_trial(monkeypatch)
    api = Api()
    result = getattr(api, name)(*args)
    assert result["ok"] is False and result["pro_required"] is True
    assert api.edit_dirty is False


def test_every_edit_method_is_guarded(monkeypatch):
    _expire_trial(monkeypatch)
    import inspect
    names = [n for n in dir(Api) if n.startswith("edit_")]
    assert len(names) >= 14
    for n in names:
        body = inspect.getsource(getattr(Api, n))
        assert "_require_pro()" in body or "_edit_gate()" in body, n
    assert "_require_pro()" in inspect.getsource(Api._edit_gate)


def test_free_version_keeps_the_everyday_tools(monkeypatch, make_pdf):
    _expire_trial(monkeypatch)
    import base64
    api = Api()
    data = base64.b64encode(open(make_pdf("a.pdf", 3), "rb").read()).decode()
    assert api.load_pdf_bytes("a.pdf", data)["ok"]
    assert api.run_rotate("1", 90)["ok"]
    assert api.run_delete("1")["ok"]
    assert api.get_document_info()["page_count"] == 2


def test_status_for_the_screen_has_price_and_link():
    st = Api().get_licence_status()
    assert st["plan"] == "trial" and st["trial_days_left"] == 30
    assert st["price"] == "USD 12, one payment"
    assert st["buy_url"] == "https://captainmunar.com/carmen/#buy"


def test_activate_licence_reports_a_bad_key_plainly(monkeypatch):
    def refuse(key):
        raise license_mod.LicenseError("This key is not valid. Check it and try again.")
    monkeypatch.setattr(license_mod, "activate", refuse)
    assert Api().activate_licence("x") == {"ok": False, "error": "This key is not valid. Check it and try again."}


def test_suggestion_opens_a_mail_to_the_public_address(monkeypatch):
    opened = []
    import app.api as api_mod
    monkeypatch.setattr(api_mod.webbrowser, "open", opened.append)
    api = Api()
    assert api.open_suggestion_mail("  ")["ok"] is False and not opened
    assert api.open_suggestion_mail("Please add page numbers & stamps")["ok"]
    assert opened[0].startswith("mailto:hello@captainmunar.com?subject=Carmen%20PDF%20suggestion")
    assert "page%20numbers%20%26%20stamps" in opened[0]


def test_no_file_stays_open_after_loading_or_running_a_tool(make_pdf):
    """Windows cannot overwrite an open file. The working document must be
    held in memory, so a second tool can write over the first result and
    the user's own file is never locked. (Found 4 Dec 2026: on Windows
    Delete then Rotate failed with "Access is denied".)"""
    import base64
    import os
    api = Api()
    src = make_pdf("chain.pdf", 4)
    assert api._load_from_path(src)["loaded"]
    assert not api.doc.name              # opened from bytes, not from the file
    os.remove(src)                        # the user's file is free
    assert api.run_delete("1")["ok"]
    first_result = api.original_path
    assert not api.doc.name
    assert api.run_rotate("", 90)["ok"]  # writes over the first result
    assert api.original_path == first_result
    assert api.doc.page_count == 3 and api.doc[0].rotation == 90
    data = base64.b64encode(open(first_result, "rb").read()).decode()
    assert api.load_pdf_bytes("again.pdf", data)["ok"]
    assert api.load_pdf_bytes("again2.pdf", data)["ok"]  # second drop over the same temp file


def test_a_start_date_given_as_a_whole_number_keeps_the_second_copy_good():
    """Review of 24 Dec 2026: the second copy's check was made of the date
    as it was given (1000) but checked against the date as read back
    (1000.0), so a whole-number date ended the trial at the next start."""
    assert license_mod.status(now=1_700_000_000) == {"plan": "trial", "trial_days_left": 30}
    assert license_mod.status(now=1_700_000_000 + DAY) == {"plan": "trial", "trial_days_left": 29}
