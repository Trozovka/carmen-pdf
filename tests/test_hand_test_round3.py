"""Faults from HQ's hand test of 25 Dec 2026 (round 3)."""
import random
import shutil
from io import BytesIO
from pathlib import Path

import fitz
import pikepdf
import pytest
from PIL import Image

from app import pdf_ops
from app.api import Api

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def api():
    instance = Api()
    yield instance
    instance.shutdown()


# --- F1: Images to PDF keeps a phone photo the size it is ----------------------------------

def _photo(path: Path, size=(1600, 1200), orientation: int = 1) -> Path:
    """A made-up phone photo: noise, so the JPG is as big as a real one,
    with a red block in the top left corner to see which way is up."""
    rnd = random.Random(7)
    img = Image.frombytes("RGB", size, rnd.randbytes(size[0] * size[1] * 3))
    img.paste((255, 0, 0), (0, 0, size[0] // 4, size[1] // 4))
    exif = Image.Exif()
    exif[0x0112] = orientation
    img.save(path, format="JPEG", quality=85, exif=exif.tobytes())
    return path


def test_images_to_pdf_puts_photos_in_as_they_are(tmp_path):
    plain = _photo(tmp_path / "plain.jpg")
    turned = _photo(tmp_path / "turned.jpg", orientation=6)  # camera held upright
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([str(plain), str(turned)], str(out))
    total = plain.stat().st_size + turned.stat().st_size
    assert out.stat().st_size < total * 1.05 + 20_000, (out.stat().st_size, total)
    doc = fitz.open(out)
    # the plain photo keeps its picture data byte for byte; only its
    # details block (EXIF) is left out
    stored = doc.extract_image(doc[0].get_images()[0][0])["image"]
    original = plain.read_bytes()
    assert stored[stored.index(b"\xff\xda"):] == original[original.index(b"\xff\xda"):]
    assert b"Exif\x00\x00" not in stored
    # the turned one stands upright, on an upright page. Mark 6: the
    # stored top left corner (red) is shown top right.
    page = doc[1]
    assert page.rect.width < page.rect.height
    box = page.get_image_info()[0]["bbox"]
    assert box[2] - box[0] < box[3] - box[1]
    pix = page.get_pixmap(dpi=36)
    sx, sy = pix.width / page.rect.width, pix.height / page.rect.height
    r, g, b = pix.pixel(int((box[2] - 5) * sx), int((box[1] + 5) * sy))
    assert r > 200 and g < 60 and b < 60
    doc.close()


def test_images_to_pdf_mirrored_photo_stays_a_jpg(tmp_path):
    mirrored = _photo(tmp_path / "m.jpg", size=(800, 600), orientation=2)
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([str(mirrored)], str(out))
    doc = fitz.open(out)
    assert doc.extract_image(doc[0].get_images()[0][0])["ext"] in ("jpeg", "jpg")
    assert out.stat().st_size < mirrored.stat().st_size * 1.5
    doc.close()


# --- F4 and Part F: forms, bookmarks and details go with the pages --------------------------

def _facts(path) -> dict:
    doc = fitz.open(path)
    try:
        return {
            "pages": doc.page_count,
            "bookmarks": [(title, page) for _level, title, page in doc.get_toc()],
            "fields": sorted((w.field_name, w.field_value) for p in doc for w in p.widgets()),
            "title": doc.metadata.get("title"),
            "author": doc.metadata.get("author"),
        }
    finally:
        doc.close()


def _form_is_whole(path) -> bool:
    """Every form box is part of the form (none left over)."""
    with pikepdf.open(path) as pdf:
        return pdf._count_orphaned_widgets() == 0 and "/AcroForm" in pdf.Root


def test_merge_keeps_forms_bookmarks_and_details(tmp_path):
    out = tmp_path / "m.pdf"
    paths = [str(FIXTURES / n) for n in ("a.pdf", "b.pdf", "c form.pdf")]
    assert pdf_ops.merge_pdfs(paths, str(out)) == 12
    facts = _facts(out)
    assert len(facts["bookmarks"]) == 8
    assert facts["bookmarks"][0] == ("ALPHA chapter 1", 1)
    assert facts["bookmarks"][4] == ("BRAVO chapter 1", 5)
    # two forms with the same field names: four fields, each its own value
    assert len(facts["fields"]) == 4 and len({name for name, _v in facts["fields"]}) == 4
    assert [v for _n, v in facts["fields"]].count("MV TEST") == 2
    assert facts["title"] == "untitled" and facts["author"] == "anonymous"
    assert _form_is_whole(out)


def _form_with_bookmark(path: Path, rotate: int = 0) -> Path:
    """A landscape page with a form box on the left half and one on the
    right half, a bookmark and a title."""
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    for name, value, rect in (("left", "MV LEFT", fitz.Rect(50, 100, 250, 130)),
                              ("right", "MV RIGHT", fitz.Rect(550, 100, 750, 130))):
        widget = fitz.Widget()
        widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        widget.field_name, widget.field_value, widget.rect = name, value, rect
        page.add_widget(widget)
    page.set_rotation(rotate)
    doc.set_toc([[1, "Crew list", 1]])
    doc.set_metadata({"title": "Crew papers", "author": "Master"})
    doc.save(path)
    doc.close()
    return path


@pytest.mark.parametrize("rotate", [0, 180])
def test_cut_in_half_keeps_each_form_box_working_on_its_half(api, tmp_path, rotate):
    api._load_from_path(str(_form_with_bookmark(tmp_path / "form.pdf", rotate)))
    result = api.run_split_in_half("left_right", "")
    assert result["ok"], result
    doc = fitz.open(result["output_path"])
    on_page = [[(w.field_name, w.field_value) for w in p.widgets()] for p in doc]
    doc.close()
    left, right = ("left", "MV LEFT"), ("right", "MV RIGHT")
    assert on_page == ([[left], [right]] if rotate == 0 else [[right], [left]])
    assert _form_is_whole(result["output_path"])
    facts = _facts(result["output_path"])
    assert facts["bookmarks"] == [("Crew list", 1)] and facts["title"] == "Crew papers"


def test_extract_split_and_reorder_keep_forms_bookmarks_and_details(api, tmp_path):
    api._load_from_path(str(FIXTURES / "b.pdf"))
    extracted = api.run_split("extract", "1,3")["output_path"]
    facts = _facts(extracted)
    assert facts["bookmarks"] == [("BRAVO chapter 1", 1), ("BRAVO chapter 3", 2)]
    assert facts["fields"] == [("ok", "Yes"), ("shipname", "MV TEST")] and facts["title"] == "untitled"
    assert _form_is_whole(extracted)

    api._load_from_path(str(FIXTURES / "b.pdf"))
    parts = api.run_split("split", "1-2,3-4")["output_paths"]
    first, second = _facts(parts[0]), _facts(parts[1])
    assert first["bookmarks"] == [("BRAVO chapter 1", 1), ("BRAVO chapter 2", 2)]
    assert second["bookmarks"] == [("BRAVO chapter 3", 1), ("BRAVO chapter 4", 2)]
    assert first["fields"] == [("ok", "Yes"), ("shipname", "MV TEST")] and _form_is_whole(parts[0])
    assert second["author"] == "anonymous"

    api._load_from_path(str(FIXTURES / "b.pdf"))
    sized = api.run_split_by_size(0.1)["output_paths"]
    assert _facts(sized[0])["fields"] == [("ok", "Yes"), ("shipname", "MV TEST")]
    assert _facts(sized[0])["bookmarks"][0] == ("BRAVO chapter 1", 1)

    api._load_from_path(str(FIXTURES / "b.pdf"))
    reordered = api.run_reorder([3, 2, 1, 0])["output_path"]
    facts = _facts(reordered)
    assert ("BRAVO chapter 1", 4) in facts["bookmarks"] and facts["fields"][1] == ("shipname", "MV TEST")
    assert _form_is_whole(reordered) and facts["title"] == "untitled"


def test_fronts_and_backs_keep_forms_bookmarks_and_details(tmp_path):
    out = tmp_path / "fb.pdf"
    pdf_ops.interleave_pdfs(str(FIXTURES / "b.pdf"), str(FIXTURES / "a.pdf"), str(out), reverse_back=True)
    facts = _facts(out)
    doc = fitz.open(out)
    assert [p.get_text().split()[0] for p in doc][:2] == ["BRAVO", "ALPHA"]
    doc.close()
    assert ("BRAVO chapter 2", 3) in facts["bookmarks"] and ("ALPHA chapter 4", 2) in facts["bookmarks"]
    assert len(facts["bookmarks"]) == 8
    assert facts["fields"] == [("ok", "Yes"), ("shipname", "MV TEST")] and _form_is_whole(out)
    assert facts["title"] == "untitled"


# --- Part F 1: Redact takes away a form box, comment, link or attachment under the black ------

def _holds(path, words: bytes) -> bool:
    """The words are anywhere in the file: raw bytes, unpacked streams,
    or any text in any object."""
    if words in Path(path).read_bytes():
        return True
    with pikepdf.open(path) as pdf:
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream):
                    if words in obj.read_bytes() or words in obj.stream_dict.unparse():
                        return True
                elif isinstance(obj, (pikepdf.Dictionary, pikepdf.Array)) and words in obj.unparse():
                    return True
            except Exception:
                continue
    return False


@pytest.mark.parametrize("rotate", [0, 90])
def test_redact_over_a_form_box_takes_the_box_and_its_value_out(api, tmp_path, rotate):
    src = tmp_path / "c form.pdf"
    doc = fitz.open(FIXTURES / "c form.pdf")
    page = doc[0]
    stored = next(w.rect for w in page.widgets() if w.field_name == "shipname")
    # a comment, a link and an attachment under the same place
    page.add_text_annot(stored.tl + (5, 5), "note MV TEST")
    page.insert_link({"kind": fitz.LINK_URI, "from": stored + (0, 0, -100, 0), "uri": "https://example.com/mvtest"})
    page.add_file_annot(stored.br - (10, 10), b"crew of MV TEST", "crew.txt")
    page.set_rotation(rotate)
    box = (stored * page.rotation_matrix).normalize()  # where it is on the page as shown
    doc.save(src)
    doc.close()
    assert _holds(src, b"MV TEST")

    api._load_from_path(str(src))
    result = api.edit_apply_batch([{"op": "redaction", "page": 0, "fill": "#000000",
                                    "x0": box.x0 - 2, "y0": box.y0 - 2, "x1": box.x1 + 2, "y1": box.y1 + 2}])
    assert result["ok"], result
    saved = result["output_path"]
    assert not _holds(saved, b"MV TEST")
    assert not _holds(saved, b"mvtest")
    doc = fitz.open(saved)
    names = [w.field_name for w in doc[0].widgets()]
    assert names == ["ok"]  # the box outside the black stays
    assert list(doc[0].annots()) == [] and doc[0].get_links() == []
    doc.close()
    assert _form_is_whole(saved)


# --- Delete Pages takes the form fields, comments and bookmarks of the deleted pages out -----

def _crew_papers(path: Path) -> Path:
    """Three pages. Page 2 holds the field shipname = MV TEST with a note,
    a link and an attachment; page 1 holds the field master. The field
    crew has one box on page 1 and one on page 2. A bookmark to each page;
    the one to page 3 sits under the one to page 2."""
    doc = fitz.open()
    for n in range(3):
        page = doc.new_page()
        page.insert_text((50, 50), f"PAGE {n + 1}")
    for page_no, name, value in ((0, "master", "CAPT ONE"), (1, "shipname", "MV TEST")):
        widget = fitz.Widget()
        widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        widget.field_name, widget.field_value, widget.rect = name, value, fitz.Rect(50, 100, 250, 130)
        doc[page_no].add_widget(widget)
    page = doc[1]
    page.add_text_annot((60, 200), "note MV TEST")
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(50, 250, 200, 270), "uri": "https://example.com/mvtest"})
    page.add_file_annot((60, 300), b"crew of MV TEST", "crew.txt")
    doc.set_toc([[1, "Front", 1], [1, "Ship", 2], [2, "Crew", 3]])
    doc.save(path)
    doc.close()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        crew = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Tx, T="crew", V="CREW 20", Kids=[]))
        for page_no in (0, 1):
            kid = pdf.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, Rect=[50, 400, 250, 430],
                Parent=crew, P=pdf.pages[page_no].obj, F=4))
            crew.Kids.append(kid)
            pdf.pages[page_no].obj.Annots.append(kid)
        pdf.Root.AcroForm.Fields.append(crew)
        pdf.save(path)
    return path


def test_delete_pages_takes_out_the_fields_notes_and_bookmarks_of_the_deleted_page(api, tmp_path):
    src = _crew_papers(tmp_path / "crew papers.pdf")
    assert _holds(src, b"MV TEST") and _holds(src, b"mvtest")
    api._load_from_path(str(src))
    result = api.run_delete("2")
    assert result["ok"], result
    saved = result["output_path"]
    assert not _holds(saved, b"MV TEST")
    assert not _holds(saved, b"mvtest")
    assert not _holds(saved, b"shipname")
    doc = fitz.open(saved)
    assert [p.get_text().split()[1] for p in doc] == ["1", "3"]
    assert sorted((w.field_name, w.field_value) for w in doc[0].widgets()) == [("crew", "CREW 20"), ("master", "CAPT ONE")]
    assert list(doc[1].widgets()) == [] and list(doc[1].annots()) == [] and doc[1].get_links() == []
    assert doc.get_toc() == [[1, "Front", 1], [1, "Crew", 2]]
    doc.close()
    assert _form_is_whole(saved)
    with pikepdf.open(saved) as pdf:
        fields = {str(f.T): f for f in pdf.Root.AcroForm.Fields}
        assert sorted(fields) == ["crew", "master"] and len(fields["crew"].Kids) == 1


def test_reorder_still_keeps_every_field_note_and_bookmark(api, tmp_path):
    src = _crew_papers(tmp_path / "crew papers.pdf")
    api._load_from_path(str(src))
    saved = api.run_reorder([2, 1, 0])["output_path"]
    assert _holds(saved, b"MV TEST") and _holds(saved, b"mvtest")
    doc = fitz.open(saved)
    assert [p.get_text().split()[1] for p in doc] == ["3", "2", "1"]
    assert sorted(w.field_value for p in doc for w in p.widgets()) == ["CAPT ONE", "CREW 20", "CREW 20", "MV TEST"]
    assert len(list(doc[1].annots(types=[fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_FILE_ATTACHMENT]))) == 2
    assert len(doc[1].get_links()) == 1
    assert doc.get_toc() == [[1, "Front", 3], [1, "Ship", 2], [2, "Crew", 1]]
    doc.close()
    assert _form_is_whole(saved)


# --- Part F 2 and 8: after Extract the first file stays open; a new file opens on page 1 -----

def test_after_extract_the_first_file_stays_open(api):
    api._load_from_path(str(FIXTURES / "a.pdf"))
    first = api.run_split("extract", "2-4")
    assert first["ok"] and fitz.open(first["output_path"]).page_count == 3
    info = api.get_document_info()
    assert info["name"] == "a.pdf" and info["page_count"] == 4
    second = api.run_split("extract", "2")
    doc = fitz.open(second["output_path"])
    assert doc[0].get_text().startswith("ALPHA page 2")
    doc.close()


# --- Part F 4: a damaged or an empty file is named so ---------------------------------------

def test_damaged_and_empty_files_are_named_so(api, tmp_path):
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes(b"%PDF-1.7\nthis is not a pdf at all " * 20)
    assert api._load_from_path(str(empty)) == {"ok": False, "error": "This file is empty."}
    assert api._load_from_path(str(damaged)) == {"ok": False, "error": "This file is damaged."}
    import base64
    assert api.save_temp_upload("e.pdf", "")["error"] == "This file is empty."
    blob = base64.b64encode(damaged.read_bytes()).decode()
    assert api.save_temp_upload("d.pdf", blob)["error"] == "This file is damaged."
    assert api.load_pdf_bytes("d.pdf", blob)["error"] == "This file is damaged."


# --- Part F 5: the euro sign is named, with what to write instead ----------------------------

def test_euro_sign_message_says_what_to_write(tmp_path):
    from app import edit_ops, page_tools
    doc = fitz.open()
    doc.new_page()
    with pytest.raises(edit_ops.EditOpsError) as caught:
        edit_ops.add_text(doc, 0, 50, 50, "Fee 50 €", 12)
    assert str(caught.value) == unwritable_euro_message()
    with pytest.raises(pdf_ops.PdfOpsError) as caught:
        page_tools.add_watermark(doc, text="50 €")
    assert str(caught.value) == unwritable_euro_message()


def unwritable_euro_message() -> str:
    return "Write EUR, not the euro sign. The built-in font has no euro sign. Nothing was changed."


# --- Part F 6: Edit Text on a turned page writes the way the old text ran -------------------

def test_edit_text_on_a_turned_page_runs_the_way_the_old_text_ran(api):
    import math
    from app import edit_ops
    api._load_from_path(str(FIXTURES / "rot.pdf"))
    span = api.get_text_spans(0)["spans"][0]
    assert span["text"] == "ALPHA page 1" and span["angle"] == 90
    # what the page editor sends: the old box whited out, the new text
    # with its top left one first-baseline across the line from the origin
    lift = span["font_size"] * edit_ops.FIRST_BASELINE
    ops = [{"op": "redaction", "page": 0, "fill": "#ffffff", "x0": span["bbox"][0], "y0": span["bbox"][1],
            "x1": span["bbox"][2], "y1": span["bbox"][3]},
           {"op": "text", "page": 0, "x": span["origin"][0] + lift, "y": span["origin"][1],
            "text": "ALPHA page 9", "font_size": span["font_size"], "color": "#000000", "angle": 90}]
    result = api.edit_apply_batch(ops)
    assert result["ok"], result
    doc = fitz.open(result["output_path"])
    page = doc[0]
    lines = [line for b in page.get_text("dict")["blocks"] for line in b.get("lines", [])
             if "ALPHA page" in "".join(s["text"] for s in line["spans"])]
    assert ["".join(s["text"] for s in line["spans"]) for line in lines] == ["ALPHA page 9"]
    way = fitz.Point(lines[0]["dir"]) * page.rotation_matrix - fitz.Point(0, 0) * page.rotation_matrix
    assert round(math.degrees(math.atan2(way.y, way.x))) == 90
    # in the same place as the old line, as shown
    new_origin = fitz.Point(lines[0]["spans"][0]["origin"]) * page.rotation_matrix
    assert abs(new_origin.x - span["origin"][0]) < 2 and abs(new_origin.y - span["origin"][1]) < 2
    doc.close()


# --- Part F 7: sizes under 1 MB in KB ---------------------------------------------------------

def test_size_words():
    assert pdf_ops.size_text(0) == "0 KB"
    assert pdf_ops.size_text(300) == "1 KB"
    assert pdf_ops.size_text(5_000) == "5 KB"
    assert pdf_ops.size_text(1024 * 1024 - 1) == "1024 KB"
    assert pdf_ops.size_text(1024 * 1024) == "1.00 MB"
    assert pdf_ops.size_text(int(2.5 * 1024 * 1024)) == "2.50 MB"


def test_compress_of_a_small_file_says_kb(api):
    api._load_from_path(str(FIXTURES / "b.pdf"))
    message = api.run_compress("standard")["message"]
    assert "0.00 MB" not in message and " KB" in message


# --- Compress to a size in MB (Pro) ---------------------------------------------------------

MB = 1024 * 1024


def _scans(path: Path, pages: int = 4) -> Path:
    """Made-up colour scans: smooth pictures stored as high quality JPG,
    a typed line on each page."""
    from PIL import ImageFilter
    doc = fitz.open()
    for i in range(pages):
        rnd = random.Random(i)
        small = Image.frombytes("RGB", (170, 240), rnd.randbytes(170 * 240 * 3))
        picture = small.resize((1700, 2400), Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
        buffer = BytesIO()
        picture.save(buffer, "JPEG", quality=95)
        page = doc.new_page()
        page.insert_image(page.rect, stream=buffer.getvalue())
        page.insert_text((50, 50), "Crew list MV TEST", fontsize=14)
    doc.save(path)
    doc.close()
    return path


def _size_after(tmp_path, src, step) -> int:
    out = tmp_path / f"{step.label[:6]}.pdf"
    pdf_ops._compress_with(str(src), out, step)
    return out.stat().st_size


def test_compress_to_a_size_keeps_the_best_quality_that_fits(api, tmp_path):
    src = _scans(tmp_path / "scans.pdf")
    assert src.stat().st_size > 4 * MB
    api._load_from_path(str(src))
    result = api.run_compress_to_size(1.2)
    assert result["ok"] and result["reached"], result
    saved = Path(result["output_path"])
    assert saved.stat().st_size <= 1.2 * MB
    # not harder than needed: Strong also fits, but a lighter step was kept
    assert saved.stat().st_size > _size_after(tmp_path, src, pdf_ops.COMPRESSION_PRESETS["strong"])
    assert result["message"].startswith("From 5.") and ": not bigger than 1.2 MB. Saved as" in result["message"]
    doc = fitz.open(saved)
    assert all("Crew list MV TEST" in page.get_text() for page in doc)  # text untouched
    doc.close()
    assert api.get_document_info()["name"] == "scans.pdf"


def test_compress_to_a_size_that_cannot_be_reached_keeps_the_smallest_and_offers_split(api, tmp_path):
    src = _scans(tmp_path / "scans.pdf")
    api._load_from_path(str(src))
    result = api.run_compress_to_size(0.1)
    assert result["ok"] and result["reached"] is False and result["offer_split"] is True
    saved = Path(result["output_path"])
    assert saved.stat().st_size == _size_after(tmp_path, src, pdf_ops.TARGET_STEPS[-1])
    assert result["message"].startswith("Could not get it down to 0.1 MB. The smallest is ")
    assert "Use Split by size to send it in parts." in result["message"]


def test_compress_to_a_size_of_a_file_already_small_enough_changes_nothing(api, tmp_path):
    src = _scans(tmp_path / "scans.pdf", pages=1)
    api._load_from_path(str(src))
    result = api.run_compress_to_size(10)
    assert result["ok"] and result["unchanged"] and result["output_path"] is None
    assert result["message"].startswith("This file is already not bigger than 10 MB (")
    assert list(Path(api._output_dir()).glob("*.pdf")) == []


def test_compress_to_a_size_of_a_file_that_no_step_makes_smaller(api, tmp_path, monkeypatch):
    import shutil
    src = _scans(tmp_path / "scans.pdf", pages=1)
    monkeypatch.setattr(pdf_ops, "_compress_with", lambda path, out, *a, **k: shutil.copyfile(path, out))
    api._load_from_path(str(src))
    result = api.run_compress_to_size(0.1)
    assert result["ok"] and result["unchanged"] and result["offer_split"] and result["output_path"] is None
    assert result["message"].startswith("This file could not be made smaller (")
    assert list(Path(api._output_dir()).glob("*.pdf")) == []


def test_compress_to_a_size_is_pro_and_refuses_a_wrong_size(api, tmp_path, monkeypatch):
    from app import license as license_mod
    api._load_from_path(str(_scans(tmp_path / "scans.pdf", pages=1)))
    for bad in ("x", 0, -1, 5000):
        assert api.run_compress_to_size(bad)["error"] == "Type the largest size in MB, like 5."
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: False)
    answer = api.run_compress_to_size(1)
    assert answer["ok"] is False and answer["pro_required"] is True
    assert answer["error"] == "Compress to a size is part of Pro. The free trial on this computer has ended."
    assert api.run_compress("standard")["ok"]  # Standard and Strong stay free
    assert api.run_compress("strong")["ok"]


def test_compress_to_a_size_can_be_stopped(api, tmp_path):
    src = _scans(tmp_path / "scans.pdf")
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(pdf_ops.PdfOpsError) as caught:
        pdf_ops.compress_to_size(str(src), MB, work, should_stop=lambda: True)
    assert str(caught.value) == "Stopped. Nothing was saved."
    api._load_from_path(str(src))
    api.stop_job()  # a stop from before does not stop the next job
    assert api.run_compress_to_size(1.2)["ok"]


# --- A form field with boxes on two pages stays one field after a copy of pages ------------

def _repeated_fields(path: Path) -> Path:
    """Three pages. The field ship (text), cargo (radio: grain on page 1,
    coal on page 3) and signed (check box) each have one box on page 1
    and one on page 3; the field master is a plain field on page 2."""
    doc = fitz.open()
    for n in range(3):
        doc.new_page().insert_text((50, 50), f"PAGE {n + 1}")
    widget = fitz.Widget()
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.field_name, widget.field_value, widget.rect = "master", "CAPT ONE", fitz.Rect(50, 100, 250, 130)
    doc[1].add_widget(widget)
    doc.save(path)
    doc.close()
    Name, Dictionary = pikepdf.Name, pikepdf.Dictionary
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        def looks(*states):
            return Dictionary(N=Dictionary({f"/{s}": pdf.make_stream(b"") for s in states}))
        ship = pdf.make_indirect(Dictionary(FT=Name.Tx, T="ship", V="MV TEST", DA="/Helv 10 Tf 0 g", Kids=[]))
        cargo = pdf.make_indirect(Dictionary(FT=Name.Btn, Ff=49152, T="cargo", V=Name("/grain"), Kids=[]))
        signed = pdf.make_indirect(Dictionary(FT=Name.Btn, T="signed", V=Name.Yes, Kids=[]))
        for page_no, state in ((0, "grain"), (2, "coal")):
            page = pdf.pages[page_no].obj
            if "/Annots" not in page:
                page.Annots = pikepdf.Array()
            for field, y, extra in (
                    (ship, 400, {}),
                    (cargo, 450, {"AS": Name("/" + state) if state == "grain" else Name.Off,
                                  "AP": looks(state, "Off")}),
                    (signed, 500, {"AS": Name.Yes, "AP": looks("Yes", "Off")})):
                kid = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=[50, y, 250, y + 30],
                                                   Parent=field, P=page, F=4, **extra))
                field.Kids.append(kid)
                page.Annots.append(kid)
        for field in (ship, cargo, signed):
            pdf.Root.AcroForm.Fields.append(field)
        pdf.save(path)
    return path


def _form_of(path) -> dict:
    """Top field name -> (value, number of boxes on pages); every box on
    a page and every box of a field on a page."""
    with pikepdf.open(path) as pdf:
        on_pages = {a.objgen for page in pdf.pages for a in page.get("/Annots", [])}
        form = {}
        for field in pdf.Root.AcroForm.Fields:
            kids = field.get("/Kids")
            boxes = [k.objgen for k in kids] if kids is not None else [field.objgen]
            assert all(b in on_pages for b in boxes), f"{field.T}: a box is on no page"
            if kids is not None:
                assert all(k.Parent.objgen == field.objgen for k in kids)
            value = field.get("/V")
            form[str(field.T)] = (str(value) if value is not None else None, len(boxes))
        assert pdf._count_orphaned_widgets() == 0
        return form


def _typing_changes_every_box(path, tmp_path, name="ship") -> bool:
    """A new value typed in the first box of the field is the value of
    every box of it."""
    doc = fitz.open(path)
    page = next(p for p in doc if any(w.field_name == name for w in p.widgets()))
    first = next(w for w in page.widgets() if w.field_name == name)
    first.field_value = "MV NEW"
    first.update()
    changed = tmp_path / "typed.pdf"
    doc.save(changed)
    doc.close()
    doc = fitz.open(changed)
    values = [w.field_value for p in doc for w in p.widgets() if w.field_name == name]
    doc.close()
    return len(values) == 2 and values == ["MV NEW", "MV NEW"]


WHOLE = {"ship": ("MV TEST", 2), "cargo": ("/grain", 2), "signed": ("/Yes", 2), "master": ("CAPT ONE", 1)}


def test_a_field_on_two_pages_stays_one_field_in_every_tool_that_copies_pages(api, tmp_path):
    src = _repeated_fields(tmp_path / "repeated.pdf")
    assert _form_of(src) == WHOLE

    api._load_from_path(str(src))
    reordered = api.run_reorder([2, 1, 0])["output_path"]
    assert _form_of(reordered) == WHOLE and _typing_changes_every_box(reordered, tmp_path)

    api._load_from_path(str(src))
    extracted = api.run_split("extract", "1,3")["output_path"]
    assert _form_of(extracted) == {k: v for k, v in WHOLE.items() if k != "master"}
    assert _typing_changes_every_box(extracted, tmp_path)

    api._load_from_path(str(src))
    parts = api.run_split("split", "1-2,3")["output_paths"]
    alone = {"ship": ("MV TEST", 1), "cargo": ("/grain", 1), "signed": ("/Yes", 1)}
    assert _form_of(parts[0]) == {**alone, "master": ("CAPT ONE", 1)}
    assert _form_of(parts[1]) == alone

    api._load_from_path(str(src))
    sized = api.run_split_by_size(2000)["output_paths"]
    assert len(sized) == 1 and _form_of(sized[0]) == WHOLE

    other = tmp_path / "other.pdf"
    shutil.copy(src, other)
    merged = api.run_merge([str(src), str(other)])["output_path"]
    # two files with the same names: each its own field, its two boxes together
    assert _form_of(merged) == {**WHOLE, **{f"{k}+1": v for k, v in WHOLE.items()}}
    assert _typing_changes_every_box(merged, tmp_path) and _typing_changes_every_box(merged, tmp_path, "ship+1")

    fronts = api.run_merge([str(src), str(FIXTURES / "a.pdf")], mode="alternate")["output_path"]
    assert _form_of(fronts) == WHOLE and _typing_changes_every_box(fronts, tmp_path)

    api._load_from_path(str(src))
    halves = api.run_split_in_half("left_right", "")["output_path"]
    assert _form_of(halves) == WHOLE and _typing_changes_every_box(halves, tmp_path)

    api._load_from_path(str(src))
    deleted = api.run_delete("2")["output_path"]
    assert _form_of(deleted) == {k: v for k, v in WHOLE.items() if k != "master"}
    assert _typing_changes_every_box(deleted, tmp_path)


def test_a_page_taken_twice_keeps_its_own_copy_of_the_field(tmp_path):
    src = _repeated_fields(tmp_path / "repeated.pdf")
    out = tmp_path / "twice.pdf"
    pdf_ops.extract_pages(str(src), [0, 0, 2], str(out))
    form = _form_of(out)
    assert form["ship"] == ("MV TEST", 2) and form["ship+1"] == ("MV TEST", 1)
