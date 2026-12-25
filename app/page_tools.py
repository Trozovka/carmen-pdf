"""
The tools that put something on pages or change their box: signature
and stamp pictures, page numbers with header and footer, watermark,
flatten, crop, split in half. PyMuPDF, no GUI code.

Every function changes the given fitz.Document in place. The caller
(app/api.py) hands in a COPY of the open document and writes the file
only when the whole job worked, so a failure half way changes nothing.

Positions are PDF points on the page AS IT IS SHOWN (top-left origin, y
down). A page that is stored turned is handled here, not by the caller.
"""
import math
from io import BytesIO

import fitz
from PIL import Image

from app.edit_ops import unwritable_chars, unwritable_message
from app.pdf_ops import PdfOpsError, count_of, picture_without_details

FONT = "helv"
BOLD_FONT = "hebo"


def _to_page(page: fitz.Page, shape):
    moved = shape * page.derotation_matrix
    return moved.normalize() if isinstance(moved, fitz.Rect) else moved


def _check_writable(text: str) -> None:
    bad = unwritable_chars(text)
    if bad:
        raise PdfOpsError(unwritable_message(bad))


def _pages(doc: fitz.Document, pages) -> list[int]:
    if pages is None:
        return list(range(doc.page_count))
    wanted = []
    for index in pages:
        if index < 0 or index >= doc.page_count:
            raise PdfOpsError(f"Page {index + 1} is out of range. This PDF has {count_of(doc.page_count, 'page')}.")
        if index not in wanted:
            wanted.append(index)
    if not wanted:
        raise PdfOpsError("No pages were chosen.")
    return wanted


def place_picture(page: fitz.Page, x0: float, y0: float, x1: float, y1: float,
                  image_bytes: bytes | None = None, xref: int = 0) -> int:
    """Puts a picture into the box (page as shown), upright, stretched
    to the box. See-through parts of a PNG stay see-through. Returns the
    number of the picture inside the file; pass it as xref to put the
    same picture on another page without storing it twice."""
    box = fitz.Rect(x0, y0, x1, y1).normalize()
    if box.width < 1 or box.height < 1:
        raise PdfOpsError("The picture is too small to place.")
    try:
        if xref:
            return page.insert_image(_to_page(page, box), xref=xref, rotate=page.rotation, keep_proportion=False)
        image_bytes, turn = picture_without_details(image_bytes)
        return page.insert_image(_to_page(page, box), stream=image_bytes, rotate=(page.rotation + turn) % 360,
                                 keep_proportion=False)
    except PdfOpsError:
        raise
    except Exception as e:
        raise PdfOpsError("This picture could not be placed on the page.") from e


def _write(page: fitz.Page, x: float, baseline: float, text: str, size: float, fontname: str = FONT,
           color=(0, 0, 0), opacity: float = 1.0, angle: float = 0.0, pivot: fitz.Point | None = None) -> None:
    """One line of text starting at (x, baseline) on the page as shown.
    angle turns it counter-clockwise about pivot."""
    morph = None
    if angle and pivot is not None:
        morph = (_to_page(page, pivot), fitz.Matrix(angle))
    page.insert_text(_to_page(page, fitz.Point(x, baseline)), text, fontsize=size, fontname=fontname,
                     color=color, fill_opacity=opacity, rotate=page.rotation, morph=morph, overlay=True)


# --- page numbers, header and footer ---------------------------------------------

NUMBER_STYLES = {
    "n": "{n}",
    "page_n": "Page {n}",
    "n_of_total": "{n} of {total}",
    "page_n_of_total": "Page {n} of {total}",
    "n_slash_total": "{n} / {total}",
}
ALIGNS = ("left", "center", "right")
NUMBER_POSITIONS = tuple(f"{v}-{a}" for v in ("top", "bottom") for a in ALIGNS)
MIN_FONT_SIZE, MAX_FONT_SIZE = 6, 36
EDGE_MARGIN = 28.0  # points from the edge of the paper, about 1 cm


def number_text(style: str, n: int, total: int) -> str:
    if style not in NUMBER_STYLES:
        raise PdfOpsError("Unknown page number style.")
    return NUMBER_STYLES[style].format(n=n, total=total)


def add_header_footer(doc: fitz.Document, pages=None, number_position: str | None = None,
                      number_style: str = "n", start: int = 1,
                      header_text: str = "", header_align: str = "center",
                      footer_text: str = "", footer_align: str = "center",
                      font_size: float = 10, total: int | None = None) -> int:
    """Writes page numbers and/or a header and a footer line on the
    chosen pages (None = all). The first chosen page gets the number
    `start`; "of N" counts the chosen pages (or is `total`, when given).
    Returns how many pages were written on."""
    header_text = " ".join((header_text or "").split())
    footer_text = " ".join((footer_text or "").split())
    if number_position is not None and number_position not in NUMBER_POSITIONS:
        raise PdfOpsError("Unknown place for the page number.")
    if number_style not in NUMBER_STYLES:
        raise PdfOpsError("Unknown page number style.")
    if header_align not in ALIGNS or footer_align not in ALIGNS:
        raise PdfOpsError("Unknown place for the text.")
    if not number_position and not header_text and not footer_text:
        raise PdfOpsError("Choose page numbers or type a header or footer text first.")
    try:
        start = int(start)
        font_size = float(font_size)
    except (TypeError, ValueError):
        raise PdfOpsError("The start number and the letter size must be numbers.") from None
    if start < 0 or start > 999999:
        raise PdfOpsError("The start number must be 0 or more.")
    if not MIN_FONT_SIZE <= font_size <= MAX_FONT_SIZE:
        raise PdfOpsError(f"The letter size must be from {MIN_FONT_SIZE} to {MAX_FONT_SIZE}.")
    _check_writable(header_text + footer_text)

    wanted = _pages(doc, pages)
    if total is None:
        total = start + len(wanted) - 1
    for count, index in enumerate(wanted):
        page = doc[index]
        width, height = page.rect.width, page.rect.height
        slots: dict[tuple[str, str], list[str]] = {}
        if header_text:
            slots.setdefault(("top", header_align), []).append(header_text)
        if footer_text:
            slots.setdefault(("bottom", footer_align), []).append(footer_text)
        if number_position:
            where, align = number_position.split("-")
            slots.setdefault((where, align), []).append(number_text(number_style, start + count, total))
        for (where, align), parts in slots.items():
            line = "    ".join(parts)
            line_width = fitz.get_text_length(line, FONT, font_size)
            if align == "left":
                x = EDGE_MARGIN
            elif align == "right":
                x = width - EDGE_MARGIN - line_width
            else:
                x = (width - line_width) / 2
            baseline = EDGE_MARGIN + font_size * 0.75 if where == "top" else height - EDGE_MARGIN
            _write(page, max(2.0, x), baseline, line, font_size)
    return len(wanted)


# --- watermark -------------------------------------------------------------------------

WATERMARK_COLORS = {"grey": (0.45, 0.45, 0.45), "red": (0.80, 0.10, 0.10)}
WATERMARK_SIZES = ("small", "medium", "large")
_TEXT_SPAN = {"small": 0.35, "medium": 0.60, "large": 0.85}       # part of the line across the page
_TEXT_HEIGHT_CAP = {"small": 0.10, "medium": 0.17, "large": 0.26}  # part of the short side of the page
_PICTURE_SPAN = {"small": 0.30, "medium": 0.50, "large": 0.80}     # part of the page width
_MAX_WATERMARK_PIXELS = 1600


def _watermark_picture(image_bytes: bytes, opacity: float, angle: float) -> tuple[bytes, int, int]:
    """The picture made see-through and turned. (PNG bytes, width, height)."""
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img = img.convert("RGBA")
    except Exception as e:
        raise PdfOpsError("This picture could not be read.") from e
    if max(img.size) > _MAX_WATERMARK_PIXELS:
        scale = _MAX_WATERMARK_PIXELS / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    if opacity < 1:
        alpha = img.split()[3].point(lambda v: int(v * opacity))
        img.putalpha(alpha)
    if angle:
        img = img.rotate(angle, expand=True, resample=Image.BICUBIC)
    out = BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), img.width, img.height


def add_watermark(doc: fitz.Document, pages=None, text: str = "", image_bytes: bytes | None = None,
                  diagonal: bool = True, size: str = "medium", opacity: float = 0.3,
                  color: str = "grey") -> int:
    """A text or a picture across the middle of the chosen pages (None =
    all), on top of what is there, see-through. Returns the number of
    pages marked."""
    text = " ".join((text or "").split())
    if not text and not image_bytes:
        raise PdfOpsError("Type the watermark text or choose a picture first.")
    if size not in WATERMARK_SIZES:
        raise PdfOpsError("Unknown watermark size.")
    if color not in WATERMARK_COLORS:
        raise PdfOpsError("Unknown watermark colour.")
    try:
        opacity = float(opacity)
    except (TypeError, ValueError):
        raise PdfOpsError("The strength must be a number.") from None
    if not 0.05 <= opacity <= 1:
        raise PdfOpsError("The strength must be from 5 to 100 percent.")
    if not image_bytes:
        _check_writable(text)

    wanted = _pages(doc, pages)
    pictures: dict[int, tuple] = {}  # angle -> (number in the file, width px, height px, PNG bytes)
    for index in wanted:
        page = doc[index]
        width, height = page.rect.width, page.rect.height
        centre = fitz.Point(width / 2, height / 2)
        angle = math.degrees(math.atan2(height, width)) if diagonal else 0.0

        if image_bytes:
            key = round(angle)
            if key not in pictures:
                data, px_w, px_h = _watermark_picture(image_bytes, opacity, key)
                pictures[key] = (0, px_w, px_h, data)
            xref, px_w, px_h, data = pictures[key]
            # a turned picture needs a wider box to look the same size
            box_w = min(width * 0.95, width * _PICTURE_SPAN[size] * (1.3 if key else 1.0))
            box_h = box_w * px_h / px_w
            if box_h > height * 0.95:
                box_h = height * 0.95
                box_w = box_h * px_w / px_h
            xref = place_picture(page, centre.x - box_w / 2, centre.y - box_h / 2,
                                 centre.x + box_w / 2, centre.y + box_h / 2,
                                 image_bytes=None if xref else data, xref=xref)
            pictures[key] = (xref, px_w, px_h, data)
            continue

        across = math.hypot(width, height) if diagonal else width
        unit = fitz.get_text_length(text, BOLD_FONT, 1) or 1
        font_size = min(across * _TEXT_SPAN[size] / unit, min(width, height) * _TEXT_HEIGHT_CAP[size])
        font_size = max(6.0, font_size)
        line_width = unit * font_size
        _write(page, centre.x - line_width / 2, centre.y + font_size * 0.35, text, font_size, BOLD_FONT,
               WATERMARK_COLORS[color], opacity, angle, centre)
    return len(wanted)


# --- flatten ---------------------------------------------------------------------------

def count_fields_and_notes(doc: fitz.Document) -> tuple[int, int]:
    fields = notes = 0
    for page in doc:
        fields += len(list(page.widgets() or []))
        notes += len(list(page.annots() or []))
    return fields, notes


def flatten(doc: fitz.Document) -> dict:
    """Form fields and notes (highlights, pen marks, text notes, stamps)
    become part of the page: they look the same and cannot be changed
    any more. Links stay links. Returns {"fields": n, "notes": n}."""
    fields, notes = count_fields_and_notes(doc)
    if not fields and not notes:
        raise PdfOpsError("This PDF has no form fields and no notes or marks. There is nothing to flatten.")
    try:
        doc.bake(annots=True, widgets=True)
    except Exception as e:
        raise PdfOpsError("This PDF could not be flattened.") from e
    return {"fields": fields, "notes": notes}


# --- crop ---------------------------------------------------------------------------------

MIN_CROP_SIDE = 10.0  # points


def _set_shown_crop(page: fitz.Page, shown: fitz.Rect) -> None:
    """Makes `shown` (a box on the page as shown now) the visible page."""
    shown = fitz.Rect(shown).normalize() & page.rect
    if shown.is_empty or shown.width < MIN_CROP_SIDE or shown.height < MIN_CROP_SIDE:
        raise PdfOpsError("The crop box is too small.")
    current = page.cropbox
    box = _to_page(page, shown)
    box = fitz.Rect(box.x0 + current.x0, box.y0 + current.y0, box.x1 + current.x0, box.y1 + current.y0)
    box = box & page.mediabox
    page.set_cropbox(box)


def crop_pages(doc: fitz.Document, pages, box: list[float]) -> int:
    """box = [x0, y0, x1, y1] as parts (0 to 1) of the page as shown, so
    one box fits pages of different sizes. Nothing is deleted: what is
    outside the box is hidden. Returns the number of pages cropped."""
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        raise PdfOpsError("Draw the crop box on the page first.") from None
    x0, x1 = sorted((min(1.0, max(0.0, x0)), min(1.0, max(0.0, x1))))
    y0, y1 = sorted((min(1.0, max(0.0, y0)), min(1.0, max(0.0, y1))))
    if x1 - x0 < 0.02 or y1 - y0 < 0.02:
        raise PdfOpsError("Draw the crop box on the page first.")
    wanted = _pages(doc, pages)
    for index in wanted:
        page = doc[index]
        width, height = page.rect.width, page.rect.height
        _set_shown_crop(page, fitz.Rect(x0 * width, y0 * height, x1 * width, y1 * height))
    return len(wanted)


_WHITE_FROM = 245   # a pixel this light counts as paper
TRIM_PADDING = 8.0  # points left around what is on the page


def content_box(page: fitz.Page) -> fitz.Rect | None:
    """The box around everything that is not white on the page as shown,
    or None for an empty page."""
    pix = page.get_pixmap(colorspace=fitz.csGRAY, alpha=False)  # 72 dpi: one pixel is one point
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    found = img.point(lambda v: 255 if v < _WHITE_FROM else 0).getbbox()
    if not found:
        return None
    sx, sy = page.rect.width / pix.width, page.rect.height / pix.height
    return fitz.Rect(found[0] * sx, found[1] * sy, found[2] * sx, found[3] * sy)


def trim_margins(doc: fitz.Document, pages=None) -> dict:
    """Cuts the white edge off each chosen page, leaving a small rim.
    An empty page and a page with no white edge are left as they are.
    Returns {"changed": n, "unchanged": n}."""
    changed = unchanged = 0
    for index in _pages(doc, pages):
        page = doc[index]
        found = content_box(page)
        if found is None:
            unchanged += 1
            continue
        box = fitz.Rect(found.x0 - TRIM_PADDING, found.y0 - TRIM_PADDING,
                        found.x1 + TRIM_PADDING, found.y1 + TRIM_PADDING) & page.rect
        if (box.x0 < 1 and box.y0 < 1 and box.x1 > page.rect.width - 1 and box.y1 > page.rect.height - 1) \
                or box.width < MIN_CROP_SIDE or box.height < MIN_CROP_SIDE:
            unchanged += 1
            continue
        _set_shown_crop(page, box)
        changed += 1
    return {"changed": changed, "unchanged": unchanged}


# --- split in half ------------------------------------------------------------------------

HALF_DIRECTIONS = ("left_right", "top_bottom")


def _form_fields_list(doc: fitz.Document):
    """(object number, key) of the list of form fields, or None."""
    catalog = doc.pdf_catalog()
    kind, value = doc.xref_get_key(catalog, "AcroForm")
    if kind == "dict":  # the form written inside the catalog
        return (catalog, "AcroForm/Fields") if doc.xref_get_key(catalog, "AcroForm/Fields")[0] == "array" else None
    if kind != "xref":
        return None
    form = int(value.split()[0])
    kind, value = doc.xref_get_key(form, "Fields")
    if kind == "array":
        return form, "Fields"
    if kind == "xref":
        return int(value.split()[0]), None
    return None


def _form_boxes_to_one_half(doc: fitz.Document, first: fitz.Page, second: fitz.Page, second_box) -> None:
    """The copy of a page carries a copy of each form box, but the copy
    is not part of the form. Each box stays on the half that holds its
    middle and is a working field there; the other one goes."""
    originals = [w.xref for w in first.widgets() or []]
    copies = [w.xref for w in second.widgets() or []]
    if not originals:
        return
    fields = _form_fields_list(doc)
    for orig_xref, copy_xref in zip(originals, copies):
        orig = first.load_widget(orig_xref)
        middle = fitz.Point((orig.rect.x0 + orig.rect.x1) / 2, (orig.rect.y0 + orig.rect.y1) / 2)
        movable = fields is not None and doc.xref_get_key(copy_xref, "Parent")[0] == "null" \
            and doc.xref_get_key(orig_xref, "Parent")[0] == "null"
        if movable and (middle * first.rotation_matrix) in second_box:
            holder, key = fields
            listed = doc.xref_get_key(holder, key)[1] if key else doc.xref_object(holder, compressed=True)
            listed = listed.strip()[:-1] + f" {copy_xref} 0 R]"
            if key:
                doc.xref_set_key(holder, key, listed)
            else:
                doc.update_object(holder, listed)
            first.delete_widget(orig)
        else:
            second.delete_widget(second.load_widget(copy_xref))


def split_in_half(doc: fitz.Document, pages=None, direction: str = "left_right") -> int:
    """Each chosen page (None = all) becomes two pages: its left and
    right half, or its top and bottom half, as shown. For a scan with
    two pages on one sheet. Returns the new number of pages."""
    if direction not in HALF_DIRECTIONS:
        raise PdfOpsError("Choose left and right, or top and bottom.")
    for index in sorted(_pages(doc, pages), reverse=True):
        doc.fullcopy_page(index, index + 1 if index + 1 < doc.page_count else -1)
        first, second = doc[index], doc[index + 1]
        width, height = first.rect.width, first.rect.height
        if direction == "left_right":
            boxes = (fitz.Rect(0, 0, width / 2, height), fitz.Rect(width / 2, 0, width, height))
        else:
            boxes = (fitz.Rect(0, 0, width, height / 2), fitz.Rect(0, height / 2, width, height))
        if boxes[0].width < MIN_CROP_SIDE or boxes[0].height < MIN_CROP_SIDE:
            raise PdfOpsError(f"Page {index + 1} is too small to split.")
        _form_boxes_to_one_half(doc, first, second, boxes[1])
        _set_shown_crop(first, boxes[0])
        _set_shown_crop(second, boxes[1])
    return doc.page_count
