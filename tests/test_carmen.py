"""Carmen PDF 2.1.0: the rename keeps old installs working, preferences,
passwords, Redact, and the small tools. Temporary folders only."""
import base64
import json
import os
from pathlib import Path
from unittest.mock import MagicMock

import fitz
import pikepdf
import pytest
from PIL import Image

from app import api as api_module
from app import license as license_mod
from app import output_paths, pdf_ops, settings, update_check
from app.api import Api
from app.version import APP_NAME, APP_VERSION


@pytest.fixture
def api():
    instance = Api()
    yield instance
    instance.shutdown()


def _text_pdf(folder, name="doc.pdf", text="Hello world", pages=1):
    doc = fitz.open()
    for n in range(pages):
        page = doc.new_page(width=300, height=300)
        page.insert_text((40, 60), f"{text} p{n + 1}", fontsize=12)
    out = Path(folder) / name
    doc.save(out)
    doc.close()
    return str(out)


def _protected_pdf(folder, password="s3cret", name="locked.pdf"):
    plain = _text_pdf(folder, "plain_for_lock.pdf", "Top secret cargo")
    out = Path(folder) / name
    pdf_ops.encrypt_pdf(plain, str(out), password)
    return str(out)


# --- name and version --------------------------------------------------------

def test_name_and_version():
    assert APP_NAME == "Carmen PDF"
    assert APP_VERSION == "2.2.0"


def test_version_is_the_same_in_every_file():
    root = Path(__file__).resolve().parent.parent
    assert "AppVersion=2.2.0" in (root / "installer.iss").read_text()
    assert "VersionInfoVersion=2.2.0.0" in (root / "installer.iss").read_text()
    info = (root / "version_info.txt").read_text()
    assert "filevers=(2, 2, 0, 0)" in info and "u'ProductVersion', u'2.2.0.0'" in info
    assert "prodvers=(2, 2, 0, 0)" in info and "u'FileVersion', u'2.2.0.0'" in info


def test_installer_keeps_the_app_id_and_removes_the_old_program():
    text = (Path(__file__).resolve().parent.parent / "installer.iss").read_text()
    assert "AppId={{2F1E7E2A-6C6B-4B0A-9B2C-9C6E2E9F6B10}}" in text
    assert "AppName=Carmen PDF" in text
    assert r"DefaultDirName={autopf}\Carmen PDF" in text
    assert "OutputBaseFilename=CarmenPDFSetup" in text
    assert r"SetupIconFile=assets\app.ico" in text
    delete_section = text.split("[InstallDelete]")[1].split("\n[")[0]
    for old in (r"{app}\SimplePdfEditor.exe", r"{app}\KantanPDF.exe", "Simple PDF Editor.lnk", "Kantan PDF.lnk",
                r"{commonprograms}\Kantan PDF", r"{commonprograms}\Simple PDF Editor"):
        assert old in delete_section, old
    # the new program is never in the delete list
    assert "Carmen" not in delete_section
    icons = text.split("[Icons]")[1].split("\n[")[0]
    assert r'Name: "{group}\Carmen PDF"; Filename: "{app}\CarmenPDF.exe"' in icons
    assert r'Name: "{autodesktop}\Carmen PDF"; Filename: "{app}\CarmenPDF.exe"' in icons
    assert "Kantan" not in icons and "Simple" not in icons
    assert "LICENSE" in text and "THIRD-PARTY-NOTICES.md" in text


# --- settings folder: copied once from the old one ---------------------------

def test_old_licence_and_trial_are_copied_once(tmp_path):
    old, new = tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    old.mkdir()
    new.mkdir()
    (old / "activation.json").write_text('{"license_key": "K", "fingerprint": "F"}')
    (old / "trial.json").write_text('{"started": 123.0}')
    (old / "app.log").write_text("old log")

    copied = license_mod.migrate_old_app_data(old, new)

    assert sorted(copied) == ["activation.json", "trial.json"]
    assert json.loads((new / "activation.json").read_text()) == {"license_key": "K", "fingerprint": "F"}
    assert json.loads((new / "trial.json").read_text()) == {"started": 123.0}
    assert not (new / "app.log").exists()
    # The old folder is left as it was.
    assert sorted(p.name for p in old.iterdir()) == ["activation.json", "app.log", "trial.json"]


def test_copy_runs_only_once(tmp_path):
    old, new = tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    old.mkdir()
    new.mkdir()
    (old / "trial.json").write_text('{"started": 1.0}')
    license_mod.migrate_old_app_data(old, new)

    # Later the old file changes and the new one is removed by the user:
    # nothing is copied a second time.
    (old / "trial.json").write_text('{"started": 999.0}')
    (new / "trial.json").unlink()
    assert license_mod.migrate_old_app_data(old, new) == []
    assert not (new / "trial.json").exists()


def test_copy_never_overwrites_a_newer_file(tmp_path):
    old, new = tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    old.mkdir()
    new.mkdir()
    (old / "activation.json").write_text("old")
    (new / "activation.json").write_text("new")
    assert license_mod.migrate_old_app_data(old, new) == []
    assert (new / "activation.json").read_text() == "new"


def test_fresh_install_with_no_old_folder(tmp_path):
    new = tmp_path / "CarmenPDF"
    new.mkdir()
    assert license_mod.migrate_old_app_data(tmp_path / "SimplePdfEditor", new) == []
    assert (new / license_mod.MIGRATED_MARKER).exists()


def test_kantan_settings_are_copied_with_the_preferences(tmp_path):
    kantan, simple, new = tmp_path / "KantanPDF", tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    for d in (kantan, simple, new):
        d.mkdir()
    (kantan / "activation.json").write_text('{"license_key": "K2", "fingerprint": "F"}')
    (kantan / "trial.json").write_text('{"started": 200.0}')
    (kantan / "settings.json").write_text('{"output_mode": "ask", "theme": "night"}')
    (kantan / "migrated-from-simple-pdf-editor.txt").write_text("x")
    (simple / "activation.json").write_text('{"license_key": "K1", "fingerprint": "F"}')
    (simple / "trial.json").write_text('{"started": 100.0}')
    before = {p: p.read_bytes() for d in (kantan, simple) for p in d.iterdir()}

    copied = license_mod.migrate_old_app_data([kantan, simple], new)

    assert sorted(copied) == ["activation.json", "settings.json", "trial.json"]
    # the Kantan folder is the newer one: its files win
    assert json.loads((new / "activation.json").read_text())["license_key"] == "K2"
    assert json.loads((new / "trial.json").read_text()) == {"started": 200.0}
    assert json.loads((new / "settings.json").read_text())["output_mode"] == "ask"
    assert sorted(p.name for p in new.iterdir()) == sorted(
        ["activation.json", "settings.json", "trial.json", license_mod.MIGRATED_MARKER])
    # both old folders are left exactly as they were
    assert {p: p.read_bytes() for d in (kantan, simple) for p in d.iterdir()} == before


def test_a_file_missing_in_the_kantan_folder_comes_from_the_simple_folder(tmp_path):
    kantan, simple, new = tmp_path / "KantanPDF", tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    for d in (kantan, simple, new):
        d.mkdir()
    (kantan / "trial.json").write_text('{"started": 200.0}')
    (simple / "activation.json").write_text('{"license_key": "K1", "fingerprint": "F"}')
    copied = license_mod.migrate_old_app_data([kantan, simple], new)
    assert sorted(copied) == ["activation.json", "trial.json"]
    assert json.loads((new / "trial.json").read_text()) == {"started": 200.0}


def test_only_the_simple_folder_is_there(tmp_path):
    simple, new = tmp_path / "SimplePdfEditor", tmp_path / "CarmenPDF"
    simple.mkdir()
    new.mkdir()
    (simple / "activation.json").write_text('{"license_key": "K1", "fingerprint": "F"}')
    assert license_mod.migrate_old_app_data([tmp_path / "KantanPDF", simple], new) == ["activation.json"]


def test_old_folder_names_are_the_real_ones():
    assert license_mod.APP_DATA_FOLDER_NAME == "CarmenPDF"
    assert license_mod.OLD_APP_DATA_FOLDER_NAMES == ("KantanPDF", "SimplePdfEditor")


@pytest.mark.parametrize("old_name", ["KantanPDF", "SimplePdfEditor"])
def test_app_data_dir_carries_the_old_activation_over(tmp_path, monkeypatch, old_name):
    fake_home = tmp_path / "home"
    old = fake_home / ".config" / old_name
    old.mkdir(parents=True)
    # the name first: the fingerprint is worked out differently on Windows
    monkeypatch.setattr(license_mod.os, "name", "posix")
    fingerprint = license_mod.get_machine_fingerprint()
    (old / "activation.json").write_text(json.dumps({"license_key": "K", "fingerprint": fingerprint}))
    monkeypatch.setattr(license_mod.Path, "home", lambda: fake_home)
    # the real function, not the conftest stand-in
    monkeypatch.setattr(license_mod, "app_data_dir", _REAL_APP_DATA_DIR)

    d = license_mod.app_data_dir()

    assert d == fake_home / ".config" / "CarmenPDF"
    assert license_mod.has_valid_local_activation() is True
    assert license_mod.status()["plan"] == "pro"
    assert (old / "activation.json").exists()


_REAL_APP_DATA_DIR = license_mod.app_data_dir


@pytest.mark.skipif(os.name != "nt", reason="the Windows settings folder")
@pytest.mark.parametrize("old_name", ["KantanPDF", "SimplePdfEditor"])
def test_app_data_dir_carries_the_old_activation_over_on_windows(tmp_path, monkeypatch, old_name):
    appdata = tmp_path / "AppData" / "Roaming"
    old = appdata / old_name
    old.mkdir(parents=True)
    fingerprint = license_mod.get_machine_fingerprint()
    (old / "activation.json").write_text(json.dumps({"license_key": "K", "fingerprint": fingerprint}))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(license_mod, "app_data_dir", _REAL_APP_DATA_DIR)

    d = license_mod.app_data_dir()

    assert d == appdata / "CarmenPDF"
    assert license_mod.has_valid_local_activation() is True
    # the old folder is left as it was
    assert (old / "activation.json").is_file()


def test_owner_key_is_read_from_either_variable(monkeypatch):
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY", "")
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY_KANTAN", "kantan-owner-key")
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY_CARMEN", "")
    license_mod.activate("kantan-owner-key")
    assert license_mod.has_valid_local_activation()


def test_owner_key_under_the_newest_name(monkeypatch):
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY", "")
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY_KANTAN", "")
    monkeypatch.setattr(license_mod, "OWNER_OVERRIDE_KEY_CARMEN", "carmen-owner-key")
    license_mod.activate("carmen-owner-key")
    assert license_mod.has_valid_local_activation()


def test_owner_key_variables_are_the_documented_ones():
    source = Path(license_mod.__file__).read_text()
    assert 'os.environ.get("SPE_OWNER_KEY", "")' in source
    assert 'os.environ.get("KANTAN_OWNER_KEY", "")' in source
    assert 'os.environ.get("CARMEN_OWNER_KEY", "")' in source
    # The licence itself is not touched in this version.
    assert license_mod.GUMROAD_PRODUCT_ID == "axdBgHZYRxhe_DwQrVCwog=="
    assert license_mod.GUMROAD_VERIFY_URL == "https://api.gumroad.com/v2/licenses/verify"


# --- output folder and update key ---------------------------------------------

def test_new_install_uses_the_new_output_folder(tmp_path, monkeypatch):
    home = tmp_path / "h"
    home.mkdir()
    monkeypatch.setattr(output_paths.Path, "home", lambda: home)
    assert output_paths.get_output_dir() == home / "Documents" / "Carmen PDF Output"


@pytest.mark.parametrize("old_name", ["Kantan PDF Output", "Simple PDF Editor Output"])
def test_existing_old_output_folder_stays_in_use(tmp_path, monkeypatch, old_name):
    home = tmp_path / "h"
    old = home / "Documents" / old_name
    old.mkdir(parents=True)
    monkeypatch.setattr(output_paths.Path, "home", lambda: home)
    assert output_paths.get_output_dir() == old
    assert not (home / "Documents" / "Carmen PDF Output").exists()


def test_with_both_old_output_folders_the_newer_one_is_used(tmp_path, monkeypatch):
    home = tmp_path / "h"
    for name in ("Kantan PDF Output", "Simple PDF Editor Output"):
        (home / "Documents" / name).mkdir(parents=True)
    monkeypatch.setattr(output_paths.Path, "home", lambda: home)
    assert output_paths.get_output_dir() == home / "Documents" / "Kantan PDF Output"


def test_a_carmen_output_folder_wins_over_the_old_ones(tmp_path, monkeypatch):
    home = tmp_path / "h"
    for name in ("Carmen PDF Output", "Kantan PDF Output"):
        (home / "Documents" / name).mkdir(parents=True)
    monkeypatch.setattr(output_paths.Path, "home", lambda: home)
    assert output_paths.get_output_dir() == home / "Documents" / "Carmen PDF Output"


def test_documents_folder_can_be_swapped_for_a_check_of_the_packed_program(tmp_path, monkeypatch):
    stand_in = tmp_path / "stand-in documents"
    stand_in.mkdir()
    monkeypatch.setenv(output_paths.DOCUMENTS_OVERRIDE_VARIABLE, str(stand_in))
    assert output_paths.get_output_dir() == stand_in / "Carmen PDF Output"
    # a folder that is not there is not made and not used
    monkeypatch.setenv(output_paths.DOCUMENTS_OVERRIDE_VARIABLE, str(tmp_path / "missing"))
    assert output_paths.get_output_dir().parent.name == "Documents"
    assert not (tmp_path / "missing").exists()
    monkeypatch.delenv(output_paths.DOCUMENTS_OVERRIDE_VARIABLE)
    assert output_paths.get_output_dir().parent.name == "Documents"


def _manifest_response(data):
    resp = MagicMock()
    resp.json.return_value = data
    resp.raise_for_status.return_value = None
    return resp


def test_update_check_reads_the_new_key(monkeypatch):
    data = {"carmen-pdf": {"version": "2.1.0", "url": "https://example.com/new"},
            "kantan-pdf": {"version": "2.0.0", "url": "https://example.com/kantan"},
            "simple-pdf-editor": {"version": "1.1.0", "url": "https://example.com/old"}}
    monkeypatch.setattr(update_check.requests, "get", lambda *a, **k: _manifest_response(data))
    assert update_check._fetch_manifest_entry(5)["version"] == "2.1.0"
    assert update_check.MANIFEST_KEY == "carmen-pdf"


def test_update_check_falls_back_to_the_kantan_key_first(monkeypatch):
    data = {"kantan-pdf": {"version": "2.0.0", "url": "https://example.com/kantan"},
            "simple-pdf-editor": {"version": "1.1.0", "url": "https://example.com/old"}}
    monkeypatch.setattr(update_check.requests, "get", lambda *a, **k: _manifest_response(data))
    assert update_check._fetch_manifest_entry(5)["version"] == "2.0.0"


def test_update_check_falls_back_to_the_old_key(monkeypatch):
    data = {"simple-pdf-editor": {"version": "1.1.0", "url": "https://example.com/old"}}
    monkeypatch.setattr(update_check.requests, "get", lambda *a, **k: _manifest_response(data))
    assert update_check._fetch_manifest_entry(5)["version"] == "1.1.0"


# --- preferences ----------------------------------------------------------------

def test_preferences_defaults_and_round_trip(api):
    prefs = api.get_preferences()
    assert (prefs["output_mode"], prefs["compress_preset"]) == ("app_folder", "standard")
    assert "theme" not in prefs

    saved = api.set_preferences({"compress_preset": "strong", "output_mode": "beside_source"})
    assert saved["ok"] and saved["compress_preset"] == "strong"
    assert settings.load() == {"output_mode": "beside_source", "compress_preset": "strong"}


def test_the_old_day_night_choice_is_dropped(api):
    # a settings file of Kantan PDF 2.0.0 still has the key
    (license_mod.app_data_dir() / settings.SETTINGS_FILENAME).write_text(
        json.dumps({"output_mode": "ask", "compress_preset": "strong", "theme": "night"}))
    assert settings.load() == {"output_mode": "ask", "compress_preset": "strong"}
    assert "theme" not in api.set_preferences({"theme": "night"})
    assert "theme" not in json.loads((license_mod.app_data_dir() / settings.SETTINGS_FILENAME).read_text())


def test_preferences_ignore_wrong_values(api):
    api.set_preferences({"compress_preset": "pink", "output_mode": "everywhere", "extra": 1})
    assert settings.load() == settings.DEFAULTS


def test_damaged_preferences_file_gives_defaults():
    (license_mod.app_data_dir() / settings.SETTINGS_FILENAME).write_text("{not json")
    assert settings.load() == settings.DEFAULTS


def test_save_beside_the_source_never_overwrites_the_original(api, tmp_path):
    src_dir = tmp_path / "ship papers"
    src_dir.mkdir()
    src = _text_pdf(src_dir, "report.pdf", pages=2)
    original_bytes = Path(src).read_bytes()
    api.set_preferences({"output_mode": "beside_source"})
    api._load_from_path(src)

    first = api.run_rotate("", 90)
    second = api.run_delete("1")

    assert first["ok"] and second["ok"]
    assert Path(first["output_path"]) == src_dir / "report (1).pdf"
    # the chain keeps writing its own result, not "(1) (1)"
    assert Path(second["output_path"]) == src_dir / "report (1).pdf"
    assert Path(src).read_bytes() == original_bytes
    assert sorted(p.name for p in src_dir.iterdir()) == ["report (1).pdf", "report.pdf"]


def test_dropped_file_with_beside_source_goes_to_the_app_folder(api, tmp_path):
    api.set_preferences({"output_mode": "beside_source"})
    data = base64.b64encode(Path(_text_pdf(tmp_path, pages=2)).read_bytes()).decode()
    assert api.load_pdf_bytes("dropped.pdf", data)["ok"]
    result = api.run_rotate("", 90)
    assert Path(result["output_dir"]) == output_paths.get_output_dir()


def test_ask_each_time_uses_the_save_dialog(api, tmp_path):
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    chosen = tmp_path / "picked" / "my result"
    chosen.parent.mkdir()
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (str(chosen),)

    result = api.run_rotate("", 90)

    assert result["ok"]
    assert Path(result["output_path"]) == chosen.with_name("my result.pdf")
    assert chosen.with_name("my result.pdf").is_file()
    args, kwargs = api._window.create_file_dialog.call_args
    assert args[0] == api_module.webview.SAVE_DIALOG and kwargs["save_filename"] == "doc.pdf"


def test_ask_each_time_cancel_changes_nothing(api, tmp_path):
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = None

    result = api.run_rotate("", 90)

    assert result == {"ok": False, "cancelled": True}
    assert api.doc[0].rotation == 0


def test_result_line_data_and_open_buttons(api, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(api_module, "_shell_open", opened.append)
    api._load_from_path(_text_pdf(tmp_path, pages=2))

    result = api.run_rotate("", 90)

    assert result["message"] == 'Rotated all pages by 90°. Saved as "doc.pdf" in the folder "Carmen PDF Output".'
    assert api.open_result(result["output_path"], "file")["ok"]
    assert api.open_result(result["output_path"], "folder")["ok"]
    assert opened == [result["output_path"], result["output_dir"]]


def test_open_result_refuses_a_path_the_app_did_not_write(api, tmp_path, monkeypatch):
    monkeypatch.setattr(api_module, "_shell_open", lambda p: pytest.fail("must not open"))
    assert api.open_result(str(tmp_path / "anything.exe"), "file")["ok"] is False


def test_existing_file_in_the_output_folder_is_not_overwritten(api, tmp_path):
    out_dir = output_paths.get_output_dir()
    (out_dir / "doc.pdf").write_text("someone else's file")
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    result = api.run_rotate("", 90)
    assert Path(result["output_path"]).name == "doc (1).pdf"
    assert (out_dir / "doc.pdf").read_text() == "someone else's file"


# --- password-protected files ------------------------------------------------------

def test_protected_file_asks_for_the_password(api, tmp_path):
    result = api._load_from_path(_protected_pdf(tmp_path))
    assert result["ok"] is False and result["needs_password"] is True
    assert api.get_document_info()["loaded"] is False


def test_wrong_password_gives_a_plain_message(api, tmp_path):
    api._load_from_path(_protected_pdf(tmp_path))
    result = api.open_with_password("wrong")
    assert result["ok"] is False and result["wrong_password"] is True
    assert result["error"] == "That password is not right. Try again."
    assert api.get_document_info()["loaded"] is False
    # and the right one still works after a wrong try
    assert api.open_with_password("s3cret")["loaded"] is True


def test_right_password_opens_and_tools_work(api, tmp_path):
    api._load_from_path(_protected_pdf(tmp_path))
    info = api.open_with_password("s3cret")
    assert info["loaded"] is True and info["has_password"] is True
    assert "Top secret cargo" in api.doc[0].get_text()
    assert api.get_document_bytes()["ok"]

    result = api.run_rotate("", 90)

    assert result["ok"] and "keeps the password" in result["message"]
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and not saved.authenticate("wrong") and saved.authenticate("s3cret")
    assert saved[0].rotation == 90
    saved.close()


def test_asking_for_a_password_keeps_the_document_that_was_open(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, "first.pdf"))
    api._load_from_path(_protected_pdf(tmp_path))
    assert api.get_document_info()["name"] == "first.pdf"
    api.cancel_password_open()
    assert api.open_with_password("s3cret")["ok"] is False


def test_dropped_protected_file(api, tmp_path):
    data = base64.b64encode(Path(_protected_pdf(tmp_path)).read_bytes()).decode()
    assert api.load_pdf_bytes("locked.pdf", data)["needs_password"] is True
    info = api.open_with_password("s3cret")
    assert info["loaded"] and info["name"] == "locked.pdf"
    assert api.original_path is None


def test_add_password(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    result = api.run_add_password("anchor-42")
    assert result["ok"]
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.Pdf.open(result["output_path"])
    with pikepdf.Pdf.open(result["output_path"], password="anchor-42") as pdf:
        assert len(pdf.pages) == 1
        assert pdf.encryption.bits == 256
    # the document stays usable in the app, and later results stay protected
    assert "Hello world" in api.doc[0].get_text()
    again = fitz.open(api.run_rotate("", 90)["output_path"])
    assert again.needs_pass
    again.close()


def test_add_password_needs_a_password(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    assert api.run_add_password("")["ok"] is False


def test_remove_password_needs_the_password(api, tmp_path):
    api._load_from_path(_protected_pdf(tmp_path))
    api.open_with_password("s3cret")

    refused = api.run_remove_password("guess")
    assert refused["ok"] is False and refused["error"] == "That password is not right. Try again."

    result = api.run_remove_password("s3cret")
    assert result["ok"]
    saved = fitz.open(result["output_path"])
    assert not saved.needs_pass and not saved.is_encrypted
    assert "Top secret cargo" in saved[0].get_text()
    saved.close()
    assert api.get_document_info()["has_password"] is False


def test_remove_password_on_a_file_without_one(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    assert api.run_remove_password("x")["error"] == "This file has no password."


def test_save_in_the_editor_keeps_the_password(api, tmp_path):
    api._load_from_path(_protected_pdf(tmp_path))
    api.open_with_password("s3cret")
    result = api.edit_apply_batch(
        [{"op": "text", "page": 0, "x": 40, "y": 120, "text": "note", "font_size": 12, "color": "#000000"}])
    assert result["ok"]
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("s3cret")
    assert "note" in saved[0].get_text()
    saved.close()


def test_split_parts_of_a_protected_file_stay_protected(api, tmp_path):
    plain = _text_pdf(tmp_path, "three.pdf", pages=3)
    locked = tmp_path / "three_locked.pdf"
    pdf_ops.encrypt_pdf(plain, str(locked), "pw")
    api._load_from_path(str(locked))
    api.open_with_password("pw")
    result = api.run_split("split", "1,2-3")
    assert result["ok"] and len(result["output_paths"]) == 2
    for p in result["output_paths"]:
        d = fitz.open(p)
        assert d.needs_pass
        d.close()


def test_merge_says_which_file_has_a_password(api, tmp_path):
    result = api.run_merge([_text_pdf(tmp_path, "a.pdf"), _protected_pdf(tmp_path)])
    assert result["ok"] is False
    assert '"locked.pdf" has a password' in result["error"]


# --- Redact ---------------------------------------------------------------------------

def _all_stream_bytes(path):
    blob = b""
    with pikepdf.Pdf.open(path) as pdf:
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Stream):
                try:
                    blob += obj.read_bytes()
                except Exception:
                    blob += obj.read_raw_bytes()
    return blob


def test_redact_removes_the_text_under_the_box_from_the_saved_file(api, tmp_path):
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Crew list for the agent", fontsize=12)
    page.insert_text((40, 120), "Passport N1234567", fontsize=12)
    page.insert_text((40, 180), "Signed by the Master", fontsize=12)
    src = tmp_path / "crew.pdf"
    doc.save(src)
    doc.close()
    # PyMuPDF writes the text into the page as hex digits.
    secret_hex = b"N1234567".hex().encode()
    assert secret_hex in _all_stream_bytes(src).lower()

    api._load_from_path(str(src))
    box = fitz.open(str(src))[0].search_for("Passport N1234567")[0]
    result = api.edit_apply_batch([{
        "op": "redaction", "page": 0, "fill": "#000000",
        "x0": box.x0 - 2, "y0": box.y0 - 2, "x1": box.x1 + 2, "y1": box.y1 + 2,
    }])
    assert result["ok"]

    saved = fitz.open(result["output_path"])
    text = saved[0].get_text()
    assert "Passport" not in text and "N1234567" not in text
    assert saved[0].search_for("N1234567") == []
    # the rest of the page is still there
    assert "Crew list for the agent" in text and "Signed by the Master" in text
    # no note or mark is left that still holds the box
    assert list(saved[0].annots()) == []
    saved.close()
    # and the words are not in any part of the saved file
    blob = _all_stream_bytes(result["output_path"])
    assert b"N1234567" not in blob and secret_hex not in blob.lower()
    assert b"Passport" not in blob and b"Passport".hex().encode() not in blob.lower()
    # (the other lines can still be found this way, so the check above means something)
    assert b"Signed by the Master" in blob or b"Signed by the Master".hex().encode() in blob.lower()


def test_redact_box_is_filled_black(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    result = api.edit_apply_batch([{"op": "redaction", "page": 0, "fill": "#000000",
                                    "x0": 30, "y0": 40, "x1": 200, "y1": 70}])
    saved = fitz.open(result["output_path"])
    pix = saved[0].get_pixmap()
    assert pix.pixel(100, 55) == (0, 0, 0)
    saved.close()


# --- pictures to PDF ---------------------------------------------------------------------

def _picture(folder, name, size=(400, 200), color=(200, 30, 30), mode="RGB"):
    path = Path(folder) / name
    Image.new(mode, size, color).save(path)
    return str(path)


def test_images_to_pdf_one_page_per_picture(api, tmp_path):
    paths = [_picture(tmp_path, "wide.png", (400, 200)), _picture(tmp_path, "tall.jpg", (200, 400))]
    result = api.run_images_to_pdf(paths, "a4")
    assert result["ok"] and result["page_count"] == 2
    saved = fitz.open(result["output_path"])
    assert saved.page_count == 2
    # wide picture on a page on its side, tall picture on an upright page
    assert (round(saved[0].rect.width), round(saved[0].rect.height)) == (842, 595)
    assert (round(saved[1].rect.width), round(saved[1].rect.height)) == (595, 842)
    assert len(saved[0].get_images()) == 1
    # the picture is really on the page: the middle is red
    r, g, b = saved[0].get_pixmap().pixel(421, 297)
    assert r > 150 and g < 80 and b < 80
    saved.close()
    assert api.get_document_info()["name"] == "pictures.pdf"


def test_images_to_pdf_page_the_size_of_the_picture(tmp_path):
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([_picture(tmp_path, "a.png", (960, 480))], str(out), "image")
    doc = fitz.open(out)
    assert round(doc[0].rect.width / doc[0].rect.height, 2) == 2.0
    doc.close()


def test_images_to_pdf_handles_see_through_pictures(tmp_path):
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([_picture(tmp_path, "clear.png", (100, 100), (0, 0, 0, 0), "RGBA")], str(out))
    doc = fitz.open(out)
    assert doc[0].get_pixmap().pixel(297, 421) == (255, 255, 255)
    doc.close()


def test_images_to_pdf_refuses_a_file_that_is_no_picture(api, tmp_path):
    fake = tmp_path / "not.png"
    fake.write_text("hello")
    result = api.run_images_to_pdf([str(fake)])
    assert result["ok"] is False and 'Could not read the picture "not.png"' in result["error"]
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_dropped_picture_is_checked(api, tmp_path):
    good = base64.b64encode(Path(_picture(tmp_path, "g.png")).read_bytes()).decode()
    assert api.save_temp_image("g.png", good)["ok"]
    assert api.save_temp_image("g.png", base64.b64encode(b"junk").decode())["ok"] is False
    assert api.save_temp_image("g.exe", good)["ok"] is False


# --- pages to pictures ---------------------------------------------------------------------

@pytest.mark.parametrize("fmt,pil_format", [("png", "PNG"), ("jpg", "JPEG")])
def test_export_pages_as_pictures(api, tmp_path, fmt, pil_format):
    api._load_from_path(_text_pdf(tmp_path, "manual.pdf", pages=3))
    result = api.run_export_images(fmt, 72, "")
    assert result["ok"] and len(result["output_paths"]) == 3
    folder = Path(result["output_dir"])
    assert folder.name == "manual pages"
    assert sorted(p.name for p in folder.iterdir()) == [f"manual_page{n}.{fmt}" for n in (1, 2, 3)]
    with Image.open(result["output_paths"][0]) as img:
        assert img.format == pil_format and img.size == (300, 300)
    # the current document is not changed by this tool
    assert api.get_document_info()["name"] == "manual.pdf"


def test_export_some_pages_at_higher_dpi_and_never_into_an_old_folder(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, "manual.pdf", pages=3))
    first = api.run_export_images("png", 150, "2")
    second = api.run_export_images("png", 150, "2")
    assert [Path(p).name for p in first["output_paths"]] == ["manual_page2.png"]
    assert Path(second["output_dir"]).name == "manual pages (1)"
    with Image.open(first["output_paths"][0]) as img:
        assert img.size == (625, 625)


def test_export_refuses_wrong_choices(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    assert api.run_export_images("bmp", 150, "")["ok"] is False
    assert api.run_export_images("png", 5000, "")["ok"] is False
    assert api.run_export_images("png", 150, "9")["ok"] is False
    assert list(output_paths.get_output_dir().iterdir()) == []


# --- document details -----------------------------------------------------------------------

def test_document_details_round_trip(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    assert api.get_document_details() == {"ok": True, "title": "", "author": "", "subject": "", "keywords": ""}

    result = api.run_set_details("Passage plan", "J. W. Munar", "Voyage 12", "plan, voyage")

    assert result["ok"]
    saved = fitz.open(result["output_path"])
    meta = saved.metadata
    assert (meta["title"], meta["author"], meta["subject"], meta["keywords"]) == \
        ("Passage plan", "J. W. Munar", "Voyage 12", "plan, voyage")
    assert "Hello world" in saved[0].get_text()
    saved.close()
    assert api.get_document_details()["title"] == "Passage plan"


def test_details_can_be_cleared(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    api.run_set_details("T", "A", "S", "K")
    api.run_set_details("", "", "", "")
    assert api.get_document_details() == {"ok": True, "title": "", "author": "", "subject": "", "keywords": ""}


# --- progress, page sizes, tools need a document ----------------------------------------------

def test_progress_text_is_given_while_a_job_runs(api, tmp_path, monkeypatch):
    seen = []
    real = pdf_ops.export_page_images

    def spy(*args, **kwargs):
        inner = kwargs["progress"]

        def progress(text):
            inner(text)
            seen.append(api.get_progress()["text"])
        kwargs["progress"] = progress
        return real(*args, **kwargs)

    monkeypatch.setattr(pdf_ops, "export_page_images", spy)
    api._load_from_path(_text_pdf(tmp_path, pages=3))
    api.run_export_images("png", 72, "")
    assert seen == ["Page 1 of 3", "Page 2 of 3", "Page 3 of 3"]
    assert api.get_progress() == {"ok": True, "text": ""}


def test_all_page_sizes_in_one_call(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, pages=3))
    assert api.get_page_sizes() == {"ok": True, "sizes": [[300.0, 300.0]] * 3}


@pytest.mark.parametrize("call", [
    lambda a: a.run_export_images("png", 150, ""),
    lambda a: a.run_set_details("t", "", "", ""),
    lambda a: a.run_add_password("x"),
    lambda a: a.run_remove_password("x"),
    lambda a: a.get_document_details(),
    lambda a: a.get_page_sizes(),
    lambda a: a.edit_apply_batch([]),
])
def test_new_tools_need_a_document(api, call):
    assert call(api) == {"ok": False, "error": "No document loaded."}


# --- a file with "permission" flags only, and the About links ---------------------------------

def test_file_with_permission_flags_only_opens_without_a_question(api, tmp_path):
    plain = _text_pdf(tmp_path, "flags_src.pdf", pages=2)
    flagged = tmp_path / "flags.pdf"
    with pikepdf.Pdf.open(plain) as pdf:
        pdf.save(flagged, encryption=pikepdf.Encryption(
            user="", owner="owner-only", R=6, allow=pikepdf.Permissions(extract=False, print_lowres=False)))

    info = api._load_from_path(str(flagged))
    assert info["loaded"] is True and info["has_password"] is False

    # every kind of tool still works on it
    assert api.get_document_bytes()["ok"]
    assert api.run_rotate("", 90)["ok"]
    assert api.edit_apply_batch(
        [{"op": "text", "page": 0, "x": 40, "y": 120, "text": "note", "font_size": 12, "color": "#000000"}])["ok"]
    assert api.run_set_details("T", "", "", "")["ok"]
    assert api.run_export_images("png", 72, "1")["ok"]
    result = api.run_delete("2")
    assert result["ok"]
    saved = fitz.open(result["output_path"])
    assert not saved.needs_pass and "note" in saved[0].get_text()
    saved.close()


def test_about_email_link_opens_only_the_public_address(api, monkeypatch):
    opened = []
    monkeypatch.setattr(api_module.webbrowser, "open", opened.append)
    assert api.open_external_url("mailto:hello@captainmunar.com")["ok"]
    assert api.open_external_url("mailto:someone@example.com")["ok"] is False
    assert api.open_external_url("file:///C:/Windows/system32/calc.exe")["ok"] is False
    assert opened == ["mailto:hello@captainmunar.com"]


def test_no_gmail_and_no_new_store_name_in_user_text():
    root = Path(__file__).resolve().parent.parent
    for rel in ("README.md", "THIRD-PARTY-NOTICES.md", "BUYER_DESCRIPTION.md", "BUYER_SUMMARY.txt",
                "installer.iss", "app/api.py", "main.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "gmail" not in text.lower(), rel
        assert "\u2014" not in text, f"{rel} has an em dash"
    for rel in ("README.md", "THIRD-PARTY-NOTICES.md", "app/api.py", "main.py"):
        assert "gumroad" not in (root / rel).read_text(encoding="utf-8").lower(), rel
    # messages the user can see from the licence check
    from app import license as lic
    import inspect
    for line in inspect.getsource(lic).splitlines():
        stripped = line.strip()
        if "LicenseError(" in line or (stripped.startswith('"') and not stripped.startswith('"""')):
            assert "Gumroad" not in line, line


def test_window_opens_bigger_with_a_bigger_windows_text_size():
    from app import window_size
    assert window_size.fit(100, 1920, 1032) == (1200, 800)
    # 134 % text on a 1920 x 1080 screen: wider, and as high as the screen allows
    assert window_size.fit(134, 1920, 1032) == (1608, 992)
    # a small screen: never bigger than the screen, never under the smallest size
    assert window_size.fit(225, 1366, 728) == (1326, 688)
    assert window_size.fit(100, 800, 560) == window_size.MIN_SIZE
    # an odd value or an unknown screen
    assert window_size.fit(0, 0, 0) == (1200, 800)
