"""Data-safety faults found in 1.1.0. Each test failed before its fix.

Never call monkeypatch.undo() in a test: it also takes away the autouse
patches of conftest.py that keep the tests out of the real Documents and
settings folders. Use `with monkeypatch.context() as m:` instead."""
import base64
import inspect
import os
import threading
import time

import fitz
import pytest

from app import api as api_module
from app import edit_ops
from app.api import Api

# A font with Cyrillic letters: Linux first, then Windows.
_CYRILLIC_FONT = next(
    (f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", r"C:\Windows\Fonts\arial.ttf")
     if os.path.isfile(f)),
    None,
)


@pytest.fixture
def api():
    instance = Api()
    yield instance
    instance.shutdown()


def _text_pdf(tmp_path, name="doc.pdf", text="Hello world", pages=1):
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page(width=300, height=300)
        page.insert_text((40, 60), text, fontsize=12)
    out = tmp_path / name
    doc.save(out)
    doc.close()
    return str(out)


# --- 1. a failed save must not leave the document closed ------------------

def test_save_keeps_the_document_open_when_the_target_is_locked(api, tmp_path, monkeypatch):
    api._load_from_path(_text_pdf(tmp_path))
    api.edit_add_text(0, 40, 100, "added", 12, "#000000")

    def locked(src, dst):
        raise PermissionError(13, "Access is denied")

    with monkeypatch.context() as m:
        m.setattr(api_module.os, "replace", locked)
        result = api.edit_save()

    assert result["ok"] is False
    assert result["error"] == "The file is open in another program. Close it there and save again."
    # The working document is still there, with the edit in it.
    assert api.doc is not None and not api.doc.is_closed
    assert "added" in api.doc[0].get_text()
    assert api.get_document_info()["loaded"] is True
    assert api.edit_dirty is True

    again = api.edit_save()
    assert again["ok"] is True
    saved = fitz.open(again["output_path"])
    assert "added" in saved[0].get_text()
    saved.close()


def test_failed_save_leaves_no_temp_file_behind(api, tmp_path, monkeypatch):
    from app import output_paths

    api._load_from_path(_text_pdf(tmp_path))
    monkeypatch.setattr(api_module.os, "replace",
                        lambda s, d: (_ for _ in ()).throw(PermissionError(13, "denied")))
    assert api.edit_save()["ok"] is False
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_batch_tool_reports_a_locked_target_plainly(api, tmp_path, monkeypatch):
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    monkeypatch.setattr(api_module.os, "replace",
                        lambda s, d: (_ for _ in ()).throw(PermissionError(13, "denied")))
    result = api.run_rotate("", 90)
    assert result["ok"] is False
    assert "open in another program" in result["error"]
    assert api.doc.page_count == 2


# --- 2. drawn objects are applied all together or not at all ---------------

def test_batch_apply_is_all_or_nothing(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    ops = [
        {"op": "text", "page": 0, "x": 40, "y": 100, "text": "FIRST", "font_size": 12, "color": "#000000"},
        {"op": "image", "page": 0, "x0": 10, "y0": 10, "x1": 50, "y1": 50,
         "data": base64.b64encode(b"this is not a picture").decode()},
    ]
    result = api.edit_apply_batch(ops)

    assert result["ok"] is False
    assert result["applied"] == 0
    # The first object must not be burned into the document.
    assert "FIRST" not in api.doc[0].get_text()
    assert "Hello world" in api.doc[0].get_text()


def test_batch_apply_saves_everything_when_all_objects_are_good(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    ops = [
        {"op": "text", "page": 0, "x": 40, "y": 100, "text": "FIRST", "font_size": 12, "color": "#000000"},
        {"op": "shape", "page": 0, "shape": "rectangle", "x0": 10, "y0": 150, "x1": 80, "y1": 200,
         "stroke": "#000000", "fill": None, "width": 1},
    ]
    result = api.edit_apply_batch(ops)

    assert result["ok"] is True
    assert result["applied"] == 2
    saved = fitz.open(result["output_path"])
    assert "FIRST" in saved[0].get_text()
    saved.close()
    assert api.edit_dirty is False


def test_batch_apply_restores_the_document_when_the_save_fails(api, tmp_path, monkeypatch):
    api._load_from_path(_text_pdf(tmp_path))
    ops = [{"op": "text", "page": 0, "x": 40, "y": 100, "text": "FIRST", "font_size": 12, "color": "#000000"}]

    with monkeypatch.context() as m:
        m.setattr(api_module.os, "replace",
                  lambda s, d: (_ for _ in ()).throw(PermissionError(13, "denied")))
        result = api.edit_apply_batch(ops)

    assert result["ok"] is False
    assert "open in another program" in result["error"]
    # Not applied: the object is still on the canvas, a second Save must
    # not write it twice.
    assert "FIRST" not in api.doc[0].get_text()

    result = api.edit_apply_batch(ops)
    assert result["ok"] is True
    assert api.doc[0].get_text().count("FIRST") == 1


def test_batch_apply_rejects_an_unknown_object(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path))
    result = api.edit_apply_batch([{"op": "nonsense", "page": 0}])
    assert result["ok"] is False


# --- 3. find and replace ----------------------------------------------------

def test_replacement_text_is_taken_literally(tmp_path):
    doc = fitz.open(_text_pdf(tmp_path, text="Price 100 USD"))
    changed = edit_ops.find_and_replace_all(doc, "USD", r"\1 \g<0> C:\new")
    assert changed == 1
    assert r"\1 \g<0> C:\new" in doc[0].get_text()


def test_count_matches_changes_nothing(tmp_path):
    doc = fitz.open(_text_pdf(tmp_path, text="cat and cat", pages=2))
    info = edit_ops.count_matches(doc, "cat")
    assert info == {"matches": 4, "pages": 2}
    assert [p.get_text().strip() for p in doc] == ["cat and cat", "cat and cat"]


def test_replace_refuses_letters_the_font_cannot_write(tmp_path):
    doc = fitz.open(_text_pdf(tmp_path, text="Hello world"))
    with pytest.raises(edit_ops.EditOpsError) as e:
        edit_ops.find_and_replace_all(doc, "world", "мир")
    assert "cannot write" in str(e.value)
    assert "Hello world" in doc[0].get_text()


@pytest.mark.skipif(_CYRILLIC_FONT is None, reason="no font with Cyrillic letters here")
def test_replace_refuses_when_the_line_itself_has_other_letters(tmp_path):
    # The whole line is written again in the built-in font, so a line with
    # non-Latin letters must be left alone even if the new word is Latin.
    doc = fitz.open()
    page = doc.new_page(width=300, height=300)
    page.insert_text((40, 60), "Hello Жук world", fontsize=12, fontname="F0",
                     fontfile=_CYRILLIC_FONT)
    if "Жук" not in page.get_text():
        pytest.skip("no Cyrillic font on this machine")
    before = page.get_text()
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.find_and_replace_all(doc, "world", "there")
    assert doc[0].get_text() == before


def test_api_replace_is_refused_as_a_whole(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, text="Hello world"))
    result = api.edit_find_and_replace("world", "世界")
    assert result["ok"] is False
    assert "Hello world" in api.doc[0].get_text()
    assert api.edit_dirty is False


def test_api_find_count(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, text="cat and cat"))
    result = api.edit_find_count("CAT", "dog")
    assert result == {"ok": True, "matches": 2, "pages": 1}


def test_add_text_refuses_letters_the_font_cannot_write(tmp_path):
    doc = fitz.open(_text_pdf(tmp_path))
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_text(doc, 0, 10, 10, "Привет")


# --- 4. one operation at a time ---------------------------------------------

def test_second_job_is_refused_while_the_first_one_runs(api, tmp_path, monkeypatch):
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    started, release = threading.Event(), threading.Event()
    real_rotate = api_module.pdf_ops.rotate_pages

    def slow_rotate(*args, **kwargs):
        started.set()
        release.wait(5)
        return real_rotate(*args, **kwargs)

    monkeypatch.setattr(api_module.pdf_ops, "rotate_pages", slow_rotate)
    results = {}
    t = threading.Thread(target=lambda: results.update(first=api.run_rotate("", 90)))
    t.start()
    assert started.wait(5)

    second = api.run_rotate("", 90)
    assert second["ok"] is False and second.get("busy") is True

    release.set()
    t.join(5)
    assert results["first"]["ok"] is True
    # Rotated once, not twice.
    assert api.doc[0].rotation == 90


def test_locked_methods_keep_their_argument_names_for_the_js_bridge(api):
    assert inspect.getfullargspec(api.run_rotate).args == ["self", "page_spec", "degrees"]
    assert inspect.getfullargspec(api.edit_save).args == ["self"]


# --- 5. closing the window waits for a running save -------------------------

def test_exit_waits_for_a_running_job(api):
    import main

    exited = []
    holder_started = threading.Event()

    def holder():
        with api._lock:
            holder_started.set()
            time.sleep(0.4)

    threading.Thread(target=holder).start()
    assert holder_started.wait(2)
    t0 = time.monotonic()
    main._exit_when_idle(api, grace=0.05, max_wait=5, exit_fn=lambda code: exited.append(time.monotonic() - t0))
    assert exited and exited[0] >= 0.3


def test_exit_does_not_wait_for_ever(api):
    import main

    exited = []
    stop = threading.Event()
    holder_started = threading.Event()

    def holder():
        with api._lock:
            holder_started.set()
            stop.wait(5)

    t = threading.Thread(target=holder)
    t.start()
    assert holder_started.wait(2)
    main._exit_when_idle(api, grace=0.01, max_wait=0.2, exit_fn=lambda code: exited.append(code))
    stop.set()
    t.join()
    assert exited == [0]


def test_document_info_does_not_wait_for_a_running_job(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    assert api.get_document_info()["page_count"] == 2
    holding, release = threading.Event(), threading.Event()

    def holder():
        with api._lock:
            holding.set()
            release.wait(5)

    t = threading.Thread(target=holder)
    t.start()
    assert holding.wait(2)
    t0 = time.monotonic()
    info = api.get_document_info()
    release.set()
    t.join()
    assert time.monotonic() - t0 < 1
    assert info["loaded"] is True and info["page_count"] == 2


# --- giving up changes really gives them up ---------------------------------

def test_discard_puts_back_the_document_as_opened(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, text="Hello world"))
    assert api.edit_find_and_replace("world", "there")["changed"] == 1
    assert "Hello there" in api.doc[0].get_text()

    assert api.discard_unsaved_changes() == {"ok": True}

    assert "Hello world" in api.doc[0].get_text()
    assert api.edit_dirty is False


def test_discard_goes_back_to_the_last_saved_state_not_further(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, text="Hello world"))
    api.edit_apply_batch(
        [{"op": "text", "page": 0, "x": 40, "y": 120, "text": "KEPT", "font_size": 12, "color": "#000000"}])
    api.edit_find_and_replace("world", "there")

    api.discard_unsaved_changes()

    text = api.doc[0].get_text()
    assert "KEPT" in text and "Hello world" in text


def test_discard_without_changes_does_nothing(api, tmp_path):
    api._load_from_path(_text_pdf(tmp_path, pages=2))
    api.run_rotate("", 90)
    api.discard_unsaved_changes()
    assert api.doc[0].rotation == 90


# --- no plain copy of a protected file is left in the temp folder ----------

def test_working_copy_is_removed_after_each_job(api, tmp_path):
    from app import pdf_ops
    plain = _text_pdf(tmp_path, "p.pdf", pages=2)
    locked = tmp_path / "locked.pdf"
    pdf_ops.encrypt_pdf(plain, str(locked), "pw")
    api._load_from_path(str(locked))
    api.open_with_password("pw")

    assert api.run_rotate("", 90)["ok"]
    assert api.run_export_images("png", 72, "")["ok"]
    assert api.run_delete("9")["ok"] is False

    leftovers = [p.name for p in api.session_dir.rglob("*") if p.is_file() and p.name != "owner.pid"]
    assert leftovers == []
