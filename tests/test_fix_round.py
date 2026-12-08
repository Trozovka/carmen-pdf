"""Tests of the fix round after 2.1.0: letter size in points, wrapped
text, text kept on the page, clean-up when a file is written, proper
singular and plural, memory given back."""
import io
import random
from pathlib import Path

import fitz
import pikepdf
import pytest
from PIL import Image

from app import edit_ops, pdf_ops
from app.api import Api


@pytest.fixture
def api(monkeypatch):
    from app import license as license_mod
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: True)
    a = Api()
    yield a
    a.shutdown()


def _blank(pages: int = 1, width: float = 595, height: float = 842) -> fitz.Document:
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=width, height=height)
    return doc


def _lines(page: fitz.Page) -> list[dict]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if spans:
                out.append({"text": "".join(s["text"] for s in spans).strip(), "size": spans[0]["size"],
                            "x": spans[0]["origin"][0], "baseline": spans[0]["origin"][1],
                            "right": max(s["bbox"][2] for s in spans)})
    return out


# --- 1. letter size ------------------------------------------------------------------

@pytest.mark.parametrize("size", [8, 12, 14, 36])
def test_text_is_written_in_the_typed_size_in_points(size):
    doc = _blank()
    edit_ops.add_text(doc, 0, 72, 100, "Checked by the Master", font_size=size)
    line = _lines(doc[0])[0]
    assert line["size"] == pytest.approx(size, abs=0.01)
    # the first baseline is where the page view draws it
    assert line["baseline"] == pytest.approx(100 + edit_ops.FIRST_BASELINE * size, abs=0.05)
    assert line["x"] == pytest.approx(72, abs=0.05)


# --- 2. wrapped text -----------------------------------------------------------------

def test_every_line_break_of_the_page_view_is_a_line_break_in_the_file():
    doc = _blank()
    shown = "The quick brown fox jumps over\nthe lazy dog and runs to the\nend of the quay."
    edit_ops.add_text(doc, 0, 300, 200, shown, font_size=14)
    lines = _lines(doc[0])
    assert [line["text"] for line in lines] == shown.split("\n")
    steps = [b["baseline"] - a["baseline"] for a, b in zip(lines, lines[1:])]
    assert steps == pytest.approx([edit_ops.LINE_STEP * 14] * 2, abs=0.05)
    assert all(line["x"] == pytest.approx(300, abs=0.05) for line in lines)
    assert all(line["right"] <= 595 for line in lines)


def test_an_empty_line_in_the_middle_keeps_its_room():
    doc = _blank()
    edit_ops.add_text(doc, 0, 72, 100, "First\n\nThird", font_size=10)
    lines = _lines(doc[0])
    assert [line["text"] for line in lines] == ["First", "Third"]
    assert lines[1]["baseline"] - lines[0]["baseline"] == pytest.approx(2 * edit_ops.LINE_STEP * 10, abs=0.05)


def test_text_that_runs_over_the_right_edge_is_refused_and_nothing_is_written():
    doc = _blank()
    long_line = "This line is far too long for the page " * 6
    with pytest.raises(edit_ops.EditOpsError, match="goes over the edge of the page"):
        edit_ops.add_text(doc, 0, 72, 100, long_line, font_size=14)
    assert doc[0].get_text().strip() == ""


@pytest.mark.parametrize("x, y, text", [
    (-20, 100, "left of the page"),
    (72, -15, "above the page"),
    (72, 835, "under\nthe\npage"),
])
def test_text_over_any_other_edge_is_refused_too(x, y, text):
    doc = _blank()
    with pytest.raises(edit_ops.EditOpsError, match="goes over the edge of the page"):
        edit_ops.add_text(doc, 0, x, y, text, font_size=12)
    assert doc[0].get_text().strip() == ""


def test_text_that_just_fits_is_written():
    doc = _blank()
    width = fitz.get_text_length("Exactly to the edge", "helv", 12)
    edit_ops.add_text(doc, 0, 595 - width, 100, "Exactly to the edge", font_size=12)
    assert "Exactly to the edge" in doc[0].get_text()


def test_wrapped_text_on_a_turned_page_stays_on_the_page_as_shown():
    doc = _blank()
    doc[0].set_rotation(90)   # shown 842 wide, 595 high
    edit_ops.add_text(doc, 0, 600, 100, "On the wide side\nof a turned page", font_size=14)
    page = doc[0]
    boxes = [(fitz.Rect(w[:4]) * page.rotation_matrix).normalize() for w in page.get_text("words")]
    assert boxes and all(600 - 1 <= b.x0 and b.x1 <= 842 and 90 < b.y0 < 150 for b in boxes)
    with pytest.raises(edit_ops.EditOpsError, match="goes over the edge"):
        edit_ops.add_text(doc, 0, 800, 100, "does not fit here", font_size=14)


def test_save_in_the_editor_refuses_text_over_the_edge_and_keeps_the_document(api, tmp_path):
    src = tmp_path / "paper.pdf"
    doc = _blank()
    doc[0].insert_text((72, 72), "Crew list")
    doc.save(src)
    assert api._load_from_path(str(src))["ok"]
    result = api.edit_apply_batch([
        {"op": "text", "page": 0, "x": 72, "y": 200, "text": "fits", "font_size": 12},
        {"op": "text", "page": 0, "x": 500, "y": 300, "text": "this one runs over the right edge", "font_size": 20},
    ])
    assert not result["ok"] and "goes over the edge of the page" in result["error"]
    assert result["failed_page"] == 0 and result["applied"] == 0
    assert "fits" not in api.doc[0].get_text()


def test_replace_all_refuses_a_longer_text_that_would_leave_the_page():
    doc = _blank()
    doc[0].insert_text((400, 100), "Port of call: Rotterdam", fontsize=14)
    with pytest.raises(edit_ops.EditOpsError, match="would go over the edge of the page"):
        edit_ops.check_replace(doc, "Rotterdam", "Rotterdam and Antwerp and Hamburg")
    assert edit_ops.check_replace(doc, "Rotterdam", "Hull") == {"matches": 1, "pages": 1}


# --- 3. clean-up when a file is written ------------------------------------------------

def _noise_jpeg(seed: int, size=(400, 300)) -> bytes:
    rng = random.Random(seed)
    small = Image.frombytes("RGB", (size[0] // 4, size[1] // 4),
                            bytes(rng.getrandbits(8) for _ in range((size[0] // 4) * (size[1] // 4) * 3)))
    out = io.BytesIO()
    small.resize(size).save(out, format="JPEG", quality=85)
    return out.getvalue()


def _font_file() -> str | None:
    for place in ("C:/Windows/Fonts/arial.ttf", "/mnt/c/Windows/Fonts/arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(place).is_file():
            return place
    return None


def _book(path: Path, pages: int = 30) -> None:
    """Pages with a font file inside, one picture on every page (stored
    once) and a picture of its own on every third page."""
    font = _font_file()
    doc = fitz.open()
    logo_xref = 0
    for number in range(pages):
        page = doc.new_page()
        if font:
            page.insert_font(fontname="F1", fontfile=font)
        logo_xref = page.insert_image(fitz.Rect(450, 30, 550, 105), stream=_noise_jpeg(1), xref=logo_xref)
        page.insert_text((72, 100), f"Page {number + 1} of the made-up book", fontname="F1" if font else "helv")
        if number % 3 == 0:
            page.insert_image(fitz.Rect(72, 300, 472, 600), stream=_noise_jpeg(100 + number))
    doc.save(path, garbage=3, deflate=True)
    doc.close()


def _texts(path) -> list[str]:
    with fitz.open(path) as doc:
        return [page.get_text() for page in doc]


def _looks(path, pages) -> list[bytes]:
    with fitz.open(path) as doc:
        return [doc[i].get_pixmap(dpi=40).samples for i in pages]


def test_split_then_merge_gives_a_file_of_the_first_size(tmp_path):
    book = tmp_path / "book.pdf"
    _book(book)
    first = book.stat().st_size
    parts = pdf_ops.split_into_files(str(book), [list(range(0, 10)), list(range(10, 20)), list(range(20, 30))],
                                     tmp_path, "book")
    merged = tmp_path / "merged.pdf"
    assert pdf_ops.merge_pdfs([str(p) for p in parts], str(merged)) == 30
    # before the clean-up the font and the shared picture were in the
    # merged file three times
    assert merged.stat().st_size < first * 1.05
    assert _texts(merged) == _texts(book)
    assert _looks(merged, range(30)) == _looks(book, range(30))
    with pikepdf.Pdf.open(merged) as pdf:
        pictures = {img.objgen for page in pdf.pages for img in page.get_images().values()}
        assert len(pictures) == 1 + 10   # the shared one, once, and the ten of their own


def test_join_same_streams_leaves_different_pictures_alone(tmp_path):
    book = tmp_path / "book.pdf"
    _book(book, 6)
    before = _looks(book, range(6))
    with pikepdf.Pdf.open(book) as pdf:
        pdf_ops.join_same_streams(pdf)
        pictures = {img.objgen for page in pdf.pages for img in page.get_images().values()}
        assert len(pictures) == 1 + 2   # the shared one and the two of pages 1 and 4
        assert len(pdf.pages) == 6
        pdf.save(tmp_path / "joined.pdf")
    assert _looks(tmp_path / "joined.pdf", range(6)) == before


def test_join_same_streams_never_joins_pages_or_form_fields(tmp_path):
    src = tmp_path / "same-pages.pdf"
    doc = fitz.open()
    for _ in range(4):
        page = doc.new_page()   # four pages that read exactly the same
        page.insert_text((72, 100), "The same on every page")
        widget = fitz.Widget()
        widget.field_name = "name"
        widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        widget.rect = fitz.Rect(72, 200, 300, 220)
        page.add_widget(widget)
    doc.save(src)
    doc.close()
    out = tmp_path / "out.pdf"
    with pikepdf.Pdf.open(src) as pdf:
        pdf_ops.save_tidy(pdf, out)
    with fitz.open(out) as doc:
        assert doc.page_count == 4
        assert [len(list(page.widgets())) for page in doc] == [1, 1, 1, 1]
        assert len({page.xref for page in doc}) == 4
        assert len({w.xref for page in doc for w in page.widgets()}) == 4


def test_a_part_does_not_carry_pictures_of_pages_that_are_not_in_it(tmp_path):
    # every page points to ONE shared list that names all the pictures,
    # as some programs write it
    book = tmp_path / "shared.pdf"
    doc = fitz.open()
    for number in range(6):
        page = doc.new_page()
        page.insert_text((72, 100), f"Page {number + 1}")
        page.insert_image(fitz.Rect(72, 200, 472, 500), stream=_noise_jpeg(number))
    doc.save(book)
    doc.close()
    shared = tmp_path / "shared-list.pdf"
    with pikepdf.Pdf.open(book) as pdf:
        everything = pikepdf.Dictionary()
        for page in pdf.pages:
            for name, image in page.Resources.XObject.items():
                everything[f"/P{page.index}{name[1:]}"] = image
        for page in pdf.pages:
            page.contents_coalesce()
            old = list(page.Resources.XObject.keys())[0]
            data = page.Contents.read_bytes().replace(old.encode(), f"/P{page.index}{old[1:]}".encode())
            page.Contents = pdf.make_stream(data)
            page.Resources.XObject = everything
        shared_resources = pdf.make_indirect(pdf.pages[0].Resources)
        for page in pdf.pages:
            page.Resources = shared_resources
        pdf.save(shared)
    whole = shared.stat().st_size
    before = _looks(shared, range(6))

    parts = pdf_ops.split_into_files(str(shared), [[0, 1], [2, 3], [4, 5]], tmp_path, "s")
    assert all(p.stat().st_size < whole * 0.5 for p in parts), [p.stat().st_size for p in parts]
    assert sum((_looks(p, range(2)) for p in parts), []) == before

    one = tmp_path / "one.pdf"
    pdf_ops.extract_pages(str(shared), [3], str(one))
    assert one.stat().st_size < whole * 0.3
    assert _looks(one, [0]) == [before[3]]

    fewer = tmp_path / "fewer.pdf"
    pdf_ops.delete_pages(str(shared), [0, 1, 2, 3, 4], str(fewer))
    assert fewer.stat().st_size < whole * 0.3


def test_a_tool_that_saves_stores_a_twice_held_picture_once(api, tmp_path):
    # two files with the same picture and the same font, merged by a
    # plain page copy (as an older version did): the picture is in twice
    a, b, both = tmp_path / "a.pdf", tmp_path / "b.pdf", tmp_path / "both.pdf"
    _book(a, 2)
    _book(b, 2)
    with pikepdf.Pdf.open(a) as first, pikepdf.Pdf.open(b) as second:
        out = pikepdf.Pdf.new()
        out.pages.extend(first.pages)
        out.pages.extend(second.pages)
        out.save(both)
    assert both.stat().st_size > a.stat().st_size * 1.8
    assert api._load_from_path(str(both))["ok"]
    result = api.run_rotate("", 90)
    assert result["ok"], result
    assert Path(result["output_path"]).stat().st_size < a.stat().st_size * 1.3
    assert api._load_from_path(str(both))["ok"]
    result = api.run_header_footer({"number_position": "bottom-center"})
    assert result["ok"], result
    assert Path(result["output_path"]).stat().st_size < a.stat().st_size * 1.3


def test_the_full_clean_up_is_only_used_where_it_is_fast():
    doc = _blank(3)
    assert pdf_ops.fitz_save_options(doc) == {"garbage": 4, "deflate": True}

    class Many:
        def __init__(self, count):
            self.count = count

        def xref_length(self):
            return self.count

    assert pdf_ops.fitz_save_options(Many(6000))["garbage"] == 3
    assert pdf_ops.fitz_save_options(Many(60000))["garbage"] == 1


# --- 5. wording ------------------------------------------------------------------------

def test_count_of():
    assert pdf_ops.count_of(1, "page") == "1 page"
    assert pdf_ops.count_of(2, "page") == "2 pages"
    assert pdf_ops.count_of(0, "page") == "0 pages"


def test_delete_and_rotate_say_page_or_pages(api, make_pdf):
    assert api._load_from_path(make_pdf("five.pdf", 5))["ok"]
    assert api.run_delete("2")["message"].startswith("Deleted 1 page. ")
    assert api.run_delete("1-2")["message"].startswith("Deleted 2 pages. ")
    assert api.run_rotate("1", 90)["message"].startswith("Rotated 1 page by 90°. ")
    assert api.run_rotate("1,2", 90)["message"].startswith("Rotated 2 pages by 90°. ")
    assert api.run_rotate("", 90)["message"].startswith("Rotated all pages by 90°. ")


def test_page_out_of_range_says_page_or_pages(make_pdf):
    with pytest.raises(pdf_ops.PdfOpsError, match=r"This PDF only has 1 page\.$"):
        pdf_ops.parse_page_groups("3", 1)
    with pytest.raises(pdf_ops.PdfOpsError, match=r"This PDF only has 4 pages\.$"):
        pdf_ops.parse_page_groups("2-9", 4)


def test_no_message_of_the_program_holds_a_bracket_s():
    root = Path(__file__).resolve().parent.parent
    files = list((root / "app").glob("*.py")) + list((root / "web" / "js").rglob("*.js")) + [root / "web" / "index.html"]
    found = [f"{f.name}: {line.strip()[:80]}" for f in files for line in f.read_text(encoding="utf-8").splitlines()
             if "(s)" in line and "=>" not in line]
    assert not found, found


# --- 4. memory and temp files given back ---------------------------------------------

def test_old_session_folders_of_ended_runs_are_removed(tmp_path):
    import os
    import time as time_mod
    from app import api as api_module

    alive = tmp_path / "carmen_pdf_alive"
    dead = tmp_path / "carmen_pdf_dead"
    old_unmarked = tmp_path / "carmen_pdf_old"
    new_unmarked = tmp_path / "carmen_pdf_new"
    mine = tmp_path / "carmen_pdf_mine"
    other = tmp_path / "something_else"
    for folder in (alive, dead, old_unmarked, new_unmarked, mine, other):
        folder.mkdir()
        (folder / "dropped_input.pdf").write_bytes(b"x")
    (alive / "owner.pid").write_text(str(os.getpid()))
    (dead / "owner.pid").write_text("999999999")
    (mine / "owner.pid").write_text("999999999")
    two_days_ago = time_mod.time() - 2 * 86400
    os.utime(old_unmarked, (two_days_ago, two_days_ago))

    removed = api_module.remove_stale_session_dirs(keep=mine, temp_root=tmp_path)
    assert removed == 2
    assert not dead.exists() and not old_unmarked.exists()
    assert alive.exists() and new_unmarked.exists() and mine.exists() and other.exists()


def test_a_session_folder_says_who_made_it_and_goes_at_shutdown():
    import os
    a = Api()
    folder = a.session_dir
    assert (folder / "owner.pid").read_text() == str(os.getpid())
    a.shutdown()
    assert not folder.exists()


def test_exit_after_the_window_closed_removes_the_session_folder():
    import main
    a = Api()
    folder = a.session_dir
    exited = []
    main._exit_when_idle(a, grace=0.01, max_wait=1, exit_fn=exited.append)
    assert exited == [0] and not folder.exists()


def test_dropped_copies_that_left_the_list_are_deleted(api, make_pdf):
    import base64
    data = base64.b64encode(Path(make_pdf("a.pdf", 1)).read_bytes()).decode()
    first = api.save_temp_upload("a.pdf", data)["path"]
    second = api.save_temp_upload("b.pdf", data)["path"]
    png = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(png, format="PNG")
    picture = api.save_temp_image("p.png", base64.b64encode(png.getvalue()).decode())["path"]

    assert api.forget_uploads("pdf", [second]) == {"ok": True, "removed": 1}
    assert not Path(first).exists() and Path(second).exists()
    assert Path(picture).exists()          # the list of Images to PDF is not touched
    assert api.forget_uploads("image", []) == {"ok": True, "removed": 1}
    assert not Path(picture).exists() and Path(second).exists()
    assert not api.forget_uploads("other", [])["ok"]


def test_closing_the_document_lets_go_of_it(api, tmp_path):
    src = tmp_path / "book.pdf"
    _book(src, 6)
    assert api._load_from_path(str(src))["ok"]
    first = api.doc
    assert api._load_from_path(str(src))["ok"]
    assert first.is_closed and not api.doc.is_closed
    held = api.doc
    assert api.close_document()["ok"]
    assert held.is_closed and api.doc is None and api._base_bytes is None
    assert not (api.session_dir / "working.pdf").exists()


# --- the installer --------------------------------------------------------------------

def test_the_installer_replaces_files_of_the_same_version():
    text = (Path(__file__).resolve().parent.parent / "installer.iss").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith('Source: "dist\\CarmenPDF\\*"'))
    assert "ignoreversion" in line and "recursesubdirs" in line
