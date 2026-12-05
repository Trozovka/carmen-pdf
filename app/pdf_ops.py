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

import pikepdf
from PIL import Image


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

def merge_pdfs(paths: list[str], out_path: str) -> int:
    """Combines PDFs in the given order into one file at out_path.
    Returns the total page count of the merged file."""
    if len(paths) < 2:
        raise PdfOpsError("Choose at least two PDFs to merge.")

    new_pdf = pikepdf.Pdf.new()
    for path in paths:
        try:
            with pikepdf.Pdf.open(path) as src:
                new_pdf.pages.extend(src.pages)
        except pikepdf.PdfError as e:
            raise PdfOpsError(f"Could not read \"{Path(path).name}\" — it may be corrupted or password-protected.") from e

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


def compress_pdf(path: str, out_path: str, preset: str = "standard") -> dict:
    """Recompresses embedded raster images and strips redundant PDF
    data. Returns a dict with original_size/compressed_size in bytes."""
    if preset not in COMPRESSION_PRESETS:
        raise PdfOpsError(f"Unknown compression preset \"{preset}\".")
    settings = COMPRESSION_PRESETS[preset]
    original_size = Path(path).stat().st_size

    with pikepdf.Pdf.open(path) as pdf:
        for page in pdf.pages:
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
