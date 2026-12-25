"""The tools added in 2.1.0: Sign, page numbers with header and footer,
Watermark, Flatten, Crop, Split by size, Split in half, fronts and
backs, grey Compress, text and pictures out of the PDF, TIFF.
Temporary folders only (see conftest.py)."""
import base64
import io
import json
import random
from pathlib import Path
from unittest.mock import MagicMock

import fitz
import pikepdf
import pytest
from PIL import Image

from app import api as api_module
from app import license as license_mod
from app import output_paths, page_tools, pdf_ops, sign_store
from app.api import Api

ROTATIONS = (0, 90, 180, 270)
NO_DOC = {"ok": False, "error": "No document loaded."}


@pytest.fixture
def api():
    instance = Api()
    yield instance
    instance.shutdown()


@pytest.fixture
def trial_over(monkeypatch):
    """Free version: the trial has ended and there is no licence."""
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: False)


# --- helpers -------------------------------------------------------------------

def _doc(pages=3, size=(300, 500), rotation=0, sizes=None) -> fitz.Document:
    """Pages with "Body N" near the top left of the stored page."""
    doc = fitz.open()
    for n in range(pages):
        width, height = sizes[n] if sizes else size
        page = doc.new_page(width=width, height=height)
        page.insert_text((60, 120), f"Body {n + 1}", fontsize=14)
        page.set_rotation(rotation)
    data = doc.tobytes()
    doc.close()
    return fitz.open(stream=data, filetype="pdf")


def _file(folder, name="doc.pdf", **kwargs) -> str:
    doc = _doc(**kwargs)
    out = Path(folder) / name
    doc.save(out)
    doc.close()
    return str(out)


def _locked(folder, password="s3cret", name="locked.pdf", **kwargs) -> str:
    plain = _file(folder, "plain_for_lock.pdf", **kwargs)
    out = Path(folder) / name
    pdf_ops.encrypt_pdf(plain, str(out), password)
    return str(out)


def _snap(doc: fitz.Document) -> list:
    """What the document holds, to see that nothing was changed. (The
    bytes of two saves of the same document are never the same.)"""
    return [(tuple(page.rect), page.rotation, page.get_text(), len(page.get_images()),
             len(list(page.widgets() or [])), hash(page.get_pixmap().samples)) for page in doc]


def _reopen(doc: fitz.Document) -> fitz.Document:
    return fitz.open(stream=doc.tobytes(), filetype="pdf")


def _shown_words(page: fitz.Page) -> list[tuple[str, fitz.Rect]]:
    """Words with their box on the page as shown."""
    return [(w[4], (fitz.Rect(w[:4]) * page.rotation_matrix).normalize()) for w in page.get_text("words")]


def _word_box(page: fitz.Page, word: str) -> fitz.Rect:
    return next(box for text, box in _shown_words(page) if text == word)


def _png(size=(200, 80), color=(20, 30, 160, 255), mode="RGBA") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


def _signature_png() -> bytes:
    """A blue stroke on a see-through sheet, like the drawing pad makes."""
    img = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
    for x in range(40, 260):
        for y in range(50, 62):
            img.putpixel((x, y), (10, 20, 150, 255))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _scan_on_white() -> bytes:
    """A dark stamp on white paper, as a JPG from a phone."""
    img = Image.new("RGB", (240, 160), (255, 255, 255))
    for x in range(60, 180):
        for y in range(40, 120):
            img.putpixel((x, y), (30, 30, 30))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _noise_image(size=(900, 700), seed=3) -> Image.Image:
    random.seed(seed)
    img = Image.new("RGB", size)
    px = img.load()
    for x in range(0, size[0], 6):
        for y in range(0, size[1], 6):
            c = (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
            for dx in range(6):
                for dy in range(6):
                    if x + dx < size[0] and y + dy < size[1]:
                        px[x + dx, y + dy] = c
    return img


def _colour_scan_pdf(folder, pages=2, name="scan.pdf") -> str:
    """Each page is one colour picture, like a scanner makes."""
    doc = fitz.open()
    for n in range(pages):
        buf = io.BytesIO()
        _noise_image(seed=n + 1).save(buf, "JPEG", quality=92)
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buf.getvalue())
    out = Path(folder) / name
    doc.save(out)
    doc.close()
    return str(out)


def _is_grey(pixel) -> bool:
    return max(pixel) - min(pixel) <= 6


# =================================================================================
# page numbers, header and footer
# =================================================================================

@pytest.mark.parametrize("rotation", ROTATIONS)
def test_numbers_header_and_footer_sit_where_they_were_asked_for(rotation):
    doc = _doc(pages=3, rotation=rotation)
    page_tools.add_header_footer(doc, None, "bottom-right", "page_n_of_total", 1,
                                 "MV EXAMPLE", "left", "Voyage 12", "center", 10)
    doc = _reopen(doc)
    for n, page in enumerate(doc, start=1):
        width, height = page.rect.width, page.rect.height
        header = _word_box(page, "MV")
        assert header.x0 == pytest.approx(page_tools.EDGE_MARGIN, abs=1.5) and header.y1 < 50
        footer = _word_box(page, "Voyage")
        assert footer.y0 > height - 50 and abs((footer.x0 + _word_box(page, "12").x1) / 2 - width / 2) < 3
        number_end = [box for text, box in _shown_words(page) if text == "3" and box.y0 > height - 50][-1]
        assert number_end.x1 == pytest.approx(width - page_tools.EDGE_MARGIN, abs=1.5)
        # written upright: wider than high on the page as shown
        assert header.width > header.height
        assert f"Page {n} of 3" in " ".join(text for text, box in _shown_words(page) if box.y0 > height - 50)
        assert f"Body {n}" in page.get_text()


def test_number_styles():
    assert [page_tools.number_text(s, 2, 9) for s in
            ("n", "page_n", "n_of_total", "page_n_of_total", "n_slash_total")] == \
        ["2", "Page 2", "2 of 9", "Page 2 of 9", "2 / 9"]
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.number_text("roman", 1, 1)


def test_numbers_on_a_range_start_where_asked_and_count_the_range():
    doc = _doc(pages=5)
    page_tools.add_header_footer(doc, [1, 2, 3], "top-center", "n_of_total", 1)
    doc = _reopen(doc)
    tops = [" ".join(t for t, b in _shown_words(p) if b.y1 < 50) for p in doc]
    assert tops == ["", "1 of 3", "2 of 3", "3 of 3", ""]

    doc = _doc(pages=3)
    page_tools.add_header_footer(doc, None, "bottom-center", "page_n", 7)
    assert ["Page 7" in p.get_text() for p in _reopen(doc)] == [True, False, False]
    assert "Page 9" in _reopen(doc)[2].get_text()


def test_numbers_on_pages_of_different_sizes():
    doc = _doc(pages=3, sizes=[(300, 500), (842, 595), (200, 200)])
    page_tools.add_header_footer(doc, None, "bottom-right", "n", 1)
    doc = _reopen(doc)
    for n, page in enumerate(doc, start=1):
        box = [b for t, b in _shown_words(page) if t == str(n) and b.y0 > page.rect.height - 50][0]
        assert box.x1 == pytest.approx(page.rect.width - page_tools.EDGE_MARGIN, abs=1.5)
        assert box.y1 < page.rect.height - 20


def test_number_and_text_in_the_same_corner_share_one_line():
    doc = _doc(pages=1)
    page_tools.add_header_footer(doc, None, "bottom-left", "n", 4, footer_text="Crew list", footer_align="left")
    words = [t for t, b in _shown_words(_reopen(doc)[0]) if b.y0 > 450]
    assert words == ["Crew", "list", "4"]


@pytest.mark.parametrize("kwargs,message", [
    (dict(), "Choose page numbers or type a header or footer text first."),
    (dict(header_text="   "), "Choose page numbers or type a header or footer text first."),
    (dict(number_position="middle"), "Unknown place for the page number."),
    (dict(number_position="top-left", number_style="roman"), "Unknown page number style."),
    (dict(header_text="x", header_align="up"), "Unknown place for the text."),
    (dict(header_text="x", font_size=2), "The letter size must be from 6 to 36."),
    (dict(header_text="x", font_size="big"), "The start number and the letter size must be numbers."),
    (dict(number_position="top-left", start=-1), "The start number must be 0 or more."),
])
def test_header_footer_refuses_wrong_input(kwargs, message):
    doc = _doc(pages=1)
    before = _snap(doc)
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        page_tools.add_header_footer(doc, None, **kwargs)
    assert str(e.value) == message
    assert _snap(doc) == before


def test_header_text_the_font_cannot_write_is_refused():
    doc = _doc(pages=1)
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        page_tools.add_header_footer(doc, None, header_text="Отчёт")
    assert "cannot write these letters" in str(e.value)


def test_pages_out_of_range_and_empty_list_are_refused():
    doc = _doc(pages=2)
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.add_header_footer(doc, [5], "top-left")
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.add_header_footer(doc, [], "top-left")


def test_api_header_footer_saves_a_new_file_and_becomes_the_open_document(api, tmp_path):
    src = _file(tmp_path, "report.pdf", pages=4)
    original = Path(src).read_bytes()
    api._load_from_path(src)
    result = api.run_header_footer({"number_position": "bottom-center", "number_style": "page_n_of_total",
                                    "start": 1, "pages": "2-4", "header_text": "MV EXAMPLE", "font_size": 9})
    assert result["ok"], result
    assert result["message"].startswith("Written on 3 pages.")
    assert Path(src).read_bytes() == original
    saved = fitz.open(result["output_path"])
    assert "Page 1 of 3" in saved[1].get_text() and "Page 3 of 3" in saved[3].get_text()
    assert "MV EXAMPLE" not in saved[0].get_text() and "MV EXAMPLE" in saved[1].get_text()
    saved.close()
    assert "Page 2 of 3" in api.doc[2].get_text()
    assert api.get_document_info()["name"] == "report.pdf"


def test_api_header_footer_wrong_range_is_refused_before_any_dialog(api, tmp_path):
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(_file(tmp_path, pages=2))
    api._window = MagicMock()
    for options in ({"number_position": "top-left", "pages": "9"}, {"pages": ""}, {"header_text": "Ж"}):
        result = api.run_header_footer(options)
        assert result["ok"] is False and "error" in result
    api._window.create_file_dialog.assert_not_called()
    assert "1" not in [t for t, b in _shown_words(api.doc[0]) if b.y1 < 50]


def test_api_header_footer_on_a_protected_file_keeps_the_password(api, tmp_path):
    api._load_from_path(_locked(tmp_path))
    api.open_with_password("s3cret")
    result = api.run_header_footer({"number_position": "top-right"})
    assert result["ok"] and "keeps the password" in result["message"]
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("s3cret")
    assert [b for t, b in _shown_words(saved[2]) if t == "3" and b.y1 < 50]
    saved.close()


def test_preview_shows_the_page_with_its_real_number(api, tmp_path):
    api._load_from_path(_file(tmp_path, pages=5))
    before = _snap(api.doc)
    answer = api.preview_header_footer({"number_position": "top-left", "number_style": "page_n_of_total",
                                        "pages": "2-5", "start": 1}, 3)
    assert answer["ok"] and answer["page"] == 3
    img = Image.open(io.BytesIO(base64.b64decode(answer["data"])))
    assert img.size == (answer["width"], answer["height"])
    # the open document is not changed by looking
    assert _snap(api.doc) == before and api.doc.page_count == 5
    # the text is really in the picture: dark pixels in the top left corner
    scale = img.width / 300
    corner = img.crop((int(20 * scale), int(20 * scale), int(120 * scale), int(45 * scale))).convert("L")
    assert corner.getextrema()[0] < 100
    # a page outside the range: the first page of the range is shown
    assert api.preview_header_footer({"number_position": "top-left", "pages": "2-5"}, 0)["page"] == 1
    # wrong input comes back as a message
    assert api.preview_header_footer({"pages": "2-5"}, 0)["ok"] is False


# =================================================================================
# watermark
# =================================================================================

def _ink(page, test, box=None) -> int:
    pix = page.get_pixmap()
    box = fitz.Rect(box) if box else fitz.Rect(0, 0, pix.width, pix.height)
    return sum(1 for x in range(int(box.x0), int(box.x1), 2) for y in range(int(box.y0), int(box.y1), 2)
               if test(pix.pixel(x, y)))


def _reddish(c):
    return c[0] > c[1] + 25 and c[0] > c[2] + 25


@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("diagonal", [True, False])
def test_text_watermark_is_centred_see_through_and_on_top(rotation, diagonal):
    doc = _doc(pages=2, rotation=rotation)
    count = page_tools.add_watermark(doc, None, "COPY", None, diagonal, "large", 0.3, "red")
    assert count == 2
    doc = _reopen(doc)
    for page in doc:
        width, height = page.rect.width, page.rect.height
        pix = page.get_pixmap()
        xs, ys = [], []
        for x in range(0, pix.width, 2):
            for y in range(0, pix.height, 2):
                if _reddish(pix.pixel(x, y)):
                    xs.append(x)
                    ys.append(y)
        assert len(xs) > 200
        # centred on the page as shown
        assert abs((min(xs) + max(xs)) / 2 - width / 2) < width * 0.06
        assert abs((min(ys) + max(ys)) / 2 - height / 2) < height * 0.06
        if diagonal:
            # it climbs from the lower left to the upper right
            left = [y for x, y in zip(xs, ys) if x < width / 2 - 20]
            right = [y for x, y in zip(xs, ys) if x > width / 2 + 20]
            assert sum(left) / len(left) > sum(right) / len(right) + 10
        else:
            assert max(ys) - min(ys) < max(xs) - min(xs)
        # see-through: pale red, never the full colour
        assert all(pix.pixel(x, y)[1] > 120 for x, y in list(zip(xs, ys))[::25])
        # the page text is still there and can still be read as text
        assert "Body" in page.get_text() and "COPY" in page.get_text()


def test_watermark_sizes_grow():
    widths = []
    for size in ("small", "medium", "large"):
        doc = _doc(pages=1, size=(595, 842))
        page_tools.add_watermark(doc, None, "For port clearance only", None, False, size, 0.5, "grey")
        page = _reopen(doc)[0]
        boxes = [b for t, b in _shown_words(page) if t in ("For", "only")]
        widths.append(boxes[-1].x1 - boxes[0].x0)
    assert widths[0] < widths[1] < widths[2] <= 595


def test_watermark_grey_and_strength():
    doc = _doc(pages=1)
    page_tools.add_watermark(doc, None, "DRAFT", None, False, "large", 1.0, "grey")
    middle = (0, 200, 300, 300)  # the watermark, away from the page text
    assert _ink(_reopen(doc)[0], lambda c: _is_grey(c) and 90 < c[0] < 140, middle) > 100
    doc = _doc(pages=1)
    page_tools.add_watermark(doc, None, "DRAFT", None, False, "large", 0.1, "grey")
    assert _ink(_reopen(doc)[0], lambda c: _is_grey(c) and c[0] < 190, middle) == 0
    assert _ink(_reopen(doc)[0], lambda c: _is_grey(c) and 200 < c[0] < 250, middle) > 100


def test_watermark_only_on_the_chosen_pages_and_mixed_sizes():
    doc = _doc(pages=3, sizes=[(300, 500), (842, 595), (200, 200)])
    assert page_tools.add_watermark(doc, [1, 2], "COPY", None, True, "medium", 0.4, "red") == 2
    doc = _reopen(doc)
    assert _ink(doc[0], _reddish) == 0
    for page in (doc[1], doc[2]):
        pix_w, pix_h = page.rect.width, page.rect.height
        assert _ink(page, _reddish, (pix_w * 0.3, pix_h * 0.3, pix_w * 0.7, pix_h * 0.7)) > 20
        # nothing runs off the page: the outer rim stays clean
        assert _ink(page, _reddish, (0, 0, pix_w, pix_h * 0.04)) == 0


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_picture_watermark_is_placed_upright_in_the_middle(rotation):
    stamp = Image.new("RGBA", (200, 100), (200, 0, 0, 255))
    for x in range(200):
        for y in range(20):
            stamp.putpixel((x, y), (0, 0, 200, 255))  # blue strip along the top
    buf = io.BytesIO()
    stamp.save(buf, "PNG")
    doc = _doc(pages=2, rotation=rotation)
    page_tools.add_watermark(doc, None, "", buf.getvalue(), False, "medium", 1.0, "grey")
    doc = _reopen(doc)
    # the picture is stored once and used on both pages
    assert len({img[0] for page in doc for img in page.get_images()}) == 1
    page = doc[0]
    width, height = page.rect.width, page.rect.height
    pix = page.get_pixmap()
    box_w = width * 0.5
    box_h = box_w / 2
    top = pix.pixel(int(width / 2), int(height / 2 - box_h / 2 + box_h * 0.08))
    middle = pix.pixel(int(width / 2), int(height / 2 + box_h * 0.2))
    assert top[2] > 150 and top[0] < 80
    assert middle[0] > 150 and middle[2] < 80
    assert pix.pixel(int(width / 2 - box_w / 2 - 6), int(height / 2)) == (255, 255, 255)


def test_picture_watermark_strength_and_diagonal():
    doc = _doc(pages=1)
    page_tools.add_watermark(doc, None, "", _png((200, 100), (200, 0, 0, 255)), True, "medium", 0.25, "grey")
    page = _reopen(doc)[0]
    c = page.get_pixmap().pixel(150, 250)
    assert c[0] > 230 and 170 < c[1] < 215  # pale red, not solid
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.add_watermark(_doc(pages=1), None, "", b"not a picture")


@pytest.mark.parametrize("kwargs,message", [
    (dict(text=""), "Type the watermark text or choose a picture first."),
    (dict(text="  \n "), "Type the watermark text or choose a picture first."),
    (dict(text="COPY", size="huge"), "Unknown watermark size."),
    (dict(text="COPY", color="green"), "Unknown watermark colour."),
    (dict(text="COPY", opacity=0), "The strength must be from 5 to 100 percent."),
    (dict(text="COPY", opacity="x"), "The strength must be a number."),
])
def test_watermark_refuses_wrong_input(kwargs, message):
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        page_tools.add_watermark(_doc(pages=1), None, **kwargs)
    assert str(e.value) == message


def test_api_watermark_is_pro(api, tmp_path, trial_over):
    api._load_from_path(_file(tmp_path))
    before = _snap(api.doc)
    for answer in (api.run_watermark({"text": "COPY"}), api.preview_watermark({"text": "COPY"}, 0)):
        assert answer["ok"] is False and answer["pro_required"] is True
        assert answer["error"] == "Watermark is part of Pro. The free trial on this computer has ended."
    assert _snap(api.doc) == before
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_api_watermark_text_and_picture(api, tmp_path):
    src = _file(tmp_path, "crew list.pdf", pages=3)
    original = Path(src).read_bytes()
    api._load_from_path(src)
    result = api.run_watermark({"text": "COPY", "diagonal": True, "size": "large", "opacity": 30,
                                "color": "red", "pages": "1,3"})
    assert result["ok"], result
    assert result["message"].startswith("Watermark put on 2 pages.")
    saved = fitz.open(result["output_path"])
    assert ["COPY" in p.get_text() for p in saved] == [True, False, True]
    saved.close()
    assert Path(src).read_bytes() == original

    picture = api.run_watermark({"image": _b64(_png((120, 60), (200, 0, 0, 255))), "text": "ignored",
                                 "diagonal": False, "size": "small", "opacity": 100, "pages": "2"})
    assert picture["ok"], picture
    saved = fitz.open(picture["output_path"])
    assert len(saved[1].get_images()) == 1 and len(saved[0].get_images()) == 0
    assert "ignored" not in saved[1].get_text()
    saved.close()

    assert api.run_watermark({"text": "COPY", "pages": "0"})["ok"] is False
    assert api.run_watermark({"image": "@@not base64@@"})["ok"] is False
    preview = api.preview_watermark({"text": "DRAFT", "pages": "2-3"}, 0)
    assert preview["ok"] and preview["page"] == 1


def test_api_watermark_on_a_protected_file(api, tmp_path):
    api._load_from_path(_locked(tmp_path))
    api.open_with_password("s3cret")
    result = api.run_watermark({"text": "COPY"})
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("s3cret") and "COPY" in saved[0].get_text()
    saved.close()


# =================================================================================
# flatten
# =================================================================================

def _form_doc(rotation=0) -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page(width=300, height=500)
    page.insert_text((40, 60), "Ship name:", fontsize=12)
    widget = fitz.Widget()
    widget.field_name = "ship"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(40, 100, 250, 124)
    widget.field_value = "MV EXAMPLE"
    page.add_widget(widget)
    box = fitz.Widget()
    box.field_name = "agreed"
    box.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
    box.rect = fitz.Rect(40, 140, 56, 156)
    box.field_value = True
    page.add_widget(box)
    page.add_highlight_annot(quads=[fitz.Rect(40, 46, 110, 64)])
    page.add_freetext_annot(fitz.Rect(40, 200, 250, 230), "Checked by C/O")
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(40, 300, 200, 320), "uri": "https://captainmunar.com"})
    page.set_rotation(rotation)
    data = doc.tobytes()
    doc.close()
    return fitz.open(stream=data, filetype="pdf")


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_flatten_makes_fields_and_notes_part_of_the_page(rotation):
    doc = _form_doc(rotation)
    before = doc[0].get_pixmap()
    assert page_tools.count_fields_and_notes(doc) == (2, 2)

    counted = page_tools.flatten(doc)

    assert counted == {"fields": 2, "notes": 2}
    doc = _reopen(doc)
    page = doc[0]
    assert list(page.widgets()) == [] and list(page.annots()) == []
    assert doc.is_form_pdf is False
    # what was typed in the field is page text now
    text = page.get_text()
    assert "MV EXAMPLE" in text and "Checked by C/O" in text and "Ship name:" in text
    # the page looks the same
    after = page.get_pixmap()
    different = sum(1 for a, b in zip(before.samples[::3], after.samples[::3]) if abs(a - b) > 40)
    assert different < len(before.samples) / 3 * 0.002
    # a link is not a note: it still works
    assert [l["uri"] for l in page.get_links()] == ["https://captainmunar.com"]


def test_flatten_with_nothing_to_flatten():
    doc = _doc(pages=2)
    before = _snap(doc)
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        page_tools.flatten(doc)
    assert str(e.value) == "This PDF has no form fields and no notes or marks. There is nothing to flatten."
    assert _snap(doc) == before


def test_api_flatten(api, tmp_path):
    src = tmp_path / "form.pdf"
    _form_doc().save(src)
    original = src.read_bytes()
    api._load_from_path(str(src))
    assert api.get_flatten_info() == {"ok": True, "fields": 2, "notes": 2}

    # the value is filled in the editor first, then flattened: the new value is what stays
    assert api.edit_fill_form_field(0, "ship", "MV CARMEN")["ok"]
    result = api.run_flatten()

    assert result["ok"], result
    assert result["message"].startswith("Flattened: 2 form fields and 2 notes or marks made part of the page.")
    assert src.read_bytes() == original
    saved = fitz.open(result["output_path"])
    assert list(saved[0].widgets()) == [] and "MV CARMEN" in saved[0].get_text()
    saved.close()
    assert api.get_flatten_info() == {"ok": True, "fields": 0, "notes": 0}
    again = api.run_flatten()
    assert again["ok"] is False and "nothing to flatten" in again["error"]


def test_api_flatten_on_a_protected_file(api, tmp_path):
    plain = tmp_path / "form.pdf"
    _form_doc().save(plain)
    locked = tmp_path / "form_locked.pdf"
    pdf_ops.encrypt_pdf(str(plain), str(locked), "pw")
    api._load_from_path(str(locked))
    api.open_with_password("pw")
    result = api.run_flatten()
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("pw") and list(saved[0].widgets()) == []
    saved.close()


# =================================================================================
# crop
# =================================================================================

def _marked_doc(rotation=0, size=(300, 500), pages=1) -> fitz.Document:
    """A red block near the top left and a blue block near the bottom
    right of the stored page, with white all around."""
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page(width=size[0], height=size[1])
        page.draw_rect(fitz.Rect(60, 80, 140, 160), color=None, fill=(1, 0, 0))
        page.draw_rect(fitz.Rect(size[0] - 120, size[1] - 150, size[0] - 50, size[1] - 70), color=None, fill=(0, 0, 1))
        page.set_rotation(rotation)
    data = doc.tobytes()
    doc.close()
    return fitz.open(stream=data, filetype="pdf")


def _same_picture(a: fitz.Pixmap, b: fitz.Pixmap) -> bool:
    if abs(a.width - b.width) > 1 or abs(a.height - b.height) > 1:
        return False
    w, h = min(a.width, b.width), min(a.height, b.height)
    wrong = 0
    for x in range(2, w - 2, 3):
        for y in range(2, h - 2, 3):
            if sum(abs(p - q) for p, q in zip(a.pixel(x, y), b.pixel(x, y))) > 90:
                wrong += 1
    return wrong <= (w * h / 9) * 0.01


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_crop_keeps_exactly_the_box_that_was_drawn(rotation):
    doc = _marked_doc(rotation)
    page = doc[0]
    width, height = page.rect.width, page.rect.height
    box = [0.1, 0.1, 0.6, 0.45]
    shown = fitz.Rect(box[0] * width, box[1] * height, box[2] * width, box[3] * height)
    wanted = page.get_pixmap(clip=shown)

    assert page_tools.crop_pages(doc, None, box) == 1

    doc = _reopen(doc)
    page = doc[0]
    assert page.rect.width == pytest.approx(shown.width, abs=0.5)
    assert page.rect.height == pytest.approx(shown.height, abs=0.5)
    assert page.rotation == rotation
    assert _same_picture(page.get_pixmap(), wanted)


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_crop_twice_works_on_what_is_shown(rotation):
    doc = _marked_doc(rotation)
    page_tools.crop_pages(doc, None, [0.05, 0.05, 0.95, 0.95])
    doc = _reopen(doc)
    page = doc[0]
    width, height = page.rect.width, page.rect.height
    shown = fitz.Rect(0.2 * width, 0.1 * height, 0.9 * width, 0.7 * height)
    wanted = page.get_pixmap(clip=shown)
    page_tools.crop_pages(doc, None, [0.2, 0.1, 0.9, 0.7])
    assert _same_picture(_reopen(doc)[0].get_pixmap(), wanted)


def test_crop_one_box_on_pages_of_different_sizes_and_only_the_chosen_ones():
    doc = _doc(pages=3, sizes=[(300, 500), (842, 595), (200, 200)])
    assert page_tools.crop_pages(doc, [0, 1], [0.0, 0.0, 0.5, 0.5]) == 2
    doc = _reopen(doc)
    assert [(round(p.rect.width), round(p.rect.height)) for p in doc] == [(150, 250), (421, 298), (200, 200)]
    # nothing is deleted: the text outside the box is hidden, not removed
    assert doc[0].mediabox == fitz.Rect(0, 0, 300, 500)


@pytest.mark.parametrize("box", [None, [], [0.1, 0.1], ["a", 0, 1, 1], [0.5, 0.5, 0.5, 0.5], [0.2, 0.2, 0.205, 0.9]])
def test_crop_without_a_real_box_is_refused(box):
    doc = _doc(pages=1)
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        page_tools.crop_pages(doc, None, box)
    assert str(e.value) == "Draw the crop box on the page first."
    assert _reopen(doc)[0].rect == fitz.Rect(0, 0, 300, 500)


def test_crop_box_given_backwards_or_past_the_edge_is_put_right():
    doc = _doc(pages=1)
    page_tools.crop_pages(doc, None, [0.9, 1.4, -0.2, 0.5])
    page = _reopen(doc)[0]
    assert (round(page.rect.width), round(page.rect.height)) == (270, 250)


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_trim_cuts_the_white_edge_and_keeps_everything_else(rotation):
    doc = _marked_doc(rotation)
    page = doc[0]
    found = page_tools.content_box(page)
    pad = page_tools.TRIM_PADDING
    expected = fitz.Rect(found.x0 - pad, found.y0 - pad, found.x1 + pad, found.y1 + pad)
    wanted = page.get_pixmap(clip=expected)

    assert page_tools.trim_margins(doc) == {"changed": 1, "unchanged": 0}

    page = _reopen(doc)[0]
    # stored page: red block from 60,80 and blue block to 250,430 -> 190 x 350 plus the rim
    long_side, short_side = sorted((page.rect.width, page.rect.height), reverse=True)
    assert long_side == pytest.approx(350 + 2 * pad, abs=3) and short_side == pytest.approx(190 + 2 * pad, abs=3)
    assert _same_picture(page.get_pixmap(), wanted)
    pix = page.get_pixmap()
    colours = {pix.pixel(x, y) for x in range(0, pix.width, 4) for y in range(0, pix.height, 4)}
    assert (255, 0, 0) in colours and (0, 0, 255) in colours


def test_trim_leaves_empty_and_full_pages_alone():
    doc = fitz.open()
    doc.new_page(width=300, height=500)                                    # empty
    full = doc.new_page(width=300, height=500)
    full.draw_rect(full.rect, color=None, fill=(0.2, 0.2, 0.2))           # ink to every edge
    marked = doc.new_page(width=300, height=500)
    marked.draw_rect(fitz.Rect(100, 100, 200, 200), color=None, fill=(0, 0, 0))
    doc = _reopen(doc)
    assert page_tools.trim_margins(doc) == {"changed": 1, "unchanged": 2}
    doc = _reopen(doc)
    assert [(round(p.rect.width), round(p.rect.height)) for p in doc] == [(300, 500), (300, 500), (116, 116)]
    assert page_tools.content_box(doc[0]) is None


def test_api_crop_box_and_auto(api, tmp_path):
    src = tmp_path / "scan.pdf"
    _marked_doc(pages=3).save(src)
    original = src.read_bytes()
    api._load_from_path(str(src))

    result = api.run_crop("box", [0.1, 0.1, 0.6, 0.45], "2")
    assert result["ok"] and result["message"].startswith("Cropped 1 page.")
    assert [round(p.rect.width) for p in api.doc] == [300, 150, 300]

    auto = api.run_crop("auto", None, "")
    assert auto["ok"], auto
    assert auto["message"].startswith("White edge cut off on 3 pages.")
    saved = fitz.open(auto["output_path"])
    assert all(p.rect.width < 300 for p in saved)
    saved.close()
    assert src.read_bytes() == original

    # nothing left to cut: said plainly, no new file
    files_before = sorted(output_paths.get_output_dir().iterdir())
    again = api.run_crop("auto", None, "")
    assert again == {"ok": False, "error": "No white edge was found to cut off. Nothing was changed."}
    assert sorted(output_paths.get_output_dir().iterdir()) == files_before


def test_api_crop_refuses_wrong_input(api, tmp_path):
    api._load_from_path(_file(tmp_path, pages=2))
    assert api.run_crop("box", None, "")["error"] == "Draw the crop box on the page first."
    assert api.run_crop("box", [0, 0, 1, 1], "7")["ok"] is False
    assert api.run_crop("circle", [0, 0, 1, 1], "")["error"] == "Unknown way to crop."
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_api_crop_on_a_protected_file(api, tmp_path):
    api._load_from_path(_locked(tmp_path))
    api.open_with_password("s3cret")
    result = api.run_crop("box", [0, 0, 0.5, 0.5], "")
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("s3cret") and round(saved[0].rect.width) == 150
    saved.close()


# =================================================================================
# split in half, split by size
# =================================================================================

@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("direction", page_tools.HALF_DIRECTIONS)
def test_split_in_half_gives_the_two_halves_in_reading_order(rotation, direction):
    doc = _marked_doc(rotation, pages=2)
    page = doc[0]
    width, height = page.rect.width, page.rect.height
    if direction == "left_right":
        halves = [fitz.Rect(0, 0, width / 2, height), fitz.Rect(width / 2, 0, width, height)]
    else:
        halves = [fitz.Rect(0, 0, width, height / 2), fitz.Rect(0, height / 2, width, height)]
    wanted = [page.get_pixmap(clip=h) for h in halves]

    assert page_tools.split_in_half(doc, None, direction) == 4

    doc = _reopen(doc)
    assert doc.page_count == 4
    for start in (0, 2):
        assert _same_picture(doc[start].get_pixmap(), wanted[0])
        assert _same_picture(doc[start + 1].get_pixmap(), wanted[1])


def test_split_in_half_only_the_chosen_pages():
    doc = _doc(pages=3, sizes=[(600, 400), (300, 400), (600, 400)])
    assert page_tools.split_in_half(doc, [0, 2], "left_right") == 5
    assert [round(p.rect.width) for p in _reopen(doc)] == [300, 300, 300, 300, 300]
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.split_in_half(_doc(pages=1), None, "diagonal")
    with pytest.raises(pdf_ops.PdfOpsError):
        page_tools.split_in_half(_doc(pages=1), [], "left_right")


def test_api_split_in_half(api, tmp_path):
    src = _file(tmp_path, "booklet.pdf", pages=2, size=(842, 595))
    original = Path(src).read_bytes()
    api._load_from_path(src)
    result = api.run_split_in_half("left_right", "")
    assert result["ok"] and result["page_count"] == 4
    assert Path(result["output_path"]).name == "booklet_halves.pdf"
    assert result["message"].startswith("Pages cut in half. The PDF now has 4 pages.")
    assert api.doc.page_count == 4 and round(api.doc[0].rect.width) == 421
    assert Path(src).read_bytes() == original
    assert api.run_split_in_half("left_right", "99")["ok"] is False
    assert api.run_split_in_half("sideways", "")["ok"] is False


def _heavy_pdf(folder, pages=6, name="heavy.pdf") -> str:
    """Each page carries its own picture of about 150 KB."""
    doc = fitz.open()
    for n in range(pages):
        buf = io.BytesIO()
        _noise_image((500, 400), seed=n + 10).save(buf, "JPEG", quality=95)
        page = doc.new_page(width=595, height=842)
        page.insert_image(fitz.Rect(40, 40, 555, 452), stream=buf.getvalue())
        page.insert_text((40, 500), f"Sheet {n + 1}", fontsize=14)
    out = Path(folder) / name
    doc.save(out)
    doc.close()
    return str(out)


def test_split_by_size_parts_fit_and_hold_every_page_in_order(tmp_path):
    src = _heavy_pdf(tmp_path, pages=7)
    whole = Path(src).stat().st_size
    one_page = whole / 7
    limit = int(one_page * 2.6)
    out = tmp_path / "parts"
    out.mkdir()

    parts, too_big = pdf_ops.split_by_size(src, limit, out, "heavy")

    assert too_big == 0
    assert [p.name for p in parts] == [f"heavy_part{i}.pdf" for i in range(1, len(parts) + 1)]
    assert all(p.stat().st_size <= limit for p in parts)
    texts = []
    for p in parts:
        with fitz.open(p) as d:
            texts.extend(page.get_text().strip() for page in d)
    assert texts == [f"Sheet {n}" for n in range(1, 8)]
    # as few parts as the limit allows: two pages fit, three do not
    assert [fitz.open(p).page_count for p in parts] == [2, 2, 2, 1]


def test_split_by_size_whole_file_fits_in_one_part(tmp_path):
    src = _heavy_pdf(tmp_path, pages=3)
    parts, too_big = pdf_ops.split_by_size(src, 50 * 1024 * 1024, tmp_path, "all")
    assert len(parts) == 1 and too_big == 0
    assert fitz.open(parts[0]).page_count == 3


def test_split_by_size_a_page_bigger_than_the_limit_goes_alone(tmp_path):
    src = _heavy_pdf(tmp_path, pages=3)
    out = tmp_path / "p"
    out.mkdir()
    parts, too_big = pdf_ops.split_by_size(src, 20_000, out, "x")
    assert len(parts) == 3 and too_big == 3
    assert [fitz.open(p).page_count for p in parts] == [1, 1, 1]
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.split_by_size(src, 0, out, "x")


def test_split_by_size_does_not_carry_pictures_of_other_pages(tmp_path):
    # One list of pictures shared by all pages, as some scanners write it.
    src = _heavy_pdf(tmp_path, pages=4)
    shared = tmp_path / "shared.pdf"
    with pikepdf.Pdf.open(src) as pdf:
        merged = pikepdf.Dictionary()
        for n, page in enumerate(pdf.pages):
            page.contents_coalesce()
            for name, obj in page.Resources.XObject.items():
                new_name = f"/P{n}{name[1:]}"
                merged[new_name] = obj
                data = page.Contents.read_bytes().replace(name.encode(), new_name.encode())
                page.Contents = pdf.make_stream(data)
        for page in pdf.pages:
            page.Resources.XObject = merged
        pdf.save(shared)
    one_page = Path(src).stat().st_size / 4
    out = tmp_path / "parts"
    out.mkdir()
    parts, too_big = pdf_ops.split_by_size(str(shared), int(one_page * 1.5), out, "s")
    assert too_big == 0 and len(parts) == 4
    assert all(p.stat().st_size < one_page * 1.5 for p in parts)


def test_api_split_by_size(api, tmp_path):
    src = _heavy_pdf(tmp_path, pages=6, name="voyage.pdf")
    original = Path(src).read_bytes()
    limit_mb = round(Path(src).stat().st_size / 6 * 2.5 / (1024 * 1024), 3)
    api._load_from_path(src)

    result = api.run_split_by_size(limit_mb)

    assert result["ok"], result
    assert len(result["output_paths"]) == 3 and result["too_big"] == 0
    assert result["message"].startswith(f"Made 3 files, each not bigger than {limit_mb:g} MB.")
    assert all(Path(p).stat().st_size <= limit_mb * 1024 * 1024 for p in result["output_paths"])
    assert [Path(p).name for p in result["output_paths"]] == ["voyage_part1.pdf", "voyage_part2.pdf", "voyage_part3.pdf"]
    # the open document is not changed by this, and neither is the user's file
    assert api.get_document_info()["page_count"] == 6 and Path(src).read_bytes() == original
    # a second run never replaces the first set
    second = api.run_split_by_size(limit_mb)
    assert [Path(p).name for p in second["output_paths"]][0] == "voyage (1)_part1.pdf"
    # limit below one page: said in the result
    tiny = api.run_split_by_size(0.1)
    assert tiny["ok"] and tiny["too_big"] == 6 and "one page alone is bigger" in tiny["message"]
    whole = api.run_split_by_size(500)
    assert whole["message"].startswith("The whole PDF is not bigger than 500 MB. Made 1 file.")


@pytest.mark.parametrize("value", [0, -3, "ten", None, 99999])
def test_api_split_by_size_refuses_a_wrong_size(api, tmp_path, value):
    api._load_from_path(_file(tmp_path))
    assert api.run_split_by_size(value) == {"ok": False, "error": "Type the largest size of one part in MB, like 10."}
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_api_split_by_size_parts_of_a_protected_file_stay_protected_and_fit(api, tmp_path):
    plain = _heavy_pdf(tmp_path, pages=4)
    locked = tmp_path / "locked.pdf"
    pdf_ops.encrypt_pdf(plain, str(locked), "pw")
    api._load_from_path(str(locked))
    api.open_with_password("pw")
    limit_mb = round(Path(plain).stat().st_size / 4 * 2.5 / (1024 * 1024), 3)
    result = api.run_split_by_size(limit_mb)
    assert result["ok"] and len(result["output_paths"]) == 2
    for p in result["output_paths"]:
        assert Path(p).stat().st_size <= limit_mb * 1024 * 1024
        d = fitz.open(p)
        assert d.needs_pass and d.authenticate("pw")
        d.close()


# =================================================================================
# fronts and backs (alternate and mix)
# =================================================================================

def _labelled(folder, name, labels) -> str:
    doc = fitz.open()
    for label in labels:
        page = doc.new_page(width=200, height=200)
        page.insert_text((30, 60), label, fontsize=14)
    out = Path(folder) / name
    doc.save(out)
    doc.close()
    return str(out)


def _labels(path) -> list[str]:
    with fitz.open(path) as doc:
        return [page.get_text().strip() for page in doc]


def test_fronts_and_backs_are_mixed_page_by_page(tmp_path):
    fronts = _labelled(tmp_path, "fronts.pdf", ["F1", "F2", "F3"])
    backs = _labelled(tmp_path, "backs.pdf", ["B1", "B2", "B3"])
    out = tmp_path / "o.pdf"
    assert pdf_ops.interleave_pdfs(fronts, backs, str(out)) == 6
    assert _labels(out) == ["F1", "B1", "F2", "B2", "F3", "B3"]


def test_backs_scanned_last_page_first(tmp_path):
    fronts = _labelled(tmp_path, "fronts.pdf", ["F1", "F2", "F3"])
    backs = _labelled(tmp_path, "backs.pdf", ["B3", "B2", "B1"])
    out = tmp_path / "o.pdf"
    pdf_ops.interleave_pdfs(fronts, backs, str(out), reverse_back=True)
    assert _labels(out) == ["F1", "B1", "F2", "B2", "F3", "B3"]


def test_fronts_and_backs_of_unequal_length(tmp_path):
    fronts = _labelled(tmp_path, "fronts.pdf", ["F1", "F2", "F3"])
    backs = _labelled(tmp_path, "backs.pdf", ["B1"])
    out = tmp_path / "o.pdf"
    assert pdf_ops.interleave_pdfs(fronts, backs, str(out)) == 4
    assert _labels(out) == ["F1", "B1", "F2", "F3"]
    assert pdf_ops.interleave_pdfs(backs, fronts, str(out)) == 4
    assert _labels(out) == ["B1", "F1", "F2", "F3"]


def test_api_merge_fronts_and_backs(api, tmp_path):
    fronts = _labelled(tmp_path, "fronts.pdf", ["F1", "F2"])
    backs = _labelled(tmp_path, "backs.pdf", ["B2", "B1"])
    result = api.run_merge([fronts, backs], "alternate", True)
    assert result["ok"] and result["page_count"] == 4
    assert result["message"].startswith("Fronts and backs put together: 4 pages.")
    assert _labels(result["output_path"]) == ["F1", "B1", "F2", "B2"]
    assert _labels(fronts) == ["F1", "F2"] and _labels(backs) == ["B2", "B1"]
    # the old way still works and is the default
    assert _labels(api.run_merge([fronts, backs])["output_path"]) == ["F1", "F2", "B2", "B1"]


def test_api_merge_fronts_and_backs_needs_exactly_two_files(api, tmp_path):
    a = _labelled(tmp_path, "a.pdf", ["A"])
    for paths in ([a, a, a], ):
        answer = api.run_merge(paths, "alternate")
        assert answer == {"ok": False, "error": "Fronts and backs need two PDFs: the fronts first, then the backs."}
    assert api.run_merge([a, a], "shuffle")["ok"] is False
    locked = _locked(tmp_path)
    answer = api.run_merge([a, locked], "alternate")
    assert answer["ok"] is False and '"locked.pdf" has a password' in answer["error"]
    assert list(output_paths.get_output_dir().iterdir()) == []


# =================================================================================
# compress: black and white (grey)
# =================================================================================

def test_grey_compress_really_shrinks_a_colour_scan_and_makes_it_grey(tmp_path):
    src = _colour_scan_pdf(tmp_path, pages=2)
    colour_out, grey_out = tmp_path / "colour.pdf", tmp_path / "grey.pdf"
    colour = pdf_ops.compress_pdf(src, str(colour_out), preset="standard")
    grey = pdf_ops.compress_pdf(src, str(grey_out), preset="standard", grayscale=True)

    assert grey["compressed_size"] < grey["original_size"] * 0.75
    assert grey["compressed_size"] < colour["compressed_size"] * 0.8
    with fitz.open(grey_out) as doc:
        assert doc.page_count == 2
        for page in doc:
            pix = page.get_pixmap()
            assert all(_is_grey(pix.pixel(x, y)) for x in range(5, pix.width, 23) for y in range(5, pix.height, 23))
            # still a picture with something in it, not a blank page
            values = {pix.pixel(x, y)[0] // 32 for x in range(5, pix.width, 23) for y in range(5, pix.height, 23)}
            assert len(values) >= 4
    with pikepdf.Pdf.open(grey_out) as pdf:
        for page in pdf.pages:
            for image in page.get_images().values():
                assert image.ColorSpace == pikepdf.Name.DeviceGray
    with fitz.open(colour_out) as doc:
        pix = doc[0].get_pixmap()
        assert not all(_is_grey(pix.pixel(x, y)) for x in range(5, pix.width, 23) for y in range(5, pix.height, 23))


def test_grey_compress_small_and_see_through_pictures(tmp_path):
    doc = fitz.open()
    page = doc.new_page(width=300, height=300)
    small = io.BytesIO()
    Image.new("RGB", (40, 40), (220, 30, 30)).save(small, "PNG")            # an icon: under the size limit
    page.insert_image(fitz.Rect(20, 20, 60, 60), stream=small.getvalue())
    clear = Image.new("RGBA", (200, 200), (0, 0, 0, 0))                      # a logo with see-through parts
    for x in range(50, 150):
        for y in range(50, 150):
            clear.putpixel((x, y), (20, 160, 40, 255))
    buf = io.BytesIO()
    clear.save(buf, "PNG")
    page.draw_rect(fitz.Rect(100, 100, 300, 300), color=None, fill=(1, 1, 0.6))
    page.insert_image(fitz.Rect(100, 100, 300, 300), stream=buf.getvalue())
    page.insert_text((20, 90), "red words", fontsize=12, color=(1, 0, 0))
    src = tmp_path / "mixed.pdf"
    doc.save(src)
    doc.close()

    out = tmp_path / "grey.pdf"
    pdf_ops.compress_pdf(str(src), str(out), grayscale=True)

    with fitz.open(out) as result:
        pix = result[0].get_pixmap()
        icon = pix.pixel(40, 40)
        assert _is_grey(icon) and 60 < icon[0] < 130          # the red icon is grey now, same place
        logo = pix.pixel(200, 200)
        assert _is_grey(logo) and logo[0] < 160                # the green square is grey
        # the see-through part still shows the yellow page under it
        under = pix.pixel(115, 115)
        assert under[0] > 240 and under[2] < 200
        assert "red words" in result[0].get_text()


def test_grey_compress_leaves_a_grey_file_grey_and_readable(tmp_path, pdf_with_image):
    out1, out2 = tmp_path / "g1.pdf", tmp_path / "g2.pdf"
    pdf_ops.compress_pdf(pdf_with_image, str(out1), grayscale=True)
    second = pdf_ops.compress_pdf(str(out1), str(out2), grayscale=True)
    assert second["compressed_size"] <= second["original_size"] * 1.02
    with fitz.open(out2) as doc:
        pix = doc[0].get_pixmap()
        assert _is_grey(pix.pixel(300, 250))


def test_api_compress_grey(api, tmp_path):
    src = _colour_scan_pdf(tmp_path, pages=1, name="colour scan.pdf")
    original = Path(src).read_bytes()
    api._load_from_path(src)
    result = api.run_compress("standard", True)
    assert result["ok"] and result["compressed_size"] < result["original_size"] * 0.75
    assert Path(src).read_bytes() == original
    pix = api.doc[0].get_pixmap()
    assert all(_is_grey(pix.pixel(x, y)) for x in range(5, pix.width, 31) for y in range(5, pix.height, 31))
    # the plain call is as before
    api._load_from_path(src)
    assert api.run_compress("standard")["ok"]
    pix = api.doc[0].get_pixmap()
    assert not all(_is_grey(pix.pixel(x, y)) for x in range(5, pix.width, 31) for y in range(5, pix.height, 31))


def test_api_compress_grey_on_a_protected_file(api, tmp_path):
    plain = _colour_scan_pdf(tmp_path, pages=1)
    locked = tmp_path / "locked.pdf"
    pdf_ops.encrypt_pdf(plain, str(locked), "pw")
    api._load_from_path(str(locked))
    api.open_with_password("pw")
    result = api.run_compress("strong", True)
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("pw")
    assert _is_grey(saved[0].get_pixmap().pixel(200, 300))
    saved.close()


# =================================================================================
# export: text, pictures inside, TIFF
# =================================================================================

def test_extract_text_writes_every_page_under_its_number(tmp_path):
    src = _file(tmp_path, pages=3)
    out = tmp_path / "t.txt"
    counted = pdf_ops.extract_text(src, str(out))
    assert counted == {"pages": 3, "pages_with_text": 3, "characters": 18}
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert text == "--- Page 1 ---\r\nBody 1\r\n\r\n--- Page 2 ---\r\nBody 2\r\n\r\n--- Page 3 ---\r\nBody 3\r\n"


def test_extract_text_keeps_letters_of_other_alphabets(tmp_path):
    font = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf")
                 if Path(p).is_file()), None)
    if font is None:
        pytest.skip("no font with Cyrillic letters on this computer")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Судовая роль", fontname="F0", fontfile=font, fontsize=14)
    src = tmp_path / "ru.pdf"
    doc.save(src)
    doc.close()
    out = tmp_path / "ru.txt"
    pdf_ops.extract_text(str(src), str(out))
    # (some fonts store the space between the words as a no-break space)
    assert "Судовая роль" in out.read_text(encoding="utf-8-sig").replace("\xa0", " ")


def test_extract_text_from_a_scan_says_there_is_none(tmp_path):
    src = _colour_scan_pdf(tmp_path, pages=1)
    out = tmp_path / "t.txt"
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        pdf_ops.extract_text(src, str(out))
    assert str(e.value) == "No text was found in this PDF. It may be a scan: the pages are pictures of text."
    assert not out.exists()


def test_api_export_text(api, tmp_path):
    src = _file(tmp_path, "manual.pdf", pages=2)
    api._load_from_path(src)
    result = api.run_export_text()
    assert result["ok"], result
    out = Path(result["output_path"])
    assert out.name == "manual.txt" and "Body 2" in out.read_text(encoding="utf-8-sig")
    assert result["message"].startswith('Text of 2 pages saved. Saved as "manual.txt"')
    # the open document stays the PDF
    assert api.get_document_info()["name"] == "manual.pdf" and api.doc.page_count == 2
    assert api.open_result(result["output_path"], "folder")["ok"] in (True, False)  # known to the app
    assert result["output_path"] in api._produced
    # a second run never writes over the first text file: it gets a name of its own
    assert Path(api.run_export_text()["output_path"]).name == "manual (1).txt"
    assert out.exists()


def test_api_export_text_never_replaces_a_file_that_was_there(api, tmp_path):
    out_dir = output_paths.get_output_dir()
    (out_dir / "manual.txt").write_text("my own notes")
    api._load_from_path(_file(tmp_path, "manual.pdf", pages=1))
    result = api.run_export_text()
    assert Path(result["output_path"]).name == "manual (1).txt"
    assert (out_dir / "manual.txt").read_text() == "my own notes"


def test_api_export_text_some_pages_without_text_and_ask_mode(api, tmp_path):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "Only this page has words")
    doc.new_page()
    src = tmp_path / "half.pdf"
    doc.save(src)
    doc.close()
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(str(src))
    api._window = MagicMock()
    chosen = tmp_path / "picked" / "words"
    chosen.parent.mkdir()
    api._window.create_file_dialog.return_value = (str(chosen),)

    result = api.run_export_text()

    assert result["ok"] and Path(result["output_path"]) == chosen.with_name("words.txt")
    assert "1 page had no text" in result["message"]
    args, kwargs = api._window.create_file_dialog.call_args
    assert kwargs["save_filename"] == "half.txt" and kwargs["file_types"] == ("Text files (*.txt)",)


def test_api_export_text_of_a_scan_opens_no_dialog(api, tmp_path):
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(_colour_scan_pdf(tmp_path, pages=1))
    api._window = MagicMock()
    result = api.run_export_text()
    assert result["ok"] is False and "No text was found" in result["error"]
    api._window.create_file_dialog.assert_not_called()


def test_api_export_text_of_a_protected_file_says_the_text_has_no_password(api, tmp_path):
    api._load_from_path(_locked(tmp_path))
    api.open_with_password("s3cret")
    result = api.run_export_text()
    assert result["ok"] and "The text file has no password." in result["message"]
    assert "Body 1" in Path(result["output_path"]).read_text(encoding="utf-8-sig")


def _pictures_pdf(folder) -> str:
    doc = fitz.open()
    jpg = io.BytesIO()
    _noise_image((300, 200), seed=5).save(jpg, "JPEG", quality=90)
    page1 = doc.new_page()
    xref = page1.insert_image(fitz.Rect(50, 50, 350, 250), stream=jpg.getvalue())
    page1.insert_image(fitz.Rect(50, 300, 250, 400), stream=_png((200, 100), (0, 120, 0, 255), "RGBA"))
    page2 = doc.new_page()
    page2.insert_image(fitz.Rect(50, 50, 350, 250), xref=xref)           # the same picture again
    doc.new_page()                                                        # no picture
    out = Path(folder) / "album.pdf"
    doc.save(out)
    doc.close()
    return str(out), jpg.getvalue()


def test_extract_images_saves_each_stored_picture_once(tmp_path):
    src, jpg = _pictures_pdf(tmp_path)
    out = tmp_path / "pics"
    out.mkdir()
    files = pdf_ops.extract_images(src, [0, 1, 2], out, "album")
    assert [f.name for f in files] == ["album_page1_picture1.jpg", "album_page1_picture2.png"]
    # the JPEG comes out as it was stored, not compressed a second time
    assert files[0].read_bytes() == jpg
    with Image.open(files[1]) as img:
        assert img.size == (200, 100) and img.convert("RGB").getpixel((100, 50)) == (0, 120, 0)
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        pdf_ops.extract_images(src, [2], out, "album")
    assert str(e.value) == "No pictures were found inside these pages."


def test_extract_images_keeps_see_through_parts(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(50, 50, 350, 170), stream=_signature_png())
    src = tmp_path / "signed.pdf"
    doc.save(src)
    doc.close()
    files = pdf_ops.extract_images(str(src), [0], tmp_path, "signed")
    with Image.open(files[0]) as img:
        assert img.mode == "RGBA"
        assert img.getpixel((5, 5))[3] == 0 and img.getpixel((150, 55))[3] == 255


def test_api_export_embedded_images(api, tmp_path):
    src, _ = _pictures_pdf(tmp_path)
    api._load_from_path(src)
    result = api.run_export_embedded_images("")
    assert result["ok"] and len(result["output_paths"]) == 2
    assert Path(result["output_dir"]).name == "album pictures"
    assert result["message"].startswith("Saved 2 pictures from inside the PDF.")
    assert Path(api.run_export_embedded_images("1")["output_dir"]).name == "album pictures (1)"
    none = api.run_export_embedded_images("3")
    assert none == {"ok": False, "error": "No pictures were found inside these pages."}
    # the empty folder of the failed job is not left behind
    assert sorted(p.name for p in output_paths.get_output_dir().iterdir()) == ["album pictures", "album pictures (1)"]
    assert api.run_export_embedded_images("8")["ok"] is False


def test_export_pages_as_tiff(api, tmp_path):
    api._load_from_path(_file(tmp_path, "manual.pdf", pages=2, size=(300, 300)))
    result = api.run_export_images("tif", 150, "")
    assert result["ok"] and result["message"].startswith("Made 2 pictures (TIFF).")
    assert [Path(p).name for p in result["output_paths"]] == ["manual_page1.tif", "manual_page2.tif"]
    with Image.open(result["output_paths"][0]) as img:
        assert img.format == "TIFF" and img.size == (625, 625)
        assert round(img.info["dpi"][0]) == 150
        assert img.convert("RGB").getpixel((5, 5)) == (255, 255, 255)
    assert api.run_export_images("gif", 150, "") == {"ok": False, "error": "Choose PNG, JPG or TIFF."}


# =================================================================================
# sign: the saved pictures
# =================================================================================

def test_saved_signature_is_cut_to_its_ink_and_kept_see_through():
    mark = sign_store.add_mark("signature", _signature_png())
    assert (mark["width"], mark["height"]) == (220, 12) and mark["kind"] == "signature"
    with Image.open(io.BytesIO(sign_store.read_mark(mark["id"]))) as img:
        assert img.mode == "RGBA" and img.size == (220, 12) and img.getpixel((100, 6)) == (10, 20, 150, 255)
    assert [m["id"] for m in sign_store.list_marks()] == [mark["id"]]
    folder = license_mod.app_data_dir() / "signatures"
    assert sorted(p.name for p in folder.iterdir()) == sorted(["list.json", f"{mark['id']}.png"])


def test_white_paper_of_a_loaded_picture_becomes_see_through():
    mark = sign_store.add_mark("stamp", _scan_on_white(), clear_white=True)
    with Image.open(io.BytesIO(sign_store.read_mark(mark["id"]))) as img:
        # cut to the dark block (JPEG edges give or take a little)
        assert abs(img.width - 120) <= 6 and abs(img.height - 80) <= 6
        assert img.getpixel((img.width // 2, img.height // 2))[3] == 255
    kept = sign_store.add_mark("stamp", _scan_on_white(), clear_white=False)
    assert (kept["width"], kept["height"]) == (240, 160)


def test_white_to_clear_keeps_a_soft_edge():
    img = Image.new("RGB", (4, 1))
    img.putdata([(255, 255, 255), (240, 240, 240), (212, 212, 212), (20, 20, 20)])
    alphas = list(sign_store.white_to_clear(img).split()[3].tobytes())
    assert alphas[0] == 0 and alphas[1] == 0 and 0 < alphas[2] < 255 and alphas[3] == 255


@pytest.mark.parametrize("data", [b"", b"not a picture", _png((50, 50), (0, 0, 0, 0))])
def test_a_file_that_is_no_picture_or_is_empty_is_refused(data):
    with pytest.raises(sign_store.SignStoreError):
        sign_store.add_mark("signature", data)
    assert sign_store.list_marks() == []


def test_an_all_white_picture_is_empty_once_white_is_cleared():
    with pytest.raises(sign_store.SignStoreError) as e:
        sign_store.add_mark("signature", _png((80, 40), (255, 255, 255), "RGB"), clear_white=True)
    assert "nothing in this picture" in str(e.value)


def test_a_very_large_picture_is_made_smaller():
    big = Image.new("RGB", (3000, 1500), (10, 10, 10))
    buf = io.BytesIO()
    big.save(buf, "PNG")
    mark = sign_store.add_mark("stamp", buf.getvalue())
    assert (mark["width"], mark["height"]) == (1200, 600)


def test_delete_and_undo_put_the_mark_back_in_its_place():
    first = sign_store.add_mark("signature", _signature_png())
    second = sign_store.add_mark("stamp", _png())
    third = sign_store.add_mark("initials", _png((60, 40)))
    data = sign_store.read_mark(second["id"])

    removed = sign_store.delete_mark(second["id"])

    assert [m["id"] for m in sign_store.list_marks()] == [first["id"], third["id"]]
    assert not (license_mod.app_data_dir() / "signatures" / f"{second['id']}.png").exists()
    with pytest.raises(sign_store.SignStoreError):
        sign_store.read_mark(second["id"])

    sign_store.restore_mark(removed)

    assert [m["id"] for m in sign_store.list_marks()] == [first["id"], second["id"], third["id"]]
    assert sign_store.read_mark(second["id"]) == data
    with pytest.raises(sign_store.SignStoreError):
        sign_store.delete_mark("nosuchmark")


def test_a_damaged_list_or_a_missing_file_never_breaks_the_list():
    mark = sign_store.add_mark("signature", _signature_png())
    folder = license_mod.app_data_dir() / "signatures"
    (folder / "list.json").write_text(json.dumps(
        [{"id": mark["id"], "kind": "signature"}, {"id": "gone", "kind": "stamp"},
         {"id": "../../evil", "kind": "stamp"}, {"id": mark["id"], "kind": "sticker"}, "junk"]))
    assert [m["id"] for m in sign_store.list_marks()] == [mark["id"]]
    (folder / "list.json").write_text("{not json")
    assert sign_store.list_marks() == []
    with pytest.raises(sign_store.SignStoreError):
        sign_store.read_mark("../../activation")


def test_the_list_has_a_limit():
    for _ in range(sign_store.MAX_MARKS):
        sign_store.add_mark("stamp", _png((30, 30)))
    with pytest.raises(sign_store.SignStoreError) as e:
        sign_store.add_mark("stamp", _png((30, 30)))
    assert "Remove one first" in str(e.value)


# =================================================================================
# sign: Free and Pro, and writing into the page
# =================================================================================

def test_free_one_signature_only(api, trial_over):
    first = api.sign_add("signature", _b64(_signature_png()))
    assert first["ok"]
    second = api.sign_add("signature", _b64(_signature_png()))
    assert second["ok"] is False and second["pro_required"] is True
    assert second["error"] == "A second saved signature is part of Pro. The free trial on this computer has ended."
    for kind, start in (("stamp", "A saved stamp is part of Pro."), ("initials", "Saved initials are part of Pro.")):
        answer = api.sign_add(kind, _b64(_png()))
        assert answer["ok"] is False and answer["pro_required"] is True and answer["error"].startswith(start)
    listed = api.sign_list()
    assert listed["pro"] is False and [m["kind"] for m in listed["marks"]] == ["signature"]
    assert listed["marks"][0]["locked"] is False
    assert base64.b64decode(listed["marks"][0]["data"]).startswith(b"\x89PNG")
    assert api.sign_add("sticker", _b64(_png()))["ok"] is False


def test_pro_and_trial_may_save_more(api):
    assert api.sign_add("signature", _b64(_signature_png()))["ok"]
    assert api.sign_add("signature", _b64(_signature_png()))["ok"]
    assert api.sign_add("stamp", _b64(_scan_on_white()), True)["ok"]
    assert api.sign_add("initials", _b64(_png((60, 40))))["ok"]
    listed = api.sign_list()
    assert listed["pro"] is True
    assert [(m["kind"], m["locked"]) for m in listed["marks"]] == \
        [("signature", False), ("signature", False), ("stamp", False), ("initials", False)]
    assert api.sign_add("signature", "@@@")["ok"] is False
    assert api.sign_add("signature", _b64(b"junk"))["ok"] is False


def test_after_the_trial_only_the_first_signature_can_be_placed(api, tmp_path, monkeypatch):
    sig1 = api.sign_add("signature", _b64(_signature_png()))["id"]
    sig2 = api.sign_add("signature", _b64(_signature_png()))["id"]
    stamp = api.sign_add("stamp", _b64(_png()))["id"]
    initials = api.sign_add("initials", _b64(_png((60, 40))))["id"]
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: False)
    api._load_from_path(_file(tmp_path))
    before = _snap(api.doc)

    listed = {m["id"]: m["locked"] for m in api.sign_list()["marks"]}
    assert listed == {sig1: False, sig2: True, stamp: True, initials: True}

    box = {"page": 0, "x0": 50, "y0": 300, "x1": 200, "y1": 340}
    for mark_id, start in ((sig2, "More than one saved signature is part of Pro."),
                           (stamp, "A saved stamp is part of Pro."), (initials, "Saved initials are part of Pro.")):
        answer = api.sign_apply([{"op": "mark", "id": sig1, **box}, {"op": "mark", "id": mark_id, **box}])
        assert answer["ok"] is False and answer["pro_required"] is True and answer["error"].startswith(start)
    assert _snap(api.doc) == before
    assert list(output_paths.get_output_dir().iterdir()) == []

    # the free part still works: one signature, a date and a typed text
    result = api.sign_apply([
        {"op": "mark", "id": sig1, **box},
        {"op": "text", "page": 0, "x": 50, "y": 350, "text": "07 Dec 2026", "font_size": 11, "color": "#000000"},
        {"op": "text", "page": 0, "x": 50, "y": 366, "text": "Master", "font_size": 11},
    ])
    assert result["ok"], result
    # the pictures that were saved in the trial are kept, only locked
    assert len(sign_store.list_marks()) == 4


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_sign_writes_the_signature_and_the_text_where_they_were_put(api, tmp_path, rotation):
    src = _file(tmp_path, "letter.pdf", pages=2, rotation=rotation)
    original = Path(src).read_bytes()
    mark_id = api.sign_add("signature", _b64(_signature_png()))["id"]
    api._load_from_path(src)
    shown = api.doc[1].rect
    x0, y0 = shown.width - 200, shown.height - 120

    result = api.sign_apply([
        {"op": "mark", "id": mark_id, "page": 1, "x0": x0, "y0": y0, "x1": x0 + 176, "y1": y0 + 24},
        {"op": "text", "page": 1, "x": x0, "y": y0 + 30, "text": "Capt. J. W. Munar", "font_size": 11,
         "color": "#000000"},
        {"op": "text", "page": 1, "x": x0, "y": y0 + 46, "text": "07 Dec 2026", "font_size": 11},
    ])

    assert result["ok"], result
    assert result["message"].startswith("Signed and saved.") and result["applied"] == 3
    assert Path(src).read_bytes() == original
    saved = fitz.open(result["output_path"])
    page = saved[1]
    assert len(page.get_images()) == 1 and len(saved[0].get_images()) == 0
    pix = page.get_pixmap()
    # the blue pen line is inside the box, and fills its whole width
    inside = [pix.pixel(int(x), int(y0 + 12)) for x in range(int(x0) + 4, int(x0) + 172, 8)]
    assert all(c[2] > 120 and c[0] < 60 for c in inside)
    assert pix.pixel(int(x0 - 6), int(y0 + 12)) == (255, 255, 255)
    assert pix.pixel(int(x0 + 88), int(y0 - 5)) == (255, 255, 255)
    name = _word_box(page, "Capt.")
    assert abs(name.x0 - x0) < 2 and y0 + 26 < name.y0 < y0 + 36 and name.width > name.height
    assert "07 Dec 2026" in page.get_text()
    saved.close()
    # the result is the open document
    assert api.get_document_info()["name"] == "letter.pdf" and len(api.doc[1].get_images()) == 1


def test_one_stamp_on_many_pages_is_stored_once(api, tmp_path):
    stamp = api.sign_add("stamp", _b64(_scan_on_white()), True)["id"]
    api._load_from_path(_file(tmp_path, pages=6))
    ops = [{"op": "mark", "id": stamp, "page": n, "x0": 150, "y0": 380, "x1": 270, "y1": 460} for n in range(6)]
    result = api.sign_apply(ops)
    assert result["ok"]
    saved = fitz.open(result["output_path"])
    assert len({img[0] for page in saved for img in page.get_images()}) == 1
    assert all(len(page.get_images()) == 1 for page in saved)
    # white paper of the stamp is see-through: the page shows beside the dark block
    assert saved[0].get_pixmap().pixel(210, 420)[0] < 80
    saved.close()


def test_sign_is_all_or_nothing(api, tmp_path):
    mark_id = api.sign_add("signature", _b64(_signature_png()))["id"]
    api._load_from_path(_file(tmp_path))
    before = _snap(api.doc)
    good = {"op": "mark", "id": mark_id, "page": 0, "x0": 50, "y0": 300, "x1": 200, "y1": 340}
    bad_ones = [
        {"op": "text", "page": 0, "x": 50, "y": 350, "text": "Капитан", "font_size": 11},     # letters the font lacks
        {"op": "mark", "id": mark_id, "page": 9, "x0": 1, "y0": 1, "x1": 50, "y1": 20},       # no such page
        {"op": "mark", "id": mark_id, "page": 0},                                             # no box
        {"op": "scribble", "page": 0},
        {"op": "mark", "id": mark_id, "page": 0, "x0": 5, "y0": 5, "x1": 5.2, "y1": 5.2},     # no size
    ]
    for bad in bad_ones:
        answer = api.sign_apply([good, bad])
        assert answer["ok"] is False and answer.get("error"), bad
        assert _snap(api.doc) == before
    missing = api.sign_apply([{"op": "mark", "id": "nosuchmark", "page": 0, "x0": 1, "y0": 1, "x1": 50, "y1": 20}])
    assert missing["error"] == "A saved picture on the page is not there any more. Take it off the page."
    assert api.sign_apply([])["error"] == "Put a signature, a date or a text on the page first."
    assert api.sign_apply(None)["ok"] is False
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_sign_a_protected_file_keeps_the_password(api, tmp_path):
    mark_id = api.sign_add("signature", _b64(_signature_png()))["id"]
    api._load_from_path(_locked(tmp_path))
    api.open_with_password("s3cret")
    result = api.sign_apply([{"op": "mark", "id": mark_id, "page": 0, "x0": 50, "y0": 300, "x1": 200, "y1": 340}])
    assert result["ok"] and "keeps the password" in result["message"]
    saved = fitz.open(result["output_path"])
    assert saved.needs_pass and saved.authenticate("s3cret") and len(saved[0].get_images()) == 1
    saved.close()


def test_sign_when_the_save_fails_nothing_is_lost(api, tmp_path, monkeypatch):
    mark_id = api.sign_add("signature", _b64(_signature_png()))["id"]
    api._load_from_path(_file(tmp_path))
    before = _snap(api.doc)

    def busy(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(api_module.os, "replace", busy)
    answer = api.sign_apply([{"op": "mark", "id": mark_id, "page": 0, "x0": 50, "y0": 300, "x1": 200, "y1": 340}])
    assert answer == {"ok": False, "error": api_module.FILE_BUSY_MESSAGE}
    assert _snap(api.doc) == before
    assert list(output_paths.get_output_dir().iterdir()) == []


def test_api_delete_and_undo_of_a_saved_signature(api):
    first = api.sign_add("signature", _b64(_signature_png()))["id"]
    second = api.sign_add("stamp", _b64(_png()))["id"]
    assert api.sign_list()["can_undo"] is False
    assert api.sign_delete(first)["ok"]
    listed = api.sign_list()
    assert [m["id"] for m in listed["marks"]] == [second] and listed["can_undo"] is True
    assert api.sign_undo_delete()["ok"]
    listed = api.sign_list()
    assert [m["id"] for m in listed["marks"]] == [first, second] and listed["can_undo"] is False
    assert api.sign_undo_delete() == {"ok": False, "error": "There is nothing to put back."}
    assert api.sign_delete("nosuchmark")["ok"] is False


def test_the_free_signature_is_the_oldest_one_left(api, trial_over, monkeypatch):
    # saved while Pro, then the trial ended: removing the first one frees the next
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: True)
    first = api.sign_add("signature", _b64(_signature_png()))["id"]
    second = api.sign_add("signature", _b64(_signature_png()))["id"]
    monkeypatch.setattr(license_mod, "pro_allowed", lambda now=None: False)
    assert {m["id"]: m["locked"] for m in api.sign_list()["marks"]} == {first: False, second: True}
    api.sign_delete(first)
    assert {m["id"]: m["locked"] for m in api.sign_list()["marks"]} == {second: False}


# =================================================================================
# every new tool: needs a document, never touches the user's file, one job at a time
# =================================================================================

@pytest.mark.parametrize("call", [
    lambda a: a.run_header_footer({"number_position": "top-left"}),
    lambda a: a.preview_header_footer({"number_position": "top-left"}, 0),
    lambda a: a.run_watermark({"text": "COPY"}),
    lambda a: a.preview_watermark({"text": "COPY"}, 0),
    lambda a: a.run_flatten(),
    lambda a: a.get_flatten_info(),
    lambda a: a.run_crop("auto", None, ""),
    lambda a: a.run_split_by_size(5),
    lambda a: a.run_split_in_half("left_right", ""),
    lambda a: a.run_compress("standard", True),
    lambda a: a.run_export_text(),
    lambda a: a.run_export_embedded_images(""),
    lambda a: a.sign_apply([{"op": "text", "page": 0, "x": 1, "y": 1, "text": "x"}]),
])
def test_new_tools_need_a_document(api, call):
    assert call(api) == NO_DOC


@pytest.mark.parametrize("call", [
    lambda a: a.run_header_footer({"number_position": "top-left"}),
    lambda a: a.run_watermark({"text": "COPY"}),
    lambda a: a.run_flatten(),
    lambda a: a.run_crop("auto", None, ""),
    lambda a: a.run_split_by_size(5),
    lambda a: a.run_split_in_half("left_right", ""),
    lambda a: a.run_export_text(),
    lambda a: a.run_export_embedded_images(""),
    lambda a: a.sign_apply([{"op": "text", "page": 0, "x": 1, "y": 1, "text": "x"}]),
])
def test_new_jobs_are_refused_while_another_job_runs(api, tmp_path, call):
    api._load_from_path(_file(tmp_path))
    assert api._lock.acquire(blocking=False)
    try:
        import threading
        answer = {}
        worker = threading.Thread(target=lambda: answer.update(call(api)))
        worker.start()
        worker.join(10)
        assert answer == {"ok": False, "busy": True, "error": api_module.BUSY_MESSAGE}
    finally:
        api._lock.release()


@pytest.mark.parametrize("call", [
    lambda a: a.run_header_footer({"number_position": "top-left"}),
    lambda a: a.run_watermark({"text": "COPY"}),
    lambda a: a.run_crop("box", [0.1, 0.1, 0.9, 0.9], ""),
    lambda a: a.run_split_in_half("top_bottom", ""),
    lambda a: a.run_compress("standard", True),
    lambda a: a.sign_apply([{"op": "text", "page": 0, "x": 40, "y": 200, "text": "Master"}]),
])
def test_new_tools_beside_the_source_never_replace_the_users_file(api, tmp_path, call):
    folder = tmp_path / "ship papers"
    folder.mkdir()
    src = _file(folder, "report.pdf", pages=2)
    original = Path(src).read_bytes()
    api.set_preferences({"output_mode": "beside_source"})
    api._load_from_path(src)
    result = call(api)
    assert result["ok"], result
    assert Path(src).read_bytes() == original
    assert Path(result["output_path"]) != Path(src) and Path(result["output_path"]).parent == folder
    assert not [p for p in folder.iterdir() if p.name.startswith("~")]


def test_a_cancelled_save_as_changes_nothing(api, tmp_path):
    api.set_preferences({"output_mode": "ask"})
    api._load_from_path(_file(tmp_path))
    before = _snap(api.doc)
    api._window = MagicMock()
    api._window.create_file_dialog.return_value = None
    for call in (lambda: api.run_header_footer({"number_position": "top-left"}),
                 lambda: api.run_watermark({"text": "COPY"}),
                 lambda: api.run_crop("box", [0.1, 0.1, 0.9, 0.9], ""),
                 lambda: api.run_split_in_half("left_right", ""),
                 lambda: api.run_split_by_size(5),
                 lambda: api.run_export_text(),
                 lambda: api.run_export_embedded_images("")):
        assert call() == {"ok": False, "cancelled": True}
    assert _snap(api.doc) == before


def test_pro_is_checked_in_python_for_every_pro_call_of_the_new_tools():
    import inspect
    source = inspect.getsource(Api)
    for name in ("run_watermark", "preview_watermark"):
        body = source.split(f"def {name}(")[1].split("\n    def ")[0]
        assert "_require_pro(" in body, name
    for name in ("sign_add", "sign_apply"):
        body = source.split(f"def {name}(")[1].split("\n    @")[0]
        assert "_require_pro(" in body, name
