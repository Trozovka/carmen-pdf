"""A page that is stored turned (a scan with /Rotate 90, 180 or 270) is
shown upright by every PDF reader and by the app. What the user draws or
covers on it must land where it was drawn."""
import io

import fitz
import pytest
from PIL import Image

from app import edit_ops

ROTATIONS = (0, 90, 180, 270)


def _turned_doc(rotation: int) -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page(width=300, height=500)
    page.insert_text((40, 60), "SECRET", fontsize=14)
    page.insert_text((40, 400), "KEEP", fontsize=14)
    page.set_rotation(rotation)
    data = doc.tobytes()
    doc.close()
    return fitz.open(stream=data, filetype="pdf")


def _shown_box_of(doc: fitz.Document, word: str) -> fitz.Rect:
    """Where the word is on the page as shown."""
    page = doc[0]
    return (page.search_for(word)[0] * page.rotation_matrix).normalize()


def _count(doc: fitz.Document, box, test) -> int:
    pix = doc[0].get_pixmap()
    box = fitz.Rect(box)
    hits = 0
    for x in range(max(0, int(box.x0)), min(pix.width, int(box.x1))):
        for y in range(max(0, int(box.y0)), min(pix.height, int(box.y1))):
            if test(pix.pixel(x, y)):
                hits += 1
    return hits


def _dark(c):
    return sum(c) < 200


def _picture() -> bytes:
    """Left half red, right half blue, a green strip along the top."""
    img = Image.new("RGB", (80, 40), (255, 0, 0))
    for x in range(40, 80):
        for y in range(40):
            img.putpixel((x, y), (0, 0, 255))
    for x in range(80):
        for y in range(10):
            img.putpixel((x, y), (0, 255, 0))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_helper_finds_the_word_where_it_is_shown(rotation):
    doc = _turned_doc(rotation)
    assert _count(doc, _shown_box_of(doc, "SECRET"), _dark) > 50


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_redaction_removes_the_text_under_the_box_that_was_drawn(rotation):
    doc = _turned_doc(rotation)
    box = _shown_box_of(doc, "SECRET")
    edit_ops.redact_area(doc, 0, box.x0 - 2, box.y0 - 2, box.x1 + 2, box.y1 + 2, (0, 0, 0))
    text = doc[0].get_text()
    assert "SECRET" not in text and "KEEP" in text
    inner = fitz.Rect(box.x0 + 1, box.y0 + 1, box.x1 - 1, box.y1 - 1)
    assert _count(doc, inner, lambda c: c == (0, 0, 0)) == int(inner.width + 0.999) * int(inner.height + 0.999) \
        or _count(doc, inner, lambda c: c != (0, 0, 0)) == 0


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_eraser_removes_the_text_under_the_stroke(rotation):
    doc = _turned_doc(rotation)
    box = _shown_box_of(doc, "SECRET")
    mid_y = (box.y0 + box.y1) / 2
    points = [(x, mid_y) for x in range(int(box.x0), int(box.x1) + 1, 4)]
    if box.height > box.width:  # the word runs down the shown page
        mid_x = (box.x0 + box.x1) / 2
        points = [(mid_x, y) for y in range(int(box.y0), int(box.y1) + 1, 4)]
    edit_ops.erase_stroke(doc, 0, points, 24)
    assert "SECRET" not in doc[0].get_text() and "KEEP" in doc[0].get_text()


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_text_is_written_upright_where_it_was_typed(rotation):
    doc = _turned_doc(rotation)
    shown = doc[0].rect
    x, y = shown.width - 110, shown.height - 40
    edit_ops.add_text(doc, 0, x, y, "HHHHHH", 20)
    # the letters are in the box under the click, running to the right
    assert _count(doc, (x, y, x + 90, y + 24), _dark) > 300
    spans = [s for s in edit_ops.get_text_spans(doc, 0) if s["text"] == "HHHHHH"]
    assert len(spans) == 1
    bbox = fitz.Rect(spans[0]["bbox"])
    assert bbox.width > bbox.height
    assert abs(bbox.x0 - x) < 3 and y - 6 < bbox.y0 < y + 12


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_spans_are_reported_where_they_are_shown(rotation):
    doc = _turned_doc(rotation)
    span = next(s for s in edit_ops.get_text_spans(doc, 0) if s["text"] == "SECRET")
    assert _count(doc, span["bbox"], _dark) > 50


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_shapes_land_where_they_were_drawn(rotation):
    doc = _turned_doc(rotation)
    shown = doc[0].rect
    box = (shown.width - 120, 20, shown.width - 40, 60)
    edit_ops.add_rectangle(doc, 0, *box, stroke=None, fill=(1, 0, 0))
    assert _count(doc, (box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), lambda c: c == (255, 0, 0)) == 78 * 38
    oval = (20, shown.height - 70, 120, shown.height - 20)
    edit_ops.add_ellipse(doc, 0, *oval, stroke=None, fill=(0, 0, 1))
    assert doc[0].get_pixmap().pixel(70, int(shown.height - 45)) == (0, 0, 255)


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_a_picture_is_placed_the_right_way_up(rotation):
    doc = _turned_doc(rotation)
    shown = doc[0].rect
    x0, y0 = shown.width - 180, shown.height / 2
    edit_ops.add_image(doc, 0, x0, y0, x0 + 160, y0 + 80, _picture())
    pix = doc[0].get_pixmap()
    red, blue, green = pix.pixel(int(x0 + 40), int(y0 + 60)), pix.pixel(int(x0 + 120), int(y0 + 60)), \
        pix.pixel(int(x0 + 80), int(y0 + 8))
    assert red[0] > 200 and red[2] < 60
    assert blue[2] > 200 and blue[0] < 60
    assert green[1] > 200 and green[0] < 60


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_highlight_strikeout_and_pen_land_on_the_word(rotation):
    for add in (edit_ops.add_highlight, edit_ops.add_strikeout):
        doc = _turned_doc(rotation)
        box = _shown_box_of(doc, "SECRET")
        add(doc, 0, box.x0, box.y0, box.x1, box.y1)
        page = doc[0]
        annot_box = (list(page.annots())[0].rect * page.rotation_matrix).normalize()
        # the mark covers the word and not much more (its ends are rounded)
        assert annot_box.x0 <= box.x0 + 2 and annot_box.y0 <= box.y0 + 2
        assert annot_box.x1 >= box.x1 - 2 and annot_box.y1 >= box.y1 - 2
        assert annot_box.width < box.width + 30 and annot_box.height < box.height + 30
    doc = _turned_doc(rotation)
    box = _shown_box_of(doc, "KEEP")
    edit_ops.add_freehand_drawing(doc, 0, [[(box.x0, box.y0), (box.x1, box.y1)]], (1, 0, 0), 3)
    mid = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
    assert _count(doc, (mid[0] - 3, mid[1] - 3, mid[0] + 3, mid[1] + 3), lambda c: c[0] > 200 and c[1] < 90) > 0


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_form_fields_and_links_round_trip_in_shown_coordinates(rotation):
    doc = _turned_doc(rotation)
    box = [30.0, 40.0, 150.0, 62.0]
    edit_ops.add_form_field(doc, 0, "text", *box, "ship_name")
    field = edit_ops.get_form_fields(doc, 0)[0]
    assert field["rect"] == pytest.approx(box, abs=0.01)

    edit_ops.add_link(doc, 0, *box, "url", "https://captainmunar.com")
    link = edit_ops.get_links(doc, 0)[0]
    assert link["rect"] == pytest.approx(box, abs=0.01)
    # the box that comes back is the one that deletes the link again
    edit_ops.delete_link_at(doc, 0, *link["rect"])
    assert edit_ops.get_links(doc, 0) == []
