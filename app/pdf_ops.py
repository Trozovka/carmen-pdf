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
import struct
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import fitz
import pikepdf
from PIL import Image, ImageOps


class PdfOpsError(Exception):
    """User-facing failure: the message is safe to show as-is."""


def size_text(size: int) -> str:
    """A file size for the user: KB below 1 MB (a small file is not
    "0.00 MB"), else MB with two decimals."""
    if size < 1024 * 1024:
        return f"{0 if size <= 0 else max(1, round(size / 1024))} KB"
    return f"{size / (1024 * 1024):.2f} MB"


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
            if not isinstance(obj, pikepdf.Object):  # an empty (null) object
                continue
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


# --- pages copied into a new file ------------------------------------------
# A new file made of pages of other files (Merge, Extract, Split, fronts
# and backs, Reorder) keeps what the pages carry with them: form fields
# stay a working form (two forms with the same field name keep their own
# values: the second field gets a new name), bookmarks to the pages that
# are copied stay, and the document details (title, author) come from
# the first file.

class _PageCopier:
    def __init__(self, first_src: pikepdf.Pdf):
        self.pdf = pikepdf.Pdf.new()
        self._bookmarks: list[pikepdf.OutlineItem] = []
        if "/Info" in first_src.trailer:
            self.pdf.docinfo = self.pdf.copy_foreign(first_src.docinfo)
        if "/Metadata" in first_src.Root:
            self.pdf.Root.Metadata = self.pdf.copy_foreign(first_src.Root.Metadata)

    def add(self, src: pikepdf.Pdf, indices) -> None:
        """Adds the pages (0-indexed, in this order, repeats allowed)
        and the bookmarks that point to them."""
        indices = list(indices)
        start = len(self.pdf.pages)
        self.pdf.add_pages_from(src, indices)
        _join_split_fields(src, indices, self.pdf, start)
        copied: dict[tuple[int, int], pikepdf.Object] = {}
        for k, idx in enumerate(indices):
            copied.setdefault(src.pages[idx].objgen, self.pdf.pages[start + k].obj)
        self._bookmarks.extend(_bookmarks_for(src, copied))

    def put_in_order(self, order: list[int]) -> None:
        """Puts the pages added so far in a new order (positions)."""
        pages = [self.pdf.pages[i].obj for i in order]
        for page in list(self.pdf.pages):
            self.pdf.pages.remove(page)
        for page in pages:
            self.pdf.pages.append(pikepdf.Page(page))

    def finish(self) -> pikepdf.Pdf:
        if self._bookmarks:
            with self.pdf.open_outline() as outline:
                outline.root.extend(self._bookmarks)
            self._bookmarks = []
        return self.pdf


# The page by page copy gives a field with boxes on several pages one
# copy of the whole field for each page: name, name+1 and so on, each
# holding the box of its page and dead copies of the others. The boxes
# that came from one field go back under one copy of it, so they
# change together again; boxes whose page was not copied go.

def _widgets_of(page: pikepdf.Object) -> list:
    annots = page.get("/Annots")
    if not isinstance(annots, pikepdf.Array):
        return []
    return [a for a in annots if isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == pikepdf.Name.Widget]


def _top_field_and_path(widget: pikepdf.Object):
    """(top field, place of the box under it as kid numbers), or None."""
    path, node = [], widget
    for _depth in range(30):
        parent = node.get("/Parent")
        if not isinstance(parent, pikepdf.Dictionary):
            return node, tuple(reversed(path))
        kids = parent.get("/Kids")
        if not isinstance(kids, pikepdf.Array) or not node.is_indirect:
            return None
        place = next((i for i, kid in enumerate(kids) if kid.is_indirect and kid.objgen == node.objgen), None)
        if place is None:
            return None
        path.append(place)
        node = parent
    return None


def _keep_boxes(node: pikepdf.Object, path: tuple, keep: dict, gone: set, depth: int = 0):
    """The field with only the boxes in keep (place -> box) under it,
    or None when none is left."""
    kids = node.get("/Kids")
    if not isinstance(kids, pikepdf.Array):
        box = keep.get(path)
        if box is None and node.is_indirect:
            gone.add(node.objgen)
        return box
    if depth > 30:
        return node
    left = []
    for place, kid in enumerate(list(kids)):
        kept = _keep_boxes(kid, path + (place,), keep, gone, depth + 1) if isinstance(kid, pikepdf.Dictionary) else None
        if kept is not None:
            kept.Parent = node
            left.append(kept)
    if not left:
        if node.is_indirect:
            gone.add(node.objgen)
        return None
    node.Kids = pikepdf.Array(left)
    return node


def _join_split_fields(src: pikepdf.Pdf, indices: list[int], pdf: pikepdf.Pdf, start: int) -> None:
    form = pdf.Root.get("/AcroForm")
    if not isinstance(form, pikepdf.Dictionary) or not isinstance(form.get("/Fields"), pikepdf.Array):
        return
    groups: dict[tuple[int, int], list] = {}  # source field -> (copy, place, box)
    for k, idx in enumerate(indices):
        source_boxes = _widgets_of(src.pages[idx].obj)
        copied_boxes = _widgets_of(pdf.pages[start + k].obj)
        if len(source_boxes) != len(copied_boxes):
            continue
        for source_box, box in zip(source_boxes, copied_boxes):
            source, copy = _top_field_and_path(source_box), _top_field_and_path(box)
            if source is None or copy is None or not source[1] or source[1] != copy[1] \
                    or not source[0].is_indirect or not copy[0].is_indirect:
                continue
            groups.setdefault(source[0].objgen, []).append((copy[0], copy[1], box))
    gone: set = set()
    for entries in groups.values():
        first_copy = entries[0][0]
        keep: dict[tuple[int, int], dict] = {first_copy.objgen: {}}
        copies = {first_copy.objgen: first_copy}
        for copy, path, box in entries:
            copies.setdefault(copy.objgen, copy)
            if path not in keep[first_copy.objgen]:
                keep[first_copy.objgen][path] = box
            else:  # the same page copied twice: that box stays a field of its own
                keep.setdefault(copy.objgen, {})[path] = box
        for objgen, copy in copies.items():
            if _keep_boxes(copy, (), keep.get(objgen, {}), gone) is None:
                gone.add(objgen)
    gone -= {box.objgen for entries in groups.values() for _copy, _path, box in entries}
    if gone:
        form.Fields = pikepdf.Array([f for f in form.Fields if not (f.is_indirect and f.objgen in gone)])
        if isinstance(form.get("/CO"), pikepdf.Array):
            form.CO = pikepdf.Array([f for f in form.CO if isinstance(f, pikepdf.Object)
                                     and f.is_indirect and f.objgen not in gone])


def _named_destination(src: pikepdf.Pdf, name) -> pikepdf.Object | None:
    try:
        if isinstance(name, pikepdf.Name):
            found = src.Root.get("/Dests", {}).get(name)
        else:
            tree = src.Root.get("/Names", {}).get("/Dests")
            if tree is None:
                return None
            names = pikepdf.NameTree(tree)
            found = names[str(name)] if str(name) in names else None
        if isinstance(found, pikepdf.Dictionary):
            found = found.get("/D")
        return found
    except Exception:
        return None


def _bookmark_target(src: pikepdf.Pdf, item: pikepdf.OutlineItem):
    """(objgen of the page, view settings) a bookmark goes to, or None."""
    dest = item.destination
    if dest is None and isinstance(item.action, pikepdf.Dictionary) and item.action.get("/S") == "/GoTo":
        dest = item.action.get("/D")
    if isinstance(dest, (pikepdf.String, pikepdf.Name)):
        dest = _named_destination(src, dest)
    if isinstance(dest, pikepdf.Array) and len(dest) and isinstance(dest[0], pikepdf.Dictionary) \
            and dest[0].is_indirect:
        return dest[0].objgen, [dest[i] for i in range(1, len(dest))]
    return None


def _bookmarks_for(src: pikepdf.Pdf, copied: dict) -> list[pikepdf.OutlineItem]:
    """New bookmarks for the copied pages. A bookmark to a page that is
    not copied goes; the bookmarks under it move up one step."""
    try:
        with src.open_outline() as outline:
            return _copy_bookmarks(src, list(outline.root), copied, 0)
    except Exception:
        return []  # a damaged list of bookmarks: the pages still go over


def _copy_bookmarks(src, items, copied, depth) -> list[pikepdf.OutlineItem]:
    out: list[pikepdf.OutlineItem] = []
    if depth > 30:
        return out
    for item in items:
        kids = _copy_bookmarks(src, list(item.children), copied, depth + 1)
        target = _bookmark_target(src, item)
        if target is not None and target[0] in copied:
            view = [v if not isinstance(v, pikepdf.Object) or not v.is_indirect else None for v in target[1]]
            new = pikepdf.OutlineItem(str(item.title), pikepdf.Array([copied[target[0]], *view]))
        elif target is None and kids:
            new = pikepdf.OutlineItem(str(item.title))  # a heading over other bookmarks
        else:
            out.extend(kids)
            continue
        new.children.extend(kids)
        new.is_closed = item.is_closed
        out.append(new)
    return out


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

    copier = None
    for number, path in enumerate(paths, start=1):
        if progress:
            progress(f"File {number} of {len(paths)}")
        try:
            with pikepdf.Pdf.open(path) as src:
                if copier is None:
                    copier = _PageCopier(src)
                copier.add(src, range(len(src.pages)))
        except pikepdf.PasswordError as e:
            raise PdfOpsError(
                f"\"{Path(path).name}\" has a password. Open it alone, use Remove password, then merge the result."
            ) from e
        except pikepdf.PdfError as e:
            raise PdfOpsError(f"Could not read \"{Path(path).name}\". The file may be damaged.") from e

    new_pdf = copier.finish()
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
        fronts = len(opened[0].pages)
        backs = list(range(len(opened[1].pages)))
        if reverse_back:
            backs.reverse()
        copier = _PageCopier(opened[0])
        copier.add(opened[0], range(fronts))
        copier.add(opened[1], backs)
        order = []  # positions: fronts first, then the backs as added
        for i in range(max(fronts, len(backs))):
            if i < fronts:
                order.append(i)
            if i < len(backs):
                order.append(fronts + i)
        copier.put_in_order(order)
        new_pdf = copier.finish()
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
        copier = _PageCopier(src)
        copier.add(src, page_indices)
        save_tidy(copier.finish(), out_path)


def split_into_files(path: str, groups: list[list[int]], out_dir: Path, stem: str) -> list[Path]:
    """Writes one new PDF per group of 0-indexed pages. Returns the
    list of output paths, in group order."""
    results: list[Path] = []
    with pikepdf.Pdf.open(path) as src:
        for i, group in enumerate(groups, start=1):
            copier = _PageCopier(src)
            copier.add(src, group)
            part_path = Path(out_dir) / f"{stem}_part{i}.pdf"
            save_tidy(copier.finish(), part_path)
            results.append(part_path)
    return results


MIN_PART_MB, MAX_PART_MB = 0.1, 2000.0


def _part_bytes(src: pikepdf.Pdf, first: int, count: int) -> bytes:
    copier = _PageCopier(src)
    copier.add(src, range(first, first + count))
    part = copier.finish()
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
        copier = _PageCopier(src)
        copier.add(src, new_order)
        save_tidy(copier.finish(), out_path)


# --- delete --------------------------------------------------------------

def delete_pages(path: str, indices_to_delete: list[int], out_path: str) -> None:
    with pikepdf.Pdf.open(path) as pdf:
        to_delete = sorted(set(indices_to_delete), reverse=True)
        if len(to_delete) >= len(pdf.pages):
            raise PdfOpsError("Deleting these pages would leave the PDF empty.")
        gone = {pdf.pages[i].objgen for i in to_delete}
        kept = {page.objgen: page.obj for page in pdf.pages if page.objgen not in gone}
        bookmarks = _bookmarks_for(pdf, kept) if "/Outlines" in pdf.Root else None
        kept_annots = {a.objgen for page in kept.values() for a in page.get("/Annots", [])
                       if isinstance(a, pikepdf.Object) and a.is_indirect}
        for idx in to_delete:
            gone.update(a.objgen for a in pdf.pages[idx].get("/Annots", [])
                        if isinstance(a, pikepdf.Object) and a.is_indirect and a.objgen not in kept_annots)
        for idx in to_delete:
            del pdf.pages[idx]
        if bookmarks is not None:
            with pdf.open_outline() as outline:
                outline.root[:] = bookmarks
        _drop_dead_fields(pdf, gone)
        _cut_links_to(pdf, gone)
        save_tidy(pdf, out_path)


# What stood on deleted pages leaves the file with them: a form field
# whose boxes were all on those pages goes, with its value, and nothing
# may still point to those pages or their boxes, notes and links (that
# would keep them, unseen, in the saved file).

def _drop_dead_fields(pdf: pikepdf.Pdf, gone: set) -> None:
    form = pdf.Root.get("/AcroForm")
    if not isinstance(form, pikepdf.Dictionary) or not isinstance(form.get("/Fields"), pikepdf.Array):
        return

    def keep(field, depth=0) -> bool:
        if not isinstance(field, pikepdf.Dictionary) or depth > 30:
            return False
        if field.is_indirect and field.objgen in gone:
            return False
        kids = field.get("/Kids")
        if not isinstance(kids, pikepdf.Array):
            return True
        left = [k for k in kids if keep(k, depth + 1)]
        if not left:
            if field.is_indirect:
                gone.add(field.objgen)
            return False
        field.Kids = pikepdf.Array(left)
        return True

    form.Fields = pikepdf.Array([f for f in form.Fields if keep(f)])
    if isinstance(form.get("/CO"), pikepdf.Array):
        form.CO = pikepdf.Array([f for f in form.CO if isinstance(f, pikepdf.Object)
                                 and f.is_indirect and f.objgen not in gone])


def _cut_links_to(pdf: pikepdf.Pdf, gone: set) -> None:
    """Every pointer to a gone object, anywhere in the file, is taken out."""
    seen = set()
    todo = [pdf.trailer]
    while todo:
        obj = todo.pop()
        if obj.is_indirect:
            if obj.objgen in seen:
                continue
            seen.add(obj.objgen)
        holder = obj.stream_dict if isinstance(obj, pikepdf.Stream) else obj
        if isinstance(holder, pikepdf.Dictionary):
            for key in list(holder.keys()):
                value = holder[key]
                if isinstance(value, (pikepdf.Dictionary, pikepdf.Array, pikepdf.Stream)):
                    if value.is_indirect and value.objgen in gone:
                        del holder[key]
                    else:
                        todo.append(value)
        elif isinstance(holder, pikepdf.Array):
            for i, value in enumerate(holder):
                if isinstance(value, (pikepdf.Dictionary, pikepdf.Array, pikepdf.Stream)):
                    if value.is_indirect and value.objgen in gone:
                        holder[i] = None
                    else:
                        todo.append(value)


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
    return _compress_with(path, out_path, COMPRESSION_PRESETS[preset], progress, grayscale)


def _compress_with(path: str, out_path, settings: CompressionPreset, progress=None, grayscale: bool = False,
                   should_stop=None, step: str = "") -> dict:
    """compress_pdf with its settings given. should_stop, when given,
    is asked at each page; True stops the work with STOPPED_MESSAGE."""
    original_size = Path(path).stat().st_size

    with pikepdf.Pdf.open(path) as pdf:
        total = len(pdf.pages)
        done: set[tuple[int, int]] = set()  # a picture used on many pages is worked on once
        for number, page in enumerate(pdf.pages, start=1):
            if should_stop and should_stop():
                raise PdfOpsError(STOPPED_MESSAGE)
            if progress:
                progress(f"{step}Page {number} of {total}")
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


# --- compress to a size ------------------------------------------------------
# For a mail limit: the pictures are stored again with the settings of
# one step after the other, always from the file as it is, and the best
# picture quality that fits is kept. Text and drawings are never touched.
# The steps go from light to hard; Standard and Strong are two of them.
TARGET_STEPS: tuple[CompressionPreset, ...] = (
    CompressionPreset("Light", jpeg_quality=85, max_dimension=2400),
    COMPRESSION_PRESETS["standard"],
    CompressionPreset("Between", jpeg_quality=55, max_dimension=1500),
    COMPRESSION_PRESETS["strong"],
    CompressionPreset("Stronger", jpeg_quality=35, max_dimension=1000),
    CompressionPreset("Strongest", jpeg_quality=25, max_dimension=800),
)
STOPPED_MESSAGE = "Stopped. Nothing was saved."


def compress_to_size(path: str, max_bytes: int, work_dir: Path, progress=None, grayscale: bool = False,
                     should_stop=None) -> dict:
    """Finds the lightest step of TARGET_STEPS whose result is not bigger
    than max_bytes. The sizes fall from step to step, so the steps are
    searched by halves: three or four tries for six steps. Returns
    {"original_size", "compressed_size", "reached", "best"}: best is the
    file to keep (the lightest step that fits, else the smallest result),
    or None when the file is not bigger than max_bytes already, or when
    no step made it smaller."""
    if max_bytes < 1:
        raise PdfOpsError("Type the largest size in MB first.")
    original_size = Path(path).stat().st_size
    answer = {"original_size": original_size, "compressed_size": original_size, "reached": True, "best": None}
    if original_size <= max_bytes:
        return answer
    sizes: dict[int, int] = {}
    low, high, fits = 0, len(TARGET_STEPS) - 1, None
    while low <= high:
        middle = (low + high) // 2
        trial = Path(work_dir) / f"step{middle}.pdf"
        _compress_with(path, trial, TARGET_STEPS[middle], progress, grayscale, should_stop,
                       step=f"Try {len(sizes) + 1}: ")
        sizes[middle] = trial.stat().st_size
        if sizes[middle] <= max_bytes:
            fits, high = middle, middle - 1
        else:
            low = middle + 1
    chosen = fits if fits is not None else min(sizes, key=sizes.get)
    if sizes[chosen] >= original_size:
        answer["reached"] = False
        return answer
    answer.update(compressed_size=sizes[chosen], reached=fits is not None,
                  best=Path(work_dir) / f"step{chosen}.pdf")
    return answer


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


# The rotation mark a camera writes into a JPG (EXIF orientation), and
# how far the picture is turned on the page for it (counter-clockwise,
# as PyMuPDF counts). 2, 4, 5 and 7 are mirrored: not in this list.
_TURN_ON_PAGE = {1: 0, 3: 180, 6: 270, 8: 90}
_JPEG_QUALITY_AGAIN = 92  # a mirrored photo is stored again at this quality


POSITION_NOT_REMOVED_MESSAGE = "This photo holds a GPS position that could not be taken out. Nothing was saved."

# What a JPEG keeps when it goes into a PDF as it is: the blocks the
# picture needs to look the same. Every other block a camera or a
# program writes (EXIF with the GPS position, XMP and extended XMP,
# Photoshop and IPTC, the second pictures of a phone photo, comments,
# maker blocks) is left out.
_JPEG_KEEP_APP = {0xE0: b"JFIF\x00", 0xE2: b"ICC_PROFILE\x00", 0xEE: b"Adobe"}


def jpeg_without_details(data: bytes) -> bytes:
    """The JPEG file with every block that can hold a position or other
    personal details left out, and anything after the end of the
    picture (where a phone puts its second pictures). Kept: JFIF, the
    colour profile, Adobe, the tables, and the picture data byte for
    byte (not stored again). Raises ValueError for a JPEG that cannot
    be read."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(b"\xff\xd8")
    at, size = 2, len(data)
    while at < size:
        if data[at] != 0xFF:
            raise ValueError("JPEG damaged")
        while at + 1 < size and data[at + 1] == 0xFF:  # fill bytes
            at += 1
        if at + 1 >= size:
            break
        marker = data[at + 1]
        if marker == 0xD9:  # end of the picture: what follows is left out
            out += b"\xff\xd9"
            return bytes(out)
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:  # marks without a length
            out += data[at:at + 2]
            at += 2
            continue
        if at + 4 > size:
            raise ValueError("JPEG damaged")
        length = struct.unpack_from(">H", data, at + 2)[0]
        stop = at + 2 + length
        if length < 2 or stop > size:
            raise ValueError("JPEG damaged")
        if marker == 0xDA:
            # A scan: its header, then the picture data up to the next
            # mark (0xFF not followed by 0x00 or a restart mark).
            stop = data.find(b"\xff", stop)
            while stop != -1 and stop + 1 < size and (data[stop + 1] == 0x00 or 0xD0 <= data[stop + 1] <= 0xD7):
                stop = data.find(b"\xff", stop + 2)
            if stop == -1 or stop + 1 >= size:
                out += data[at:]  # cut short, no end mark: nothing can follow it
                return bytes(out)
            out += data[at:stop]
        elif 0xE0 <= marker <= 0xEF:
            keep = _JPEG_KEEP_APP.get(marker)
            if keep is not None and data[at + 4:at + 4 + len(keep)] == keep:
                out += data[at:stop]
        elif marker != 0xFE:  # 0xFE: a comment, left out
            out += data[at:stop]
        at = stop
    return bytes(out)


def _jpeg_blocks(data: bytes) -> list[tuple[int, bytes]]:
    """(mark, first bytes) of each block before the first scan."""
    blocks, at = [], 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker in (0xDA, 0xD9):
            break
        length = struct.unpack_from(">H", data, at + 2)[0]
        blocks.append((marker, data[at + 4:at + 4 + 16]))
        at += 2 + length
    return blocks


def jpeg_holds_details(data: bytes) -> bool:
    """Second look at a JPEG: True when it still holds any block other
    than those kept, or the picture library finds EXIF, a GPS part,
    XMP or a comment in it."""
    for marker, start in _jpeg_blocks(data):
        if marker == 0xFE or (0xE0 <= marker <= 0xEF and not start.startswith(_JPEG_KEEP_APP.get(marker, b"\x00\x00"))):
            return True
    try:
        with Image.open(BytesIO(data)) as img:
            exif = img.getexif()
            if len(exif) or exif.get_ifd(0x8825):
                return True
            if any(key in img.info for key in ("exif", "xmp", "XML:com.adobe.xmp", "photoshop", "comment", "mp")):
                return True
    except Exception:
        return True  # cannot be read: not handed over as safe
    return False


def picture_without_details(data: bytes) -> tuple[bytes, int]:
    """Any picture that is about to be put into a PDF: (bytes to put in,
    turn on the page, counter-clockwise). A JPEG keeps its picture data
    and loses every block with details; when the camera marked it as
    turned, the turn comes back here, since the mark is left out. A
    JPEG 2000 picture (stored as it is by the PDF library) is stored
    again without loss. Other kinds are decoded by the PDF library, so
    no details of them reach the file. Raises PdfOpsError when a
    position cannot be taken out."""
    if data[:2] == b"\xff\xd8":
        turn = 0
        try:
            with Image.open(BytesIO(data)) as img:
                turn = _TURN_ON_PAGE.get(img.getexif().get(0x0112, 1), 0)
        except Exception:
            pass
        try:
            clean = jpeg_without_details(data)
        except ValueError as e:
            raise PdfOpsError(POSITION_NOT_REMOVED_MESSAGE) from e
        if jpeg_holds_details(clean):
            raise PdfOpsError(POSITION_NOT_REMOVED_MESSAGE)
        return clean, turn
    if data[:12] == b"\x00\x00\x00\x0cjP  \r\n\x87\n" or data[:4] == b"\xff\x4f\xff\x51":
        try:
            with Image.open(BytesIO(data)) as img:
                img = img.convert("RGBA" if "A" in img.mode else "RGB")
                buffer = BytesIO()
                img.save(buffer, format="PNG")
                return buffer.getvalue(), 0
        except Exception as e:
            raise PdfOpsError("This picture could not be read.") from e
    return data, 0


def pdf_holds_position(path: str) -> bool:
    """Second look at a finished PDF: True when any JPEG picture in it
    still holds a details block, or the details of the file name a GPS
    place."""
    doc = fitz.open(path)
    try:
        for xref in range(1, doc.xref_length()):
            if not doc.xref_is_stream(xref):
                continue
            raw = doc.xref_stream_raw(xref) or b""
            if raw[:2] == b"\xff\xd8" and jpeg_holds_details(raw):
                return True
        xml = doc.get_xml_metadata() or ""
        return "GPS" in xml
    finally:
        doc.close()


def _picture_bytes(path: str) -> tuple[bytes, int, int, float, int]:
    """(bytes ready for the PDF, width px, height px as shown, dots per
    inch, turn on the page). A JPG goes in as it is, with no second
    compression; when the camera marked it as turned it is turned on
    the page. Only a mirrored JPG is stored again, as a JPG. Other
    pictures are turned the right way up, put on white when they have
    see-through parts, and stored without loss. No details of the photo
    (GPS position, camera, comments) go with it."""
    try:
        with Image.open(path) as img:
            dpi = img.info.get("dpi", (96, 96))[0] or 96
            if img.format == "JPEG":
                mark = img.getexif().get(0x0112, 1)
                turn = _TURN_ON_PAGE.get(mark)
                if turn is not None and img.mode in ("RGB", "L"):
                    width, height = (img.height, img.width) if turn in (90, 270) else img.size
                    data, turn = picture_without_details(Path(path).read_bytes())
                    return data, width, height, float(dpi), turn
                shown = ImageOps.exif_transpose(img)
                if shown.mode not in ("RGB", "L"):
                    shown = shown.convert("RGB")
                buffer = BytesIO()
                shown.save(buffer, format="JPEG", quality=_JPEG_QUALITY_AGAIN)
                return buffer.getvalue(), shown.width, shown.height, float(dpi), 0
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                white = Image.new("RGB", rgba.size, (255, 255, 255))
                white.paste(rgba, mask=rgba.split()[3])
                img = white
            elif img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buffer = BytesIO()
            img.save(buffer, format="PNG")
            return buffer.getvalue(), img.width, img.height, float(dpi), 0
    except PdfOpsError:
        raise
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
            data, width_px, height_px, dpi, turn = _picture_bytes(path)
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
                page.insert_image(rect, stream=data, rotate=turn)
            except Exception as e:
                raise PdfOpsError(f"Could not read the picture \"{Path(path).name}\".") from e
        doc.save(out_path, deflate=True)
        pages = doc.page_count
    finally:
        doc.close()
    # Second look: the file is read again; a position still in it is
    # never handed over.
    if pdf_holds_position(out_path):
        Path(out_path).unlink(missing_ok=True)
        raise PdfOpsError(POSITION_NOT_REMOVED_MESSAGE)
    return pages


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
