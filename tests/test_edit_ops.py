from io import BytesIO

import fitz
import pytest
from PIL import Image

from app import edit_ops


@pytest.fixture
def doc():
    d = fitz.open()
    d.new_page(width=400, height=500)
    d.new_page(width=400, height=500)
    yield d
    d.close()


@pytest.fixture
def png_bytes():
    img = Image.new("RGB", (40, 40), (255, 0, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_add_text_appears_in_extracted_text(doc):
    edit_ops.add_text(doc, 0, 50, 50, "Hello World")
    assert "Hello World" in doc[0].get_text()


def test_resolve_font_name_covers_all_family_style_combinations():
    assert edit_ops.resolve_font_name("Helvetica", False, False) == "helv"
    assert edit_ops.resolve_font_name("Helvetica", True, False) == "hebo"
    assert edit_ops.resolve_font_name("Helvetica", False, True) == "heit"
    assert edit_ops.resolve_font_name("Helvetica", True, True) == "hebi"
    assert edit_ops.resolve_font_name("Times", True, True) == "tibi"
    assert edit_ops.resolve_font_name("Courier", True, True) == "cobi"


def test_resolve_font_name_unknown_family_falls_back_to_default():
    assert edit_ops.resolve_font_name("Comic Sans", False, False) == edit_ops.DEFAULT_FONT


def test_add_text_bold_italic_produce_distinct_fonts(doc):
    edit_ops.add_text(doc, 0, 10, 10, "Plain", font_family="Helvetica", bold=False, italic=False)
    edit_ops.add_text(doc, 0, 10, 40, "Bold", font_family="Helvetica", bold=True, italic=False)
    edit_ops.add_text(doc, 0, 10, 70, "Italic", font_family="Times", bold=False, italic=True)
    edit_ops.add_text(doc, 0, 10, 100, "BoldItalic", font_family="Courier", bold=True, italic=True)

    fonts_by_text = {}
    for block in doc[0].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                fonts_by_text[span["text"]] = span["font"]

    assert fonts_by_text["Plain"] == "Helvetica"
    assert fonts_by_text["Bold"] == "Helvetica-Bold"
    assert fonts_by_text["Italic"] == "Times-Italic"
    assert fonts_by_text["BoldItalic"] == "Courier-BoldOblique"


def test_add_text_targets_correct_page(doc):
    edit_ops.add_text(doc, 1, 50, 50, "Second page only")
    assert "Second page only" not in doc[0].get_text()
    assert "Second page only" in doc[1].get_text()


def test_add_text_rejects_empty_string(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_text(doc, 0, 0, 0, "   ")


def test_add_text_rejects_out_of_range_page(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_text(doc, 99, 0, 0, "hi")


def test_add_rectangle_draws_without_error(doc):
    edit_ops.add_rectangle(doc, 0, 10, 10, 100, 100)
    # a shape is drawn as page content -- extracting the page as an
    # image and checking it's non-blank is a reasonable smoke check
    pix = doc[0].get_pixmap()
    assert pix.samples != bytes([255, 255, 255]) * (pix.width * pix.height)


def test_add_ellipse_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_ellipse(doc, 99, 0, 0, 10, 10)


def test_add_image_places_image_on_correct_page(doc, png_bytes):
    edit_ops.add_image(doc, 1, 10, 10, 60, 60, png_bytes)
    assert len(doc[1].get_images()) == 1
    assert len(doc[0].get_images()) == 0


def test_add_image_invalid_bytes_raises_clear_error(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_image(doc, 0, 10, 10, 60, 60, b"not an image")


def test_add_image_out_of_range_page_raises(doc, png_bytes):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_image(doc, 99, 0, 0, 10, 10, png_bytes)


def test_redact_area_actually_removes_underlying_text(doc):
    doc[0].insert_text((50, 100), "SECRET INFO 12345", fontsize=20)
    doc[0].insert_text((50, 200), "This text stays", fontsize=14)
    rect = doc[0].search_for("SECRET INFO 12345")[0]

    edit_ops.redact_area(doc, 0, rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2)

    text = doc[0].get_text()
    assert "SECRET" not in text
    assert "This text stays" in text


def test_redact_area_survives_save_reload_round_trip(doc):
    doc[0].insert_text((50, 100), "SECRET INFO 12345", fontsize=20)
    rect = doc[0].search_for("SECRET INFO 12345")[0]
    edit_ops.redact_area(doc, 0, rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2)

    reopened = fitz.open("pdf", doc.tobytes())
    assert "SECRET" not in reopened[0].get_text()


def test_redact_area_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.redact_area(doc, 99, 0, 0, 10, 10)


def test_erase_stroke_actually_removes_text_along_the_path(doc):
    doc[0].insert_text((50, 100), "SECRET INFO 12345", fontsize=20)
    doc[0].insert_text((50, 200), "This text stays", fontsize=14)
    points = [(50 + i * 4, 90) for i in range(60)]

    edit_ops.erase_stroke(doc, 0, points, brush_width=18)

    text = doc[0].get_text()
    assert "SECRET" not in text
    assert "This text stays" in text


def test_erase_stroke_survives_save_reload_round_trip(doc):
    doc[0].insert_text((50, 100), "SECRET INFO 12345", fontsize=20)
    points = [(50 + i * 4, 90) for i in range(60)]
    edit_ops.erase_stroke(doc, 0, points, brush_width=18)

    reopened = fitz.open("pdf", doc.tobytes())
    assert "SECRET" not in reopened[0].get_text()


def test_erase_stroke_only_affects_targeted_page(doc):
    doc[0].insert_text((50, 100), "Page one secret", fontsize=14)
    doc[1].insert_text((50, 100), "Page one secret", fontsize=14)
    points = [(50 + i * 4, 90) for i in range(60)]

    edit_ops.erase_stroke(doc, 0, points, brush_width=18)

    assert "secret" not in doc[0].get_text()
    assert "secret" in doc[1].get_text()


def test_erase_stroke_only_removes_content_it_passes_over(doc):
    doc[0].insert_text((50, 100), "erase me", fontsize=14)
    doc[0].insert_text((250, 100), "not this", fontsize=14)
    points = [(50 + i * 2, 92) for i in range(30)]  # short stroke, stays near x=50-110

    edit_ops.erase_stroke(doc, 0, points, brush_width=14)

    text = doc[0].get_text()
    assert "erase" not in text
    assert "not this" in text


def test_erase_stroke_rejects_empty_points(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.erase_stroke(doc, 0, [])


def test_erase_stroke_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.erase_stroke(doc, 99, [(0, 0)])


def _annot_types(page):
    return [a.type[1] for a in page.annots()]


def test_add_highlight_creates_annotation(doc):
    edit_ops.add_highlight(doc, 0, 10, 10, 100, 30)
    assert "Highlight" in _annot_types(doc[0])


def test_add_highlight_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_highlight(doc, 99, 0, 0, 10, 10)


def test_add_strikeout_creates_annotation(doc):
    edit_ops.add_strikeout(doc, 0, 10, 10, 100, 30)
    assert "StrikeOut" in _annot_types(doc[0])


def test_add_strikeout_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_strikeout(doc, 99, 0, 0, 10, 10)


def test_add_freehand_drawing_creates_ink_annotation(doc):
    edit_ops.add_freehand_drawing(doc, 0, [[(10, 10), (20, 20), (30, 15)]])
    assert "Ink" in _annot_types(doc[0])


def test_add_freehand_drawing_survives_save_reload(doc):
    edit_ops.add_freehand_drawing(doc, 0, [[(10, 10), (20, 20), (30, 15)]], color=(0, 0, 1), width=4)
    reopened = fitz.open("pdf", doc.tobytes())
    assert "Ink" in _annot_types(reopened[0])


def test_add_freehand_drawing_rejects_empty_strokes(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_freehand_drawing(doc, 0, [])


def test_add_freehand_drawing_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_freehand_drawing(doc, 99, [[(0, 0), (1, 1)]])


def test_get_text_spans_returns_text_bbox_origin_and_color(doc):
    doc[0].insert_text((50, 100), "Hello editable text", fontsize=16, color=(1, 0, 0))

    spans = edit_ops.get_text_spans(doc, 0)

    assert len(spans) == 1
    span = spans[0]
    assert span["text"] == "Hello editable text"
    assert span["origin"] == [50.0, 100.0]
    assert span["color"] == "#ff0000"
    assert span["font_size"] == 16.0
    assert len(span["bbox"]) == 4


def test_get_text_spans_skips_whitespace_only_spans(doc):
    doc[0].insert_text((50, 100), "Real text", fontsize=12)
    spans = edit_ops.get_text_spans(doc, 0)
    assert all(s["text"].strip() for s in spans)


def test_get_text_spans_empty_page_returns_empty_list(doc):
    assert edit_ops.get_text_spans(doc, 0) == []


def test_get_text_spans_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.get_text_spans(doc, 99)


def test_add_form_field_text(doc):
    edit_ops.add_form_field(doc, 0, "text", 10, 10, 100, 30, "name_field")
    fields = edit_ops.get_form_fields(doc, 0)
    assert len(fields) == 1
    assert fields[0]["name"] == "name_field"
    assert fields[0]["type"] == "Text"


def test_add_form_field_checkbox(doc):
    edit_ops.add_form_field(doc, 0, "checkbox", 10, 10, 30, 30, "agree")
    fields = edit_ops.get_form_fields(doc, 0)
    assert fields[0]["type"] == "CheckBox"


def test_add_form_field_dropdown_with_choices(doc):
    edit_ops.add_form_field(doc, 0, "dropdown", 10, 10, 100, 30, "color", choices=["Red", "Green", "Blue"])
    fields = edit_ops.get_form_fields(doc, 0)
    assert fields[0]["type"] == "ComboBox"
    assert fields[0]["choices"] == ["Red", "Green", "Blue"]
    assert fields[0]["value"] == "Red"


def test_add_form_field_radio_group_shares_name(doc):
    edit_ops.add_form_field(doc, 0, "radio", 10, 10, 25, 25, "choice")
    edit_ops.add_form_field(doc, 0, "radio", 40, 10, 55, 25, "choice")
    fields = edit_ops.get_form_fields(doc, 0)
    assert len(fields) == 2
    assert all(f["name"] == "choice" for f in fields)


def test_add_form_field_rejects_unknown_type(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_form_field(doc, 0, "slider", 10, 10, 100, 30, "x")


def test_add_form_field_rejects_empty_name(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_form_field(doc, 0, "text", 10, 10, 100, 30, "   ")


def test_add_form_field_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_form_field(doc, 99, "text", 10, 10, 100, 30, "x")


def test_fill_form_field_updates_value(doc):
    edit_ops.add_form_field(doc, 0, "text", 10, 10, 100, 30, "name_field")
    edit_ops.fill_form_field(doc, 0, "name_field", "John Winsome Munar")
    fields = edit_ops.get_form_fields(doc, 0)
    assert fields[0]["value"] == "John Winsome Munar"


def test_fill_form_field_survives_save_reload(doc):
    edit_ops.add_form_field(doc, 0, "text", 10, 10, 100, 30, "name_field")
    edit_ops.fill_form_field(doc, 0, "name_field", "Persisted Value")
    reopened = fitz.open("pdf", doc.tobytes())
    fields = edit_ops.get_form_fields(reopened, 0)
    assert fields[0]["value"] == "Persisted Value"


def test_fill_form_field_unknown_name_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.fill_form_field(doc, 0, "does_not_exist", "value")


def test_get_form_fields_empty_page_returns_empty_list(doc):
    assert edit_ops.get_form_fields(doc, 0) == []


def test_add_link_url_and_get_links(doc):
    edit_ops.add_link(doc, 0, 50, 50, 200, 70, "url", "https://example.com")
    links = edit_ops.get_links(doc, 0)
    assert links == [{"kind": "url", "rect": [50.0, 50.0, 200.0, 70.0], "target": "https://example.com"}]


def test_add_link_goto_and_get_links(doc):
    edit_ops.add_link(doc, 0, 50, 100, 200, 120, "goto", 1)
    links = edit_ops.get_links(doc, 0)
    assert links == [{"kind": "goto", "rect": [50.0, 100.0, 200.0, 120.0], "target": 1}]


def test_add_link_survives_save_reload(doc):
    edit_ops.add_link(doc, 0, 50, 50, 200, 70, "url", "https://example.com")
    reopened = fitz.open("pdf", doc.tobytes())
    assert edit_ops.get_links(reopened, 0)[0]["target"] == "https://example.com"


def test_add_link_rejects_empty_url(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_link(doc, 0, 0, 0, 10, 10, "url", "   ")


def test_add_link_rejects_out_of_range_goto_page(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_link(doc, 0, 0, 0, 10, 10, "goto", 99)


def test_add_link_rejects_unknown_kind(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_link(doc, 0, 0, 0, 10, 10, "ftp", "x")


def test_add_link_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.add_link(doc, 99, 0, 0, 10, 10, "url", "https://example.com")


def test_delete_link_at_removes_matching_link(doc):
    edit_ops.add_link(doc, 0, 50, 50, 200, 70, "url", "https://example.com")
    edit_ops.delete_link_at(doc, 0, 50, 50, 200, 70)
    assert edit_ops.get_links(doc, 0) == []


def test_delete_link_at_no_match_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.delete_link_at(doc, 0, 0, 0, 10, 10)


def test_get_links_empty_page_returns_empty_list(doc):
    assert edit_ops.get_links(doc, 0) == []


def test_get_links_out_of_range_page_raises(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.get_links(doc, 99)


def test_find_and_replace_all_replaces_across_pages(doc):
    doc[0].insert_text((50, 100), "The quick Fox jumps", fontsize=14)
    doc[1].insert_text((50, 100), "Another fox appears", fontsize=12)

    changed = edit_ops.find_and_replace_all(doc, "fox", "dog")

    assert changed == 2
    assert "fox" not in doc[0].get_text().lower()
    assert "dog" in doc[0].get_text().lower()
    assert "dog" in doc[1].get_text().lower()


def test_find_and_replace_all_is_case_insensitive(doc):
    doc[0].insert_text((50, 100), "FOX Fox fox", fontsize=14)
    edit_ops.find_and_replace_all(doc, "fox", "dog")
    assert "fox" not in doc[0].get_text().lower()


def test_find_and_replace_all_preserves_unrelated_text_in_same_span(doc):
    doc[0].insert_text((50, 100), "prefix fox suffix", fontsize=14)
    edit_ops.find_and_replace_all(doc, "fox", "dog")
    text = doc[0].get_text()
    assert "prefix dog suffix" in text


def test_find_and_replace_all_no_matches_returns_zero(doc):
    doc[0].insert_text((50, 100), "nothing relevant here", fontsize=14)
    changed = edit_ops.find_and_replace_all(doc, "zzz_no_match", "y")
    assert changed == 0


def test_find_and_replace_all_survives_save_reload(doc):
    doc[0].insert_text((50, 100), "The fox runs", fontsize=14)
    edit_ops.find_and_replace_all(doc, "fox", "dog")
    reopened = fitz.open("pdf", doc.tobytes())
    assert "dog" in reopened[0].get_text().lower()


def test_find_and_replace_all_rejects_empty_search_term(doc):
    with pytest.raises(edit_ops.EditOpsError):
        edit_ops.find_and_replace_all(doc, "   ", "x")


def test_get_text_spans_separates_pages_correctly(doc):
    doc[0].insert_text((50, 100), "Page one text", fontsize=12)
    doc[1].insert_text((50, 100), "Page two text", fontsize=12)

    page0_spans = edit_ops.get_text_spans(doc, 0)
    page1_spans = edit_ops.get_text_spans(doc, 1)

    assert page0_spans[0]["text"] == "Page one text"
    assert page1_spans[0]["text"] == "Page two text"
