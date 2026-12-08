"""
Core PDF logic: page-range parsing plus merge/split/reorder/delete/
rotate/compress operations. No GUI code here so it can be unit-tested
directly against generated sample PDFs.

Page numbers everywhere in this module's PUBLIC inputs (page-range
specs) are 1-indexed, matching what a human would type. Internally,
page indices passed around as plain ints/lists are always 0-indexed
(matching pikepdf's own indexing) unless a docstring says otherwise.
"""
import hashlib
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import fitz
import pikepdf
from PIL import Image, ImageOps


class PdfOpsError(Exception):
    """User-facing failure: the message is safe to show as-is."""


def count_of(number: int, word: str) -> str:
    """"1 page", "2 pages": a number with its word, singular or plural."""
    return f"{number} {word}{'' if number == 1 else 's'}"


# --- clean-up when a file is written -------------------------------------
# A PDF made of pieces of other PDFs (Merge after Split, pages copied
# from several files) easily holds the same font or picture several
# times, and a part cut out of a PDF can carry pictures of pages that
# are not in it. Every tool that writes a file tidies up first, so each
# font and picture is stored once and nothing unused is written.

# Objects that must stay their own even when two of them read the same:
# two empty pages are two pages, two form fields are two fields.
_KEEP_APART_TYPES = ("/Page", "/Pages", "/Catalog", "/Annot", "/StructElem", "/StructTreeRoot", "/OCG",
                     "/Sig", "/XRef", "/ObjStm")
_KEEP_APART_KEYS = ("/Parent", "/Kids", "/P", "/Rect", "/FT", "/T")
_JOIN_ROUNDS = 6


def _joinable(obj: pikepdf.Object) -> bool:
    if isinstance(obj, pikepdf.Stream):
        return obj.stream_dict.get("/Type") not in _KEEP_APART_TYPES
    if isinstance(obj, pikepdf.Array):
        return True
    if isinstance(obj, pikepdf.Dictionary):
        if obj.get("/Type") in _KEEP_APART_TYPES:
            return False
        return not any(key in obj for key in _KEEP_APART_KEYS)
    return False


def join_same_streams(pdf: pikepdf.Pdf) -> int:
    """Stores fonts, pictures and other objects that are the same, byte
    for byte, only once. Two objects are the same when their own
    description is the same text (it points to the same other objects)
    and, for a font file or a picture, the data is the same. The work
    is done in rounds: once two colour profiles are joined, the two
    pictures that pointed to them read the same and are joined in the
    next round. The time grows with the size of the file, not with the
    square of the number of objects, so a long book takes well under a
    second. Pages, notes and form fields are never joined. Returns how
    many copies were removed."""
    gone: set[tuple[int, int]] = set()
    for _round in range(_JOIN_ROUNDS):
        first_of: dict[tuple, pikepdf.Object] = {}
        replace: dict[tuple[int, int], pikepdf.Object] = {}
        for obj in pdf.objects:
            try:
                if obj.objgen in gone or not _joinable(obj):
                    continue
                if isinstance(obj, pikepdf.Stream):
                    raw = obj.read_raw_bytes()
                    key = ("s", obj.stream_dict.unparse(), len(raw), hashlib.sha1(raw).digest())
                else:
                    key = ("o", obj.unparse(resolved=True))
            except Exception:
                continue
            first = first_of.setdefault(key, obj)
            if first is not obj and first.objgen != obj.objgen:
                replace[obj.objgen] = first
        if not replace:
            break

        def repoint(container, depth=0) -> None:
            if depth > 40:
                return
            if isinstance(container, pikepdf.Array):
                items = list(enumerate(container))
            else:
                items = list(container.items())
            for key, value in items:
                if not isinstance(value, pikepdf.Object):
                    continue
                if value.is_indirect:
                    if value.objgen in replace:
                        container[key] = replace[value.objgen]
                elif isinstance(value, (pikepdf.Dictionary, pikepdf.Array)):
                    repoint(value, depth + 1)

        for obj in pdf.objects:
            if obj.objgen in gone or obj.objgen in replace:
                continue
            if isinstance(obj, pikepdf.Stream):
                repoint(obj.stream_dict)
            elif isinstance(obj, (pikepdf.Dictionary, pikepdf.Array)):
                repoint(obj)
        repoint(pdf.trailer)
        gone.update(replace)
    return len(gone)


def save_tidy(pdf: pikepdf.Pdf, out_path, **save_options) -> None:
    """pikepdf's save with the clean-up: nothing unused, nothing twice."""
    pdf.remove_unreferenced_resources()
    join_same_streams(pdf)
    pdf.save(out_path, **save_options)


# MuPDF's own clean-up compares every object with every other one, so
# its time grows with the square of the number of objects (measured on
# this laptop: 0.1 s for 1 300 objects, 1 s for 3 600, 5.6 s for 7 100
# at level 4). The full level is used up to a size where it is not
# felt; above that a lighter level.
_FULL_CLEAN_UP_TO = 4000
_LIGHT_CLEAN_UP_TO = 8000


def fitz_save_options(doc: fitz.Document) -> dict:
    """Options for doc.save / doc.tobytes: unused objects left out,
    data packed, and objects that are the same stored once."""
    count = doc.xref_length()
    if count <= _FULL_CLEAN_UP_TO:
        level = 4
    elif count <= _LIGHT_CLEAN_UP_TO:
        level = 3
    else:
        level = 1
    return {"garbage": level, "deflate": True}


# --- page-range parsing -------------------------------------------------

def parse_page_groups(spec: str, page_count: int) -> list[list[int]]:
    """
    Parses a page-range spec like "1,3,5-8" into 0-indexed page groups,
    one group per top-level comma-separated segment (a lone page like
    "3" becomes a one-page group; a range like "5-8" becomes one group
    spanning those pages). Raises PdfOpsError with a message safe to
    show directly to the user on any invalid input.
    """
    spec = (spec or "").strip()
    if not spec:
        raise PdfOpsError('Enter at least one page number or range, e.g. "1,3,5-8".')

    groups: list[list[int]] = []
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue

        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2:
                raise PdfOpsError(f'Invalid range "{part}". Use the form "start-end", e.g. "5-8".')
            start_s, end_s = bounds[0].strip(), bounds[1].strip()
            if not start_s.isdigit() or not end_s.isdigit():
                raise PdfOpsError(f'Invalid range "{part}". Page numbers must be whole numbers.')
            start, end = int(start_s), int(end_s)
            if start < 1 or end < 1:
                raise PdfOpsError(f'Invalid range "{part}". Page numbers start at 1.')
            if start > end:
                raise PdfOpsError(f'Invalid range "{part}". The first page must not be after the last page.')
            if end > page_count:
                raise PdfOpsError(f'Page {end} is out of range. This PDF only has {count_of(page_count, "page")}.')
            groups.append(list(range(start - 1, end)))
        else:
            if not part.isdigit():
                raise PdfOpsError(f'Invalid page number "{part}". It must be a whole number.')
            page_num = int(part)
            if page_num < 1:
                raise PdfOpsError(f'Invalid page number "{part}". Page numbers start at 1.')
            if page_num > page_count:
                raise PdfOpsError(f'Page {page_num} is out of range. This PDF only has {count_of(page_count, "page")}.')
            groups.append([page_num - 1])

    if not groups:
        raise PdfOpsError('Enter at least one page number or range, e.g. "1,3,5-8".')

    return groups


def flatten_groups(groups: list[list[int]]) -> list[int]:
    flat: list[int] = []
    for group in groups:
        flat.extend(group)
    return flat


def parse_page_indices(spec: str, page_count: int) -> list[int]:
    """Convenience wrapper for callers that don't care about comma-group
    boundaries (Delete, Rotate) -- flattens to one combined list of
    0-indexed pages with duplicates removed, preserving first-seen order."""
    flat = flatten_groups(parse_page_groups(spec, page_count))
    seen: set[int] = set()
    ordered_unique: list[int] = []
    for idx in flat:
        if idx not in seen:
            seen.add(idx)
            ordered_unique.append(idx)
    return ordered_unique


# --- basic info ----------------------------------------------------------

def get_page_count(path: str) -> int:
    with pikepdf.Pdf.open(path) as pdf:
        return len(pdf.pages)


# --- merge -----------------------------------------------------------------

def merge_pdfs(paths: list[str], out_path: str, progress=None) -> int:
    """Combines PDFs in the given order into one file at out_path.
    Returns the total page count of the merged file. progress, when
    given, is called with a short text for each file."""
    if len(paths) < 2:
        raise PdfOpsError("Choose at least two PDFs to merge.")

    new_pdf = pikepdf.Pdf.new()
    for number, path in enumerate(paths, start=1):
        if progress:
            progress(f"File {number} of {len(paths)}")
        try:
            with pikepdf.Pdf.open(path) as src:
                new_pdf.pages.extend(src.pages)
        except pikepdf.PasswordError as e:
            raise PdfOpsError(
                f"\"{Path(path).name}\" has a password. Open it alone, use Remove password, then merge the result."
            ) from e
        except pikepdf.PdfError as e:
            raise PdfOpsError(f"Could not read \"{Path(path).name}\". The file may be damaged.") from e

    count = len(new_pdf.pages)
    save_tidy(new_pdf, out_path)
    return count


def interleave_pdfs(front_path: str, back_path: str, out_path: str, reverse_back: bool = False,
                    progress=None) -> int:
    """Alternate and mix: for a two-sided paper scanned in two runs, the
    fronts in one file and the backs in another. The result is front 1,
    back 1, front 2, back 2 and so on. reverse_back: the backs were
    scanned last page first (the pile was turned over). When one file
    has more pages, its extra pages come at the end. Returns the number
    of pages."""
    new_pdf = pikepdf.Pdf.new()
    opened = []
    try:
        for number, path in enumerate((front_path, back_path), start=1):
            if progress:
                progress(f"File {number} of 2")
            try:
                opened.append(pikepdf.Pdf.open(path))
            except pikepdf.PasswordError as e:
                raise PdfOpsError(
                    f"\"{Path(path).name}\" has a password. Open it alone, use Remove password, then merge the result."
                ) from e
            except pikepdf.PdfError as e:
                raise PdfOpsError(f"Could not read \"{Path(path).name}\". The file may be damaged.") from e
        fronts = list(opened[0].pages)
        backs = list(opened[1].pages)
        if reverse_back:
            backs.reverse()
        for i in range(max(len(fronts), len(backs))):
            if i < len(fronts):
                new_pdf.pages.append(fronts[i])
            if i < len(backs):
                new_pdf.pages.append(backs[i])
        count = len(new_pdf.pages)
        save_tidy(new_pdf, out_path)
        return count
    finally:
        for pdf in opened:
            pdf.close()


# --- split / extract ---------------------------------------------------

def extract_pages(path: str, page_indices: list[int], out_path: str) -> None:
    """Writes a single new PDF containing exactly the given 0-indexed
    pages, in the given order (order/repeats are respected as given)."""
    with pikepdf.Pdf.open(path) as src:
        new_pdf = pikepdf.Pdf.new()
        for idx in page_indices:
            new_pdf.pages.append(src.pages[idx])
        save_tidy(new_pdf, out_path)


def split_into_files(path: str, groups: list[list[int]], out_dir: Path, stem: str) -> list[Path]:
    """Writes one new PDF per group of 0-indexed pages. Returns the
    list of output paths, in group order."""
    results: list[Path] = []
    with pikepdf.Pdf.open(path) as src:
        for i, group in enumerate(groups, start=1):
            new_pdf = pikepdf.Pdf.new()
            for idx in group:
                new_pdf.pages.append(src.pages[idx])
            part_path = Path(out_dir) / f"{stem}_part{i}.pdf"
            save_tidy(new_pdf, part_path)
            results.append(part_path)
    return results


MIN_PART_MB, MAX_PART_MB = 0.1, 2000.0


def _part_bytes(src: pikepdf.Pdf, first: int, count: int) -> bytes:
    part = pikepdf.Pdf.new()
    for idx in range(first, first + count):
        part.pages.append(src.pages[idx])
    # A page may point to pictures of other pages through a shared
    # list. Without this a small part would carry all of them.
    part.remove_unreferenced_resources()
    out = BytesIO()
    part.save(out)
    return out.getvalue()


def split_by_size(path: str, max_bytes: int, out_dir: Path, stem: str, progress=None) -> tuple[list[Path], int]:
    """Cuts the PDF into parts, pages kept in order, each part as large
    as it can be without going over max_bytes (for an email limit). A
    single page that is over the limit on its own becomes a part of its
    own. Returns (files written, how many of them are over the limit)."""
    if max_bytes < 1:
        raise PdfOpsError("Type the largest size of one part first.")
    results: list[Path] = []
    too_big = 0
    with pikepdf.Pdf.open(path) as src:
        total = len(src.pages)
        first = 0
        while first < total:
            if progress:
                progress(f"Page {first + 1} of {total}")
            left = total - first
            # Find the largest count that fits: double it while it fits,
            # then search between the last two tries.
            best_count, best_data = 1, _part_bytes(src, first, 1)
            if len(best_data) <= max_bytes:
                low, high = 1, None
                step = 2
                while low < left:
                    trial = min(left, step)
                    data = _part_bytes(src, first, trial)
                    if len(data) <= max_bytes:
                        low, best_count, best_data = trial, trial, data
                        if trial == left:
                            break
                        step = trial * 2
                    else:
                        high = trial
                        break
                while high is not None and high - low > 1:
                    middle = (low + high) // 2
                    data = _part_bytes(src, first, middle)
                    if len(data) <= max_bytes:
                        low, best_count, best_data = middle, middle, data
                    else:
                        high = middle
            else:
                too_big += 1
            part_path = Path(out_dir) / f"{stem}_part{len(results) + 1}.pdf"
            part_path.write_bytes(best_data)
            results.append(part_path)
            first += best_count
    return results, too_big


# --- reorder -------------------------------------------------------------

def reorder_pages(path: str, new_order: list[int], out_path: str) -> None:
    """new_order is a permutation of every 0-indexed page in the source
    PDF, in the desired new order."""
    with pikepdf.Pdf.open(path) as src:
        if sorted(new_order) != list(range(len(src.pages))):
            raise PdfOpsError("The new page order must include every page exactly once.")
        new_pdf = pikepdf.Pdf.new()
        for idx in new_order:
            new_pdf.pages.append(src.pages[idx])
        save_tidy(new_pdf, out_path)


# --- delete --------------------------------------------------------------

def delete_pages(path: str, indices_to_delete: list[int], out_path: str) -> None:
    with pikepdf.Pdf.open(path) as pdf:
        to_delete = sorted(set(indices_to_delete), reverse=True)
        if len(to_delete) >= len(pdf.pages):
            raise PdfOpsError("Deleting these pages would leave the PDF empty.")
        for idx in to_delete:
            del pdf.pages[idx]
        save_tidy(pdf, out_path)


# --- rotate ----------------------------------------------------------------

VALID_ROTATIONS = (90, 180, 270)


def rotate_pages(path: str, indices: list[int] | None, degrees: int, out_path: str) -> None:
    """indices=None rotates every page. degrees must be 90, 180, or 270."""
    if degrees not in VALID_ROTATIONS:
        raise PdfOpsError("Rotation must be 90, 180, or 270 degrees.")

    with pikepdf.Pdf.open(path) as pdf:
        targets = range(len(pdf.pages)) if indices is None else indices
        for idx in targets:
            pdf.pages[idx].rotate(degrees, relative=True)
        save_tidy(pdf, out_path)


# --- compress --------------------------------------------------------------

@dataclass
class CompressionPreset:
    label: str
    jpeg_quality: int
    max_dimension: int


COMPRESSION_PRESETS: dict[str, CompressionPreset] = {
    "standard": CompressionPreset("Standard", jpeg_quality=70, max_dimension=1800),
    "strong": CompressionPreset("Strong (smaller, more quality loss)", jpeg_quality=45, max_dimension=1200),
}

_MIN_IMAGE_SIDE_TO_TOUCH = 100  # skip tiny icons/line art -- not worth the quality loss


def compress_pdf(path: str, out_path: str, preset: str = "standard", progress=None,
                 grayscale: bool = False) -> dict:
    """Recompresses embedded raster images and strips redundant PDF
    data. grayscale: the pictures (a colour scan is one picture for
    each page) are also turned grey, which makes a colour scan much
    smaller; text and lines that are drawn, not scanned, keep their
    colour. Returns a dict with original_size/compressed_size in bytes."""
    if preset not in COMPRESSION_PRESETS:
        raise PdfOpsError(f"Unknown compression preset \"{preset}\".")
    settings = COMPRESSION_PRESETS[preset]
    original_size = Path(path).stat().st_size

    with pikepdf.Pdf.open(path) as pdf:
        total = len(pdf.pages)
        done: set[tuple[int, int]] = set()  # a picture used on many pages is worked on once
        for number, page in enumerate(pdf.pages, start=1):
            if progress:
                progress(f"Page {number} of {total}")
            for _name, raw_image in page.get_images().items():
                if raw_image.is_indirect:
                    if raw_image.objgen in done:
                        continue
                    done.add(raw_image.objgen)
                if grayscale:
                    _try_make_image_grey(raw_image, settings)
                else:
                    _try_recompress_image(raw_image, settings)

        pdf.remove_unreferenced_resources()
        join_same_streams(pdf)
        pdf.save(
            out_path,
            compress_streams=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            recompress_flate=True,
        )

    compressed_size = Path(out_path).stat().st_size
    return {
        "original_size": original_size,
        "compressed_size": compressed_size,
        "saved_bytes": max(0, original_size - compressed_size),
    }


def _try_recompress_image(raw_image: pikepdf.Object, settings: CompressionPreset) -> None:
    # Stencil masks and images with a soft mask (transparency) are left
    # untouched -- re-encoding either as opaque JPEG would corrupt them.
    if raw_image.get("/ImageMask", False):
        return
    if "/SMask" in raw_image:
        return

    try:
        pdf_image = pikepdf.PdfImage(raw_image)
        pil_img = pdf_image.as_pil_image()
    except Exception:
        return  # unsupported filter/colorspace (e.g. CCITT, JBIG2) -- leave as-is

    if pil_img.width < _MIN_IMAGE_SIDE_TO_TOUCH or pil_img.height < _MIN_IMAGE_SIDE_TO_TOUCH:
        return

    if pil_img.mode not in ("RGB", "L"):
        pil_img = pil_img.convert("RGB")

    if max(pil_img.width, pil_img.height) > settings.max_dimension:
        scale = settings.max_dimension / max(pil_img.width, pil_img.height)
        new_size = (max(1, int(pil_img.width * scale)), max(1, int(pil_img.height * scale)))
        pil_img = pil_img.resize(new_size, Image.LANCZOS)

    buffer = BytesIO()
    pil_img.save(buffer, format="JPEG", quality=settings.jpeg_quality)
    new_bytes = buffer.getvalue()

    try:
        original_raw_size = len(raw_image.read_raw_bytes())
    except Exception:
        original_raw_size = None

    if original_raw_size is not None and len(new_bytes) >= original_raw_size:
        return  # not actually smaller -- leave the original alone

    raw_image.write(new_bytes, filter=pikepdf.Name.DCTDecode)
    raw_image.ColorSpace = pikepdf.Name.DeviceGray if pil_img.mode == "L" else pikepdf.Name.DeviceRGB
    raw_image.Width = pil_img.width
    raw_image.Height = pil_img.height
    raw_image.BitsPerComponent = 8


def _try_make_image_grey(raw_image: pikepdf.Object, settings: CompressionPreset) -> None:
    """Stores one picture again in grey. A picture that is grey or black
    and white already goes through the normal path. A picture with
    see-through parts keeps them (its mask is a separate object and is
    not touched)."""
    if raw_image.get("/ImageMask", False):
        return
    try:
        pil_img = pikepdf.PdfImage(raw_image).as_pil_image()
    except Exception:
        return  # a kind of picture that cannot be read here: left as it is
    if pil_img.mode in ("1", "L"):
        if "/SMask" not in raw_image:
            _try_recompress_image(raw_image, settings)
        return
    if pil_img.mode not in ("RGB", "RGBA"):
        pil_img = pil_img.convert("RGB")
    grey = pil_img.convert("L")

    small = min(grey.width, grey.height) < _MIN_IMAGE_SIDE_TO_TOUCH
    if not small and max(grey.width, grey.height) > settings.max_dimension:
        scale = settings.max_dimension / max(grey.width, grey.height)
        grey = grey.resize((max(1, int(grey.width * scale)), max(1, int(grey.height * scale))), Image.LANCZOS)

    # Small pictures (icons, line art) are kept exact; the others become
    # JPEG. Whichever of the two ways is smaller is used.
    exact = zlib.compress(grey.tobytes(), 9)
    choice = (exact, pikepdf.Name.FlateDecode)
    if not small:
        buffer = BytesIO()
        grey.save(buffer, format="JPEG", quality=settings.jpeg_quality)
        if len(buffer.getvalue()) < len(exact):
            choice = (buffer.getvalue(), pikepdf.Name.DCTDecode)

    raw_image.write(choice[0], filter=choice[1])
    raw_image.ColorSpace = pikepdf.Name.DeviceGray
    raw_image.Width = grey.width
    raw_image.Height = grey.height
    raw_image.BitsPerComponent = 8
    # Written for three colours; wrong for one.
    if "/Decode" in raw_image:
        del raw_image["/Decode"]
    if isinstance(raw_image.get("/Mask"), pikepdf.Array):
        del raw_image["/Mask"]


# --- password ----------------------------------------------------------------

MAX_PASSWORD_LENGTH = 127  # limit of the AES-256 PDF password, in UTF-8 bytes


def check_new_password(password: str) -> str:
    password = password or ""
    if not password:
        raise PdfOpsError("Type a password first.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_LENGTH:
        raise PdfOpsError("This password is too long.")
    return password


def encrypt_pdf(path: str, out_path: str, password: str) -> None:
    """Writes a copy that asks for `password` when it is opened
    (AES-256). The same password is set as the owner password; no
    permission flags are used, they do not protect anything."""
    password = check_new_password(password)
    with pikepdf.Pdf.open(path) as pdf:
        pdf.save(out_path, encryption=pikepdf.Encryption(user=password, owner=password, R=6))


# --- pictures to PDF ---------------------------------------------------------

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")
A4_PORTRAIT = (595.0, 842.0)
PAGE_SIZE_CHOICES = ("a4", "image")


def _picture_bytes(path: str) -> tuple[bytes, int, int, float]:
    """(bytes ready for the PDF, width px, height px, dots per inch).
    A plain JPEG goes in as it is, with no second compression. Other
    pictures are turned the right way up, put on white when they have
    see-through parts, and stored without loss."""
    try:
        with Image.open(path) as img:
            dpi = img.info.get("dpi", (96, 96))[0] or 96
            turned = ImageOps.exif_transpose(img)
            if img.format == "JPEG" and turned is img and img.mode in ("RGB", "L"):
                return Path(path).read_bytes(), img.width, img.height, float(dpi)
            img = turned
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                white = Image.new("RGB", rgba.size, (255, 255, 255))
                white.paste(rgba, mask=rgba.split()[3])
                img = white
            elif img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buffer = BytesIO()
            img.save(buffer, format="PNG")
            return buffer.getvalue(), img.width, img.height, float(dpi)
    except Exception as e:
        raise PdfOpsError(f"Could not read the picture \"{Path(path).name}\".") from e


def images_to_pdf(image_paths: list[str], out_path: str, page_size: str = "a4", progress=None) -> int:
    """One page per picture, in the given order. page_size "a4" fits
    each picture on an A4 page (upright or on its side, whichever suits
    the picture); "image" makes each page the size of its picture.
    Returns the number of pages."""
    if not image_paths:
        raise PdfOpsError("Choose at least one picture.")
    if page_size not in PAGE_SIZE_CHOICES:
        raise PdfOpsError("Unknown page size.")

    doc = fitz.open()
    try:
        for number, path in enumerate(image_paths, start=1):
            if progress:
                progress(f"Picture {number} of {len(image_paths)}")
            data, width_px, height_px, dpi = _picture_bytes(path)
            if page_size == "a4":
                page_w, page_h = A4_PORTRAIT if height_px >= width_px else (A4_PORTRAIT[1], A4_PORTRAIT[0])
                scale = min(page_w / width_px, page_h / height_px)
                w, h = width_px * scale, height_px * scale
                rect = fitz.Rect((page_w - w) / 2, (page_h - h) / 2, (page_w + w) / 2, (page_h + h) / 2)
            else:
                page_w = min(14400.0, max(72.0, width_px * 72.0 / dpi))
                page_h = page_w * height_px / width_px
                rect = fitz.Rect(0, 0, page_w, page_h)
            page = doc.new_page(width=page_w, height=page_h)
            try:
                page.insert_image(rect, stream=data)
            except Exception as e:
                raise PdfOpsError(f"Could not read the picture \"{Path(path).name}\".") from e
        doc.save(out_path, deflate=True)
        return doc.page_count
    finally:
        doc.close()


# --- pages to pictures ---------------------------------------------------------

EXPORT_FORMATS = {"png": "png", "jpg": "jpeg", "tif": "tiff"}
EXPORT_DPI_CHOICES = (72, 150, 300)
_MAX_EXPORT_PIXELS = 80_000_000  # a very large page is made at a lower dpi instead of failing


def export_page_images(path: str, page_indices: list[int], out_dir: Path, stem: str,
                       fmt: str = "png", dpi: int = 150, progress=None) -> list[Path]:
    """Writes one picture per page into out_dir (which must exist) as
    "<stem>_page<N>.<fmt>". Returns the files written, in page order."""
    if fmt not in EXPORT_FORMATS:
        raise PdfOpsError("Choose PNG, JPG or TIFF.")
    if dpi not in EXPORT_DPI_CHOICES:
        raise PdfOpsError("Choose 72, 150 or 300 dpi.")

    results: list[Path] = []
    doc = fitz.open(path)
    try:
        digits = len(str(doc.page_count))
        for number, idx in enumerate(page_indices, start=1):
            if progress:
                progress(f"Page {number} of {len(page_indices)}")
            page = doc[idx]
            use_dpi = dpi
            pixels = (page.rect.width * dpi / 72) * (page.rect.height * dpi / 72)
            if pixels > _MAX_EXPORT_PIXELS:
                use_dpi = max(36, int(dpi * (_MAX_EXPORT_PIXELS / pixels) ** 0.5))
            pix = page.get_pixmap(dpi=use_dpi, alpha=False)
            out = Path(out_dir) / f"{stem}_page{idx + 1:0{digits}d}.{fmt}"
            if fmt == "jpg":
                out.write_bytes(pix.tobytes("jpeg", jpg_quality=90))
            elif fmt == "tif":
                picture = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                picture.save(out, format="TIFF", compression="tiff_lzw", dpi=(use_dpi, use_dpi))
            else:
                out.write_bytes(pix.tobytes("png"))
            results.append(out)
    finally:
        doc.close()
    return results


# --- the text and the pictures inside the PDF ----------------------------------------------

def extract_text(path: str, out_path: str, progress=None) -> dict:
    """Writes all the text of the PDF into one .txt file (UTF-8), each
    page under a line with its number. Only text that is stored as text
    can be read: a scan is a picture and gives nothing (the app has no
    OCR). Returns {"pages": n, "pages_with_text": n, "characters": n}."""
    doc = fitz.open(path)
    try:
        parts: list[str] = []
        with_text = characters = 0
        for number, page in enumerate(doc, start=1):
            if progress:
                progress(f"Page {number} of {doc.page_count}")
            text = page.get_text().strip()
            if text:
                with_text += 1
                characters += len(text)
            parts.append(f"--- Page {number} ---\r\n" + text.replace("\r\n", "\n").replace("\n", "\r\n"))
        if not with_text:
            raise PdfOpsError("No text was found in this PDF. It may be a scan: the pages are pictures of text.")
        # utf-8-sig: Notepad on older Windows then shows every letter right
        Path(out_path).write_text("\r\n\r\n".join(parts) + "\r\n", encoding="utf-8-sig", newline="")
        return {"pages": doc.page_count, "pages_with_text": with_text, "characters": characters}
    finally:
        doc.close()


def extract_images(path: str, page_indices: list[int], out_dir: Path, stem: str, progress=None) -> list[Path]:
    """Saves the pictures that are stored inside the chosen pages, each
    one once, as they are stored (a JPEG stays the same JPEG; other
    kinds are saved as PNG). Returns the files written."""
    results: list[Path] = []
    seen: set[int] = set()
    doc = fitz.open(path)
    try:
        digits = len(str(doc.page_count))
        for number, idx in enumerate(page_indices, start=1):
            if progress:
                progress(f"Page {number} of {len(page_indices)}")
            count_on_page = 0
            for info in doc[idx].get_images(full=True):
                xref, smask = info[0], info[1]
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    stored = doc.extract_image(xref)
                    if stored and stored.get("ext") in ("jpeg", "jpg") and not smask \
                            and stored.get("colorspace") in (1, 3):
                        data, ext = stored["image"], "jpg"
                    else:
                        pix = fitz.Pixmap(doc, xref)
                        if pix.colorspace is None or pix.colorspace.n not in (1, 3):
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        if smask:
                            if pix.alpha:
                                pix = fitz.Pixmap(pix, 0)
                            pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                        data, ext = pix.tobytes("png"), "png"
                except Exception:
                    continue  # a picture of a kind that cannot be read: skipped
                count_on_page += 1
                out = Path(out_dir) / f"{stem}_page{idx + 1:0{digits}d}_picture{count_on_page}.{ext}"
                out.write_bytes(data)
                results.append(out)
    finally:
        doc.close()
    if not results:
        raise PdfOpsError("No pictures were found inside these pages.")
    return results
