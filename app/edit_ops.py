"""
PyMuPDF-based Edit-mode operations: text, shapes, images, and (later
stages) redaction, annotations, forms, links, find & replace.

Every function mutates the given fitz.Document IN PLACE and returns
nothing -- the caller (app/api.py) holds one fitz.Document open for the
whole editing session and only flushes it to disk on Save/Export, so a
session of many small edits doesn't touch disk until the user is done.

Coordinates are PDF points, top-left origin, y down, of the page AS IT
IS SHOWN: a page that is stored turned (a scan with /Rotate 90) is
measured the way the user sees it. This matches HTML canvas / Fabric.js
coordinates directly, so the frontend only needs a single scale factor.
PyMuPDF itself works on the page as it is stored, so every function here
goes through _to_page() on the way in and _to_view() on the way out. For
a page that is not turned both do nothing.
"""
import re

import fitz

DEFAULT_FONT = "helv"

# The 3 base-14 PDF font families with full bold/italic coverage --
# PyMuPDF recognizes these short aliases without needing an embedded
# font file, so text stays editable/selectable in any PDF viewer.
_FONT_ALIASES = {
    ("Helvetica", False, False): "helv",
    ("Helvetica", True, False): "hebo",
    ("Helvetica", False, True): "heit",
    ("Helvetica", True, True): "hebi",
    ("Times", False, False): "tiro",
    ("Times", True, False): "tibo",
    ("Times", False, True): "tiit",
    ("Times", True, True): "tibi",
    ("Courier", False, False): "cour",
    ("Courier", True, False): "cobo",
    ("Courier", False, True): "coit",
    ("Courier", True, True): "cobi",
}


def resolve_font_name(family: str, bold: bool, italic: bool) -> str:
    return _FONT_ALIASES.get((family, bold, italic), DEFAULT_FONT)


class EditOpsError(Exception):
    """User-facing failure -- message is safe to show as-is."""


def unwritable_chars(text: str) -> list[str]:
    """Letters the built-in PDF fonts (Helvetica, Times, Courier) cannot
    write. They only cover basic Latin and Western European letters;
    anything else comes out as a dot or a question mark. Checked against
    PyMuPDF: 32-126 and 161-255 (without the soft hyphen) read back the
    same after insert_text."""
    bad: list[str] = []
    for ch in text:
        cp = ord(ch)
        if ch in "\n\r\t":
            continue
        if 32 <= cp <= 126 or (161 <= cp <= 255 and cp != 0xAD):
            continue
        if ch not in bad:
            bad.append(ch)
    return bad


def _refuse_unwritable(text: str) -> None:
    bad = unwritable_chars(text)
    if bad:
        sample = " ".join(bad[:8])
        raise EditOpsError(
            "The built-in font cannot write these letters: " + sample + " . "
            "Nothing was changed. Only Latin letters (English and Western European) can be written."
        )


def _get_page(doc: fitz.Document, page_index: int) -> fitz.Page:
    if page_index < 0 or page_index >= doc.page_count:
        raise EditOpsError(f"Page {page_index + 1} doesn't exist in this document.")
    return doc[page_index]


def _to_page(page: fitz.Page, shape):
    """A point, box or quad as shown on screen -> as PyMuPDF wants it."""
    moved = shape * page.derotation_matrix
    return moved.normalize() if isinstance(moved, fitz.Rect) else moved


def _to_view(page: fitz.Page, shape):
    """The other way: from the stored page to the page as shown."""
    moved = shape * page.rotation_matrix
    return moved.normalize() if isinstance(moved, fitz.Rect) else moved


def _box(page: fitz.Page, x0: float, y0: float, x1: float, y1: float) -> fitz.Rect:
    return _to_page(page, fitz.Rect(x0, y0, x1, y1))


# Where the page view (the Fabric drawing library) puts text inside a
# text box, as parts of the letter size: the first baseline below the
# top of the box and the step from one line to the next. The file is
# written with the same numbers, so the saved page looks like the page
# on screen. (Fabric: _fontSizeMult 1.13, _fontSizeFraction 0.222,
# lineHeight 1.16.)
FIRST_BASELINE = 1.13 * (1 - 0.222)
LINE_STEP = 1.13 * 1.16
EDGE_TOLERANCE = 1.0  # points


def _short(text: str, limit: int = 30) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[:limit].rstrip() + "..."


def add_text(
    doc: fitz.Document,
    page_index: int,
    x: float,
    y: float,
    text: str,
    font_size: float = 14,
    color: tuple[float, float, float] = (0, 0, 0),
    font_family: str = "Helvetica",
    bold: bool = False,
    italic: bool = False,
) -> None:
    """Writes text with its top-left corner at (x, y). font_size is in
    PDF points. The text is written line by line exactly as it is
    given: the page view has already wrapped it, and every line break
    in `text` is a line break in the file. Text that would go over an
    edge of the page is refused, so nothing is ever written where it
    cannot be seen."""
    if not text.strip():
        raise EditOpsError("Enter some text first.")
    _refuse_unwritable(text)
    page = _get_page(doc, page_index)
    fontname = resolve_font_name(font_family, bold, italic)
    font_size = float(font_size)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    baselines = [y + (FIRST_BASELINE + LINE_STEP * i) * font_size for i in range(len(lines))]
    widest = max(fitz.get_text_length(line.rstrip(), fontname, font_size) for line in lines)
    shown = page.rect  # the page as the user sees it
    if (x < -EDGE_TOLERANCE or y < -EDGE_TOLERANCE or x + widest > shown.width + EDGE_TOLERANCE
            or baselines[-1] > shown.height + EDGE_TOLERANCE):
        raise EditOpsError(
            f"The text \"{_short(text)}\" goes over the edge of the page. "
            "Move it, or make its box narrower so the lines break earlier."
        )
    for line, baseline in zip(lines, baselines):
        if not line.strip():
            continue
        page.insert_text(_to_page(page, fitz.Point(x, baseline)), line, fontsize=font_size, color=color,
                         fontname=fontname, rotate=page.rotation)


def add_rectangle(
    doc: fitz.Document,
    page_index: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    stroke: tuple[float, float, float] | None = (0, 0, 0),
    fill: tuple[float, float, float] | None = None,
    width: float = 1.5,
) -> None:
    page = _get_page(doc, page_index)
    page.draw_rect(_box(page, x0, y0, x1, y1), color=stroke, fill=fill, width=width)


def add_ellipse(
    doc: fitz.Document,
    page_index: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    stroke: tuple[float, float, float] | None = (0, 0, 0),
    fill: tuple[float, float, float] | None = None,
    width: float = 1.5,
) -> None:
    page = _get_page(doc, page_index)
    page.draw_oval(_box(page, x0, y0, x1, y1), color=stroke, fill=fill, width=width)


def redact_area(
    doc: fitz.Document,
    page_index: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    fill: tuple[float, float, float] = (1, 1, 1),
) -> None:
    """Permanently removes text/vector content within one precise box
    and covers it with a solid fill -- NOT just a visual overlay. Used
    internally by click-to-edit-existing-text, which already knows the
    exact bounding box to clear. The user-facing Eraser tool uses
    erase_stroke() below instead (freehand, not a single rectangle)."""
    page = _get_page(doc, page_index)
    page.add_redact_annot(_box(page, x0, y0, x1, y1), fill=fill)
    page.apply_redactions()


def erase_stroke(
    doc: fitz.Document,
    page_index: int,
    points: list[tuple[float, float]],
    brush_width: float = 12,
    fill: tuple[float, float, float] = (1, 1, 1),
) -> None:
    """MS-Paint-eraser-style redaction: permanently removes text/vector
    content along a dragged freehand path, not just one rectangle --
    NOT a visual overlay either. One small square redaction per point
    along the stroke (the frontend samples points densely enough on
    mousemove that the union approximates the actual brush path), then
    a single apply_redactions() pass. PyMuPDF's own defaults (used
    here) actually strip the underlying text and line art rather than
    merely drawing over them, and pixel-redact any image content, so
    erased content can't be recovered by copy-pasting or re-extracting
    text from the saved PDF."""
    if not points:
        raise EditOpsError("Drag to erase something first.")
    page = _get_page(doc, page_index)
    half = brush_width / 2
    for x, y in points:
        page.add_redact_annot(_box(page, x - half, y - half, x + half, y + half), fill=fill)
    page.apply_redactions()


def _int_color_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def get_text_spans(doc: fitz.Document, page_index: int) -> list[dict]:
    """Every existing text span on the page, with its bounding box,
    baseline origin, font size, and color -- the Edit tool's
    click-to-edit-existing-text feature uses this to know what's
    clickable and how to pre-fill a replacement that roughly matches
    the original (best-effort: PyMuPDF can't reproduce the exact
    original font, so this is a close visual match, not a perfect one)."""
    page = _get_page(doc, page_index)
    spans = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if not span["text"].strip():
                    continue
                spans.append({
                    "text": span["text"],
                    "bbox": list(_to_view(page, fitz.Rect(span["bbox"]))),
                    "origin": list(_to_view(page, fitz.Point(span["origin"]))),
                    "font_size": span["size"],
                    "color": _int_color_to_hex(span["color"]),
                })
    return spans


def add_highlight(
    doc: fitz.Document, page_index: int, x0: float, y0: float, x1: float, y1: float,
    color: tuple[float, float, float] = (1, 1, 0),
) -> None:
    page = _get_page(doc, page_index)
    annot = page.add_highlight_annot(quads=[_to_page(page, fitz.Rect(x0, y0, x1, y1).quad)])
    annot.set_colors(stroke=color)
    annot.update()


def add_strikeout(
    doc: fitz.Document, page_index: int, x0: float, y0: float, x1: float, y1: float,
    color: tuple[float, float, float] = (1, 0, 0),
) -> None:
    page = _get_page(doc, page_index)
    annot = page.add_strikeout_annot(quads=[_to_page(page, fitz.Rect(x0, y0, x1, y1).quad)])
    annot.set_colors(stroke=color)
    annot.update()


def add_freehand_drawing(
    doc: fitz.Document, page_index: int, strokes: list[list[tuple[float, float]]],
    color: tuple[float, float, float] = (0, 0, 0), width: float = 2,
) -> None:
    """strokes is a list of pen strokes, each a list of (x, y) points --
    matches a freehand drawing tool's natural output (one stroke per
    continuous mouse-down-to-mouse-up drag)."""
    if not strokes or not any(strokes):
        raise EditOpsError("Draw something first.")
    page = _get_page(doc, page_index)
    annot = page.add_ink_annot([[tuple(_to_page(page, fitz.Point(x, y))) for x, y in stroke] for stroke in strokes])
    annot.set_colors(stroke=color)
    annot.set_border(width=width)
    annot.update()


FORM_FIELD_TYPES = {
    "text": fitz.PDF_WIDGET_TYPE_TEXT,
    "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
    "radio": fitz.PDF_WIDGET_TYPE_RADIOBUTTON,
    "dropdown": fitz.PDF_WIDGET_TYPE_COMBOBOX,
}


def get_form_fields(doc: fitz.Document, page_index: int) -> list[dict]:
    page = _get_page(doc, page_index)
    fields = []
    for widget in page.widgets() or []:
        fields.append({
            "name": widget.field_name,
            "type": widget.field_type_string,
            "value": widget.field_value,
            "rect": list(_to_view(page, widget.rect)),
            "choices": widget.choice_values or [],
        })
    return fields


def fill_form_field(doc: fitz.Document, page_index: int, field_name: str, value) -> None:
    page = _get_page(doc, page_index)
    for widget in page.widgets() or []:
        if widget.field_name == field_name:
            widget.field_value = value
            widget.update()
            return
    raise EditOpsError(f'No form field named "{field_name}" on this page.')


def add_form_field(
    doc: fitz.Document,
    page_index: int,
    field_type: str,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    field_name: str,
    choices: list[str] | None = None,
) -> None:
    if field_type not in FORM_FIELD_TYPES:
        raise EditOpsError(f'Unknown form field type "{field_type}".')
    if not field_name.strip():
        raise EditOpsError("Give the form field a name.")

    page = _get_page(doc, page_index)
    widget = fitz.Widget()
    widget.field_name = field_name
    widget.field_type = FORM_FIELD_TYPES[field_type]
    widget.rect = _box(page, x0, y0, x1, y1)

    if field_type in ("checkbox", "radio"):
        widget.field_value = False
    elif field_type == "dropdown":
        widget.choice_values = choices or ["Option 1", "Option 2"]
        widget.field_value = widget.choice_values[0]
    elif field_type == "text":
        widget.field_value = ""

    try:
        page.add_widget(widget)
    except Exception as e:
        raise EditOpsError(f"Could not add this form field: {e}") from e


def _link_box(doc: fitz.Document, page: fitz.Page, link: dict) -> fitz.Rect:
    """The box of a link on the page as shown. On a turned page the box
    PyMuPDF reports for a link is not reliable, so it is worked out from
    the numbers stored in the file."""
    if not page.rotation:
        return fitz.Rect(link["from"])
    try:
        kind, value = doc.xref_get_key(link["xref"], "Rect")
        numbers = [float(n) for n in value.strip("[]").split()]
        if kind != "array" or len(numbers) != 4:
            raise ValueError(value)
    except Exception:
        return fitz.Rect(link["from"])
    stored = (fitz.Rect(numbers) * page.transformation_matrix).normalize()
    return _to_view(page, stored)


def get_links(doc: fitz.Document, page_index: int) -> list[dict]:
    page = _get_page(doc, page_index)
    links = []
    for link in page.get_links():
        if link["kind"] == fitz.LINK_URI:
            links.append({"kind": "url", "rect": list(_link_box(doc, page, link)), "target": link.get("uri", "")})
        elif link["kind"] == fitz.LINK_GOTO:
            links.append({"kind": "goto", "rect": list(_link_box(doc, page, link)), "target": link.get("page", 0)})
    return links


def add_link(
    doc: fitz.Document, page_index: int, x0: float, y0: float, x1: float, y1: float,
    kind: str, target,
) -> None:
    """kind is 'url' (target is a URL string) or 'goto' (target is a
    0-indexed destination page number)."""
    page = _get_page(doc, page_index)
    rect = _box(page, x0, y0, x1, y1)

    if kind == "url":
        if not str(target).strip():
            raise EditOpsError("Enter a URL for the link.")
        page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": str(target).strip()})
    elif kind == "goto":
        try:
            target_page = int(target)
        except (TypeError, ValueError):
            raise EditOpsError("Choose a valid page number to jump to.") from None
        if target_page < 0 or target_page >= doc.page_count:
            raise EditOpsError(f"Page {target_page + 1} doesn't exist in this document.")
        page.insert_link({"kind": fitz.LINK_GOTO, "from": rect, "page": target_page, "to": fitz.Point(0, 0)})
    else:
        raise EditOpsError(f'Unknown link type "{kind}".')


def delete_link_at(doc: fitz.Document, page_index: int, x0: float, y0: float, x1: float, y1: float) -> None:
    """Deletes the link whose box exactly matches the given rect -- used
    to remove/replace an existing link (get_links() supplies the exact
    rect back to the caller, so this is a reliable round-trip match)."""
    page = _get_page(doc, page_index)
    target_rect = fitz.Rect(x0, y0, x1, y1)
    for link in page.get_links():
        # not "==": on a turned page the box has been through two
        # conversions and may differ in the last decimals
        if max(abs(a - b) for a, b in zip(_link_box(doc, page, link), target_rect)) < 0.01:
            page.delete_link(link)
            return
    raise EditOpsError("Could not find that link to update.")


def add_image(
    doc: fitz.Document,
    page_index: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    image_bytes: bytes,
) -> None:
    page = _get_page(doc, page_index)
    try:
        page.insert_image(_box(page, x0, y0, x1, y1), stream=image_bytes, rotate=page.rotation,
                          keep_proportion=False)
    except Exception as e:
        raise EditOpsError(f"Could not place this image: {e}") from e


def _find_plan(doc: fitz.Document, search_term: str, replacement: str | None) -> list[tuple[int, dict, str, int]]:
    """Every span that holds the search term: (page index, span, new
    text, number of matches in the span). Changes nothing."""
    if not search_term.strip():
        raise EditOpsError("Enter a word or phrase to search for.")
    pattern = re.compile(re.escape(search_term), re.IGNORECASE)
    plan = []
    for page_index in range(doc.page_count):
        for span in get_text_spans(doc, page_index):
            found = len(pattern.findall(span["text"]))
            if not found:
                continue
            # A function as the replacement: the text is taken as typed.
            # A plain string would let "\\1" or "\\g<0>" be read as a
            # regular-expression group and fail or write the wrong text.
            new_text = span["text"] if replacement is None else pattern.sub(lambda _m: replacement, span["text"])
            plan.append((page_index, span, new_text, found))
    return plan


def _refuse_bad_plan(doc: fitz.Document, plan) -> None:
    """Before anything is changed: every new line must be writable and
    must stay on its page (a longer word makes the line longer)."""
    for page_index, span, new_text, _found in plan:
        _refuse_unwritable(new_text)
        page = doc[page_index]
        if page.rotation or not new_text.strip():
            continue
        end = span["origin"][0] + fitz.get_text_length(new_text, DEFAULT_FONT, span["font_size"])
        if end > page.rect.width + EDGE_TOLERANCE and end > span["bbox"][2] + EDGE_TOLERANCE:
            raise EditOpsError(
                f"With the new text the line \"{_short(new_text)}\" on page {page_index + 1} would go over "
                "the edge of the page. Nothing was changed."
            )


def count_matches(doc: fitz.Document, search_term: str) -> dict:
    """How many times the search term is in the document, and on how
    many pages. Changes nothing."""
    plan = _find_plan(doc, search_term, None)
    return {"matches": sum(p[3] for p in plan), "pages": len({p[0] for p in plan})}


def check_replace(doc: fitz.Document, search_term: str, replacement: str) -> dict:
    """Same as count_matches, and raises EditOpsError when the replace
    would damage text (letters the built-in font cannot write)."""
    plan = _find_plan(doc, search_term, replacement)
    _refuse_bad_plan(doc, plan)
    return {"matches": sum(p[3] for p in plan), "pages": len({p[0] for p in plan})}


def find_and_replace_all(doc: fitz.Document, search_term: str, replacement: str) -> int:
    """Replaces every occurrence of search_term (case-insensitive) with
    replacement across the whole document. A matching span is removed
    and written again in the built-in Helvetica font, in the span's own
    size and colour. Because the WHOLE span is written again, the check
    for letters the font cannot write covers the whole span and runs for
    every match before anything is changed: one bad span refuses the
    whole job. Returns how many spans were changed."""
    plan = _find_plan(doc, search_term, replacement)
    _refuse_bad_plan(doc, plan)

    for page_index, span, new_text, _found in plan:
        page = doc[page_index]
        x0, y0, x1, y1 = span["bbox"]
        page.add_redact_annot(fitz.Rect(x0, y0, x1, y1), fill=(1, 1, 1))
        page.apply_redactions()
        if new_text.strip():
            color = span["color"].lstrip("#")
            rgb = tuple(int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))
            page.insert_text(tuple(span["origin"]), new_text, fontsize=span["font_size"],
                              color=rgb, fontname=DEFAULT_FONT)

    return len(plan)
