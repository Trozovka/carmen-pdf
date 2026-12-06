"""
Core PDF logic: page-range parsing plus merge/split/reorder/delete/
rotate/compress operations. No GUI code here so it can be unit-tested
directly against generated sample PDFs.

Page numbers everywhere in this module's PUBLIC inputs (page-range
specs) are 1-indexed, matching what a human would type. Internally,
page indices passed around as plain ints/lists are always 0-indexed
(matching pikepdf's own indexing) unless a docstring says otherwise.
"""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import fitz
import pikepdf
from PIL import Image, ImageOps


class PdfOpsError(Exception):
    """User-facing failure — message is safe to show as-is."""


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
                raise PdfOpsError(f'Invalid range "{part}" — use the form "start-end", e.g. "5-8".')
            start_s, end_s = bounds[0].strip(), bounds[1].strip()
            if not start_s.isdigit() or not end_s.isdigit():
                raise PdfOpsError(f'Invalid range "{part}" — page numbers must be whole numbers.')
            start, end = int(start_s), int(end_s)
            if start < 1 or end < 1:
                raise PdfOpsError(f'Invalid range "{part}" — page numbers start at 1.')
            if start > end:
                raise PdfOpsError(f'Invalid range "{part}" — start page must be less than or equal to end page.')
            if end > page_count:
                raise PdfOpsError(f'Page {end} is out of range — this PDF only has {page_count} page(s).')
            groups.append(list(range(start - 1, end)))
        else:
            if not part.isdigit():
                raise PdfOpsError(f'Invalid page number "{part}" — must be a whole number.')
            page_num = int(part)
            if page_num < 1:
                raise PdfOpsError(f'Invalid page number "{part}" — page numbers start at 1.')
            if page_num > page_count:
                raise PdfOpsError(f'Page {page_num} is out of range — this PDF only has {page_count} page(s).')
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

    new_pdf.save(out_path)
    return len(new_pdf.pages)


# --- split / extract ---------------------------------------------------

def extract_pages(path: str, page_indices: list[int], out_path: str) -> None:
    """Writes a single new PDF containing exactly the given 0-indexed
    pages, in the given order (order/repeats are respected as given)."""
    with pikepdf.Pdf.open(path) as src:
        new_pdf = pikepdf.Pdf.new()
        for idx in page_indices:
            new_pdf.pages.append(src.pages[idx])
        new_pdf.save(out_path)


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
            new_pdf.save(part_path)
            results.append(part_path)
    return results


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
        new_pdf.save(out_path)


# --- delete --------------------------------------------------------------

def delete_pages(path: str, indices_to_delete: list[int], out_path: str) -> None:
    with pikepdf.Pdf.open(path) as pdf:
        to_delete = sorted(set(indices_to_delete), reverse=True)
        if len(to_delete) >= len(pdf.pages):
            raise PdfOpsError("Deleting these pages would leave the PDF empty.")
        for idx in to_delete:
            del pdf.pages[idx]
        pdf.save(out_path)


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
        pdf.save(out_path)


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


def compress_pdf(path: str, out_path: str, preset: str = "standard", progress=None) -> dict:
    """Recompresses embedded raster images and strips redundant PDF
    data. Returns a dict with original_size/compressed_size in bytes."""
    if preset not in COMPRESSION_PRESETS:
        raise PdfOpsError(f"Unknown compression preset \"{preset}\".")
    settings = COMPRESSION_PRESETS[preset]
    original_size = Path(path).stat().st_size

    with pikepdf.Pdf.open(path) as pdf:
        total = len(pdf.pages)
        for number, page in enumerate(pdf.pages, start=1):
            if progress:
                progress(f"Page {number} of {total}")
            for _name, raw_image in page.get_images().items():
                _try_recompress_image(raw_image, settings)

        pdf.remove_unreferenced_resources()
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

EXPORT_FORMATS = {"png": "png", "jpg": "jpeg"}
EXPORT_DPI_CHOICES = (72, 150, 300)
_MAX_EXPORT_PIXELS = 80_000_000  # a very large page is made at a lower dpi instead of failing


def export_page_images(path: str, page_indices: list[int], out_dir: Path, stem: str,
                       fmt: str = "png", dpi: int = 150, progress=None) -> list[Path]:
    """Writes one picture per page into out_dir (which must exist) as
    "<stem>_page<N>.<fmt>". Returns the files written, in page order."""
    if fmt not in EXPORT_FORMATS:
        raise PdfOpsError("Choose PNG or JPG.")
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
            else:
                out.write_bytes(pix.tobytes("png"))
            results.append(out)
    finally:
        doc.close()
    return results
