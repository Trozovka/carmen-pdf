import base64
from pathlib import Path
from unittest.mock import MagicMock

import fitz

import pytest

from app.api import Api


@pytest.fixture
def api():
    instance = Api()
    yield instance
    instance.shutdown()


def test_open_external_url_calls_webbrowser(api, monkeypatch):
    from app import api as api_module

    calls = []
    monkeypatch.setattr(api_module.webbrowser, "open", lambda url: calls.append(url))

    result = api.open_external_url("https://captainmunar.com/carmen/")

    assert result["ok"] is True
    assert calls == ["https://captainmunar.com/carmen/"]


def test_open_external_url_rejects_non_http_scheme(api, monkeypatch):
    from app import api as api_module

    monkeypatch.setattr(api_module.webbrowser, "open", lambda url: pytest.fail("should not be called"))

    result = api.open_external_url("javascript:alert(1)")

    assert result["ok"] is False


def test_no_document_loaded_initially(api):
    info = api.get_document_info()
    assert info == {"ok": True, "loaded": False}


def test_window_reference_is_private_not_exposed_to_js_introspection(api):
    # pywebview's own JS-API introspection (webview/util.py::get_functions,
    # called on every window load to build window.pywebview) walks every
    # attribute name that does NOT start with "_", recursing into any
    # non-callable object it finds. A public `self.window` pointing at the
    # real webview.Window object got walked straight into
    # window.native -> WinForms AccessibilityObject.Bounds.Empty -- which
    # returns a freshly marshaled object every access, defeating
    # pywebview's identity-based cycle guard -- causing genuinely
    # unbounded recursion that froze the app completely before the
    # license screen could even render. This must stay private.
    assert "window" not in dir(api)
    assert "_window" in dir(api)
    api.set_window(object())
    assert "window" not in dir(api)


def test_browse_pdf_loads_chosen_file(api, make_pdf):
    path = make_pdf("report.pdf", 3)
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (path,)

    result = api.browse_pdf()

    assert result["ok"] is True
    assert result["loaded"] is True
    assert result["name"] == "report.pdf"
    assert result["page_count"] == 3


def test_browse_pdf_cancelled_returns_cancelled_flag(api):
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = None

    result = api.browse_pdf()

    assert result == {"ok": False, "cancelled": True}


def test_browse_pdf_unreadable_file_returns_error(api, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (str(bad),)

    result = api.browse_pdf()

    assert result["ok"] is False
    assert "error" in result


def test_load_pdf_bytes_decodes_and_loads(api, make_pdf):
    path = make_pdf("scan.pdf", 2)
    raw = open(path, "rb").read()
    encoded = base64.b64encode(raw).decode("ascii")

    result = api.load_pdf_bytes("scan.pdf", encoded)

    assert result["ok"] is True
    assert result["name"] == "scan.pdf"
    assert result["page_count"] == 2
    assert api.original_path is None  # bytes-only load has no known source folder


def test_load_pdf_bytes_invalid_base64_returns_error(api):
    result = api.load_pdf_bytes("bad.pdf", "not valid base64 !!!")
    assert result["ok"] is False


def test_get_document_bytes_round_trips(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (path,)
    api.browse_pdf()

    result = api.get_document_bytes()

    assert result["ok"] is True
    decoded = base64.b64decode(result["data"])
    assert decoded[:4] == b"%PDF"


def test_get_document_bytes_without_document_errors(api):
    result = api.get_document_bytes()
    assert result["ok"] is False


def test_close_document_resets_state(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (path,)
    api.browse_pdf()

    result = api.close_document()

    assert result == {"ok": True}
    assert api.get_document_info() == {"ok": True, "loaded": False}


# --- batch tools ---------------------------------------------------------

def _load(api, path):
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = (path,)
    return api.browse_pdf()


def test_run_merge_requires_two_files(api, make_pdf):
    a = make_pdf("a.pdf", 1)
    result = api.run_merge([a])
    assert result["ok"] is False


def test_run_merge_combines_and_becomes_current_document(api, make_pdf):
    a = make_pdf("a.pdf", 2)
    b = make_pdf("b.pdf", 3)

    result = api.run_merge([a, b])

    assert result["ok"] is True
    assert result["page_count"] == 5
    assert api.doc.page_count == 5
    assert api.original_name == "merged.pdf"


def test_run_split_extract_mode_leaves_current_document_open(api, make_pdf):
    path = make_pdf("src.pdf", 5)
    _load(api, path)

    result = api.run_split("extract", "1,3")

    assert result["ok"] is True
    assert fitz.open(result["output_path"]).page_count == 2
    assert result["page_count"] == 5
    assert api.doc.page_count == 5


def test_run_split_separate_files_mode_leaves_current_document_unchanged(api, make_pdf):
    path = make_pdf("src.pdf", 5)
    _load(api, path)

    result = api.run_split("split", "1-2,3-5")

    assert result["ok"] is True
    assert len(result["output_paths"]) == 2
    assert api.doc.page_count == 5  # unchanged -- no single natural successor


def test_run_split_without_document_errors(api):
    result = api.run_split("extract", "1")
    assert result["ok"] is False


def test_run_split_invalid_page_spec_errors(api, make_pdf):
    path = make_pdf("src.pdf", 3)
    _load(api, path)
    result = api.run_split("extract", "99")
    assert result["ok"] is False


def test_run_reorder_updates_current_document(api, make_pdf):
    path = make_pdf("src.pdf", 3)
    _load(api, path)

    result = api.run_reorder([2, 0, 1])

    assert result["ok"] is True
    assert api.doc.page_count == 3


def test_run_delete_updates_current_document(api, make_pdf):
    path = make_pdf("src.pdf", 5)
    _load(api, path)

    result = api.run_delete("1,3")

    assert result["ok"] is True
    assert api.doc.page_count == 3


def test_run_rotate_all_pages_when_spec_empty(api, make_pdf):
    path = make_pdf("src.pdf", 3)
    _load(api, path)

    result = api.run_rotate("", 90)

    assert result["ok"] is True
    assert "all pages" in result["message"]


def test_run_rotate_specific_pages(api, make_pdf):
    path = make_pdf("src.pdf", 3)
    _load(api, path)

    result = api.run_rotate("2", 180)

    assert result["ok"] is True
    assert "1 page" in result["message"]


def test_run_compress_updates_current_document(api, pdf_with_image):
    _load(api, pdf_with_image)

    result = api.run_compress("standard")

    assert result["ok"] is True
    assert result["compressed_size"] < result["original_size"]


def test_run_compress_invalid_preset_errors(api, make_pdf):
    path = make_pdf("src.pdf", 1)
    _load(api, path)
    result = api.run_compress("ultra")
    assert result["ok"] is False


def test_batch_tools_without_document_all_error(api):
    assert api.run_split("extract", "1")["ok"] is False
    assert api.run_reorder([0])["ok"] is False
    assert api.run_delete("1")["ok"] is False
    assert api.run_rotate("", 90)["ok"] is False
    assert api.run_compress("standard")["ok"] is False


def test_chaining_operations_uses_previous_result_as_input(api, make_pdf):
    """Compress then Rotate should act on the compressed output, not the
    original -- this is the core "one document across every tool" promise."""
    path = make_pdf("src.pdf", 4)
    _load(api, path)

    api.run_delete("1")
    assert api.doc.page_count == 3

    api.run_rotate("", 90)
    assert api.doc.page_count == 3  # rotate doesn't change page count, but ran on the 3-page result

    import pikepdf
    with pikepdf.Pdf.open(api.original_path) as pdf:
        assert all(p.get("/Rotate") == 90 for p in pdf.pages)


def test_save_temp_upload_returns_usable_path(api, make_pdf):
    path = make_pdf("a.pdf", 2)
    raw = open(path, "rb").read()
    encoded = base64.b64encode(raw).decode("ascii")

    result = api.save_temp_upload("a.pdf", encoded)

    assert result["ok"] is True
    assert Path(result["path"]).is_file()
    assert Path(result["path"]).resolve().is_relative_to(api.session_dir.resolve())


def test_save_temp_upload_rejects_invalid_pdf(api):
    encoded = base64.b64encode(b"not a pdf").decode("ascii")
    result = api.save_temp_upload("bad.pdf", encoded)
    assert result["ok"] is False


def test_merge_output_always_goes_to_the_shared_output_folder(api, make_pdf, monkeypatch, tmp_path):
    """Regardless of whether inputs are temp uploads (from a drop) or
    real paths (from Browse), merge output always lands in the one
    shared output folder now -- there's no more per-source placement
    to fall back from."""
    from app import api as api_module

    a = make_pdf("a.pdf", 1)
    b = make_pdf("b.pdf", 1)
    upload_a = api.save_temp_upload("a.pdf", base64.b64encode(open(a, "rb").read()).decode())["path"]

    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(api_module.output_paths.Path, "home", lambda: fake_home)

    result = api.run_merge([upload_a, b])

    assert result["ok"] is True
    shared_dir = fake_home / "Documents" / "Carmen PDF Output"
    assert shared_dir.is_dir()
    assert Path(api.original_path).parent == shared_dir


# --- edit mode: text spans -------------------------------------------

def test_get_text_spans_returns_spans(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.doc[0].insert_text((50, 100), "Hello", fontsize=14)

    result = api.get_text_spans(0)

    assert result["ok"] is True
    assert len(result["spans"]) == 1
    assert result["spans"][0]["text"] == "Hello"


def test_get_text_spans_without_document_errors(api):
    assert api.get_text_spans(0)["ok"] is False


def test_get_text_spans_out_of_range_page_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    assert api.get_text_spans(5)["ok"] is False


# --- edit mode: form fields -------------------------------------------

def test_edit_add_form_field_and_get_form_fields(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)

    add_result = api.edit_add_form_field(0, "text", 10, 10, 100, 30, "name_field")
    get_result = api.get_form_fields(0)

    assert add_result["ok"] is True
    assert api.edit_dirty is True
    assert get_result["ok"] is True
    assert get_result["fields"][0]["name"] == "name_field"


def test_edit_add_form_field_dropdown_with_choices(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_form_field(0, "dropdown", 10, 10, 100, 30, "color", choices=["Red", "Green"])
    assert result["ok"] is True
    fields = api.get_form_fields(0)["fields"]
    assert fields[0]["choices"] == ["Red", "Green"]


def test_edit_add_form_field_rejects_unknown_type(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_form_field(0, "slider", 10, 10, 100, 30, "x")
    assert result["ok"] is False


def test_edit_add_form_field_without_document_errors(api):
    assert api.edit_add_form_field(0, "text", 0, 0, 10, 10, "x")["ok"] is False


def test_edit_fill_form_field_updates_and_persists(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.edit_add_form_field(0, "text", 10, 10, 100, 30, "name_field")

    result = api.edit_fill_form_field(0, "name_field", "John Winsome Munar")

    assert result["ok"] is True
    fields = api.get_form_fields(0)["fields"]
    assert fields[0]["value"] == "John Winsome Munar"


def test_edit_fill_form_field_unknown_name_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_fill_form_field(0, "does_not_exist", "value")
    assert result["ok"] is False


def test_get_form_fields_without_document_errors(api):
    assert api.get_form_fields(0)["ok"] is False


# --- edit mode: links ---------------------------------------------------

def test_edit_add_link_url_and_get_links(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)

    result = api.edit_add_link(0, 50, 50, 200, 70, "url", "https://example.com")
    links = api.get_links(0)["links"]

    assert result["ok"] is True
    assert api.edit_dirty is True
    assert links[0]["target"] == "https://example.com"


def test_edit_add_link_goto(api, make_pdf):
    path = make_pdf("a.pdf", 3)
    _load(api, path)
    result = api.edit_add_link(0, 50, 50, 200, 70, "goto", 2)
    assert result["ok"] is True
    assert api.get_links(0)["links"][0]["target"] == 2


def test_edit_add_link_invalid_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_link(0, 0, 0, 10, 10, "url", "")
    assert result["ok"] is False


def test_edit_add_link_without_document_errors(api):
    assert api.edit_add_link(0, 0, 0, 10, 10, "url", "https://x.com")["ok"] is False


def test_edit_delete_link_removes_it(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.edit_add_link(0, 50, 50, 200, 70, "url", "https://example.com")

    result = api.edit_delete_link(0, 50, 50, 200, 70)

    assert result["ok"] is True
    assert api.get_links(0)["links"] == []


def test_edit_delete_link_no_match_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_delete_link(0, 0, 0, 10, 10)
    assert result["ok"] is False


def test_get_links_without_document_errors(api):
    assert api.get_links(0)["ok"] is False


# --- edit mode: find and replace ---------------------------------------

def test_edit_find_and_replace_replaces_and_marks_dirty(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.doc[0].insert_text((50, 100), "The quick fox jumps", fontsize=14)

    result = api.edit_find_and_replace("fox", "dog")

    assert result["ok"] is True
    assert result["changed"] == 1
    assert api.edit_dirty is True
    assert "dog" in api.doc[0].get_text().lower()


def test_edit_find_and_replace_no_matches(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.doc[0].insert_text((50, 100), "nothing relevant", fontsize=14)

    result = api.edit_find_and_replace("zzz_no_match", "y")

    assert result["ok"] is True
    assert result["changed"] == 0
    assert api.edit_dirty is False


def test_edit_find_and_replace_empty_search_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_find_and_replace("   ", "y")
    assert result["ok"] is False


def test_edit_find_and_replace_without_document_errors(api):
    assert api.edit_find_and_replace("x", "y")["ok"] is False


# --- edit mode ------------------------------------------------------------

def test_get_page_size_returns_points(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.get_page_size(0)
    assert result["ok"] is True
    assert result["width"] == 200
    assert result["height"] == 200


def test_get_page_size_without_document_errors(api):
    assert api.get_page_size(0)["ok"] is False


def test_get_page_size_out_of_range_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    assert api.get_page_size(5)["ok"] is False


def test_edit_add_text_marks_dirty_and_appears_in_document(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    assert api.edit_dirty is False

    result = api.edit_add_text(0, 10, 10, "Hello", 14, "#ff0000")

    assert result["ok"] is True
    assert api.edit_dirty is True
    assert "Hello" in api.doc[0].get_text()


def test_edit_add_text_with_bold_italic_and_family(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)

    result = api.edit_add_text(0, 10, 10, "Bold Times", 14, "#000000", font_family="Times", bold=True, italic=False)

    assert result["ok"] is True
    span = api.doc[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
    assert span["font"] == "Times-Bold"


def test_edit_add_text_without_document_errors(api):
    assert api.edit_add_text(0, 0, 0, "hi", 12, "#000000")["ok"] is False


def test_edit_add_text_empty_string_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_text(0, 0, 0, "   ", 12, "#000000")
    assert result["ok"] is False


def test_edit_add_shape_rectangle_and_ellipse(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)

    rect_result = api.edit_add_shape(0, "rectangle", 10, 10, 50, 50, "#000000", None, 1.5)
    ellipse_result = api.edit_add_shape(0, "ellipse", 60, 60, 100, 100, "#0000ff", "#ccccff", 2)

    assert rect_result["ok"] is True
    assert ellipse_result["ok"] is True
    assert api.edit_dirty is True


def test_edit_add_image_places_and_marks_dirty(api, make_pdf):
    from io import BytesIO

    from PIL import Image

    path = make_pdf("a.pdf", 1)
    _load(api, path)
    img = Image.new("RGB", (30, 30), (0, 255, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")

    result = api.edit_add_image(0, 10, 10, 40, 40, encoded)

    assert result["ok"] is True
    assert api.edit_dirty is True
    assert len(api.doc[0].get_images()) == 1


def test_edit_add_image_invalid_base64_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_image(0, 0, 0, 10, 10, "not valid base64!!")
    assert result["ok"] is False


def test_edit_add_redaction_removes_underlying_text(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.doc[0].insert_text((10, 10), "SECRET", fontsize=14)
    rect = api.doc[0].search_for("SECRET")[0]

    result = api.edit_add_redaction(0, rect.x0 - 1, rect.y0 - 1, rect.x1 + 1, rect.y1 + 1, "#ffffff")

    assert result["ok"] is True
    assert api.edit_dirty is True
    assert "SECRET" not in api.doc[0].get_text()


def test_edit_add_redaction_without_document_errors(api):
    assert api.edit_add_redaction(0, 0, 0, 10, 10, "#ffffff")["ok"] is False


def test_edit_erase_stroke_removes_underlying_text(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.doc[0].insert_text((10, 10), "SECRET", fontsize=14)
    points = [[10 + i * 3, 3] for i in range(30)]

    result = api.edit_erase_stroke(0, points, 14, "#ffffff")

    assert result["ok"] is True
    assert api.edit_dirty is True
    assert "SECRET" not in api.doc[0].get_text()


def test_edit_erase_stroke_without_document_errors(api):
    assert api.edit_erase_stroke(0, [[0, 0]], 14, "#ffffff")["ok"] is False


def test_edit_erase_stroke_out_of_range_page_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_erase_stroke(5, [[0, 0]], 14, "#ffffff")
    assert result["ok"] is False


def test_edit_erase_stroke_empty_points_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_erase_stroke(0, [], 14, "#ffffff")
    assert result["ok"] is False


def test_edit_add_highlight_creates_annotation(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_highlight(0, 10, 10, 100, 30, "#ffff00")
    assert result["ok"] is True
    assert api.edit_dirty is True
    assert any(a.type[1] == "Highlight" for a in api.doc[0].annots())


def test_edit_add_highlight_without_document_errors(api):
    assert api.edit_add_highlight(0, 0, 0, 10, 10, "#ffff00")["ok"] is False


def test_edit_add_strikeout_creates_annotation(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_strikeout(0, 10, 10, 100, 30, "#ff0000")
    assert result["ok"] is True
    assert any(a.type[1] == "StrikeOut" for a in api.doc[0].annots())


def test_edit_add_freehand_creates_ink_annotation(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    strokes = [[[10, 10], [20, 20], [30, 15]]]
    result = api.edit_add_freehand(0, strokes, "#0000ff", 3)
    assert result["ok"] is True
    assert api.edit_dirty is True
    assert any(a.type[1] == "Ink" for a in api.doc[0].annots())


def test_edit_add_freehand_empty_strokes_errors(api, make_pdf):
    path = make_pdf("a.pdf", 1)
    _load(api, path)
    result = api.edit_add_freehand(0, [], "#000000", 2)
    assert result["ok"] is False


def test_edit_save_writes_file_and_clears_dirty(api, make_pdf, monkeypatch, tmp_path):
    from app import api as api_module

    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(api_module.output_paths.Path, "home", lambda: fake_home)

    path = make_pdf("a.pdf", 1)
    _load(api, path)
    api.edit_add_text(0, 10, 10, "Hello", 14, "#000000")
    assert api.edit_dirty is True

    result = api.edit_save()

    assert result["ok"] is True
    assert api.edit_dirty is False
    saved_path = fake_home / "Documents" / "Carmen PDF Output" / "a.pdf"
    assert saved_path.is_file()
    assert api.original_path == str(saved_path)


def test_edit_save_without_document_errors(api):
    assert api.edit_save()["ok"] is False


def test_output_folder_is_resolved_via_output_paths_module(api, make_pdf, monkeypatch, tmp_path):
    from app import api as api_module

    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(api_module.output_paths.Path, "home", lambda: fake_home)

    path = make_pdf("scan.pdf", 2)
    raw = open(path, "rb").read()
    api.load_pdf_bytes("scan.pdf", base64.b64encode(raw).decode("ascii"))
    assert api.original_path is None  # bytes-only load -- no known real source path

    result = api.run_rotate("", 90)

    assert result["ok"] is True
    assert (fake_home / "Documents" / "Carmen PDF Output").is_dir()
    assert Path(api.original_path).parent == fake_home / "Documents" / "Carmen PDF Output"
