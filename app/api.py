"""
The pywebview JS-API bridge: every method on Api is callable from the
frontend as `window.pywebview.api.<name>(...)`. Holds the session's
current working document in memory (as a fitz.Document) so every tool
operates on the same loaded file without re-uploading.

Every tool writes into ONE shared output folder (app/output_paths.py)
instead of a subfolder next to each source file. Since the folder is
now shared, the same filename can collide between two genuinely
different source files -- but a CHAINED sequence of operations on the
SAME loaded document (Compress -> Rotate -> Edit Save, or repeated
Edit-mode Saves) must keep overwriting its own prior step, not pile up
"(1) (1)" suffixes on every step. output_paths_this_lineage tracks
which exact output paths this document's current lineage has already
claimed: reusing a name already in that set overwrites it directly: a
name NOT yet in that set gets a fresh collision check against
whatever else is already in the shared folder. The set resets whenever
a genuinely new document is loaded.
"""
import base64
import os
import tempfile
import webbrowser
from pathlib import Path

import fitz
import webview

import urllib.parse

from app import edit_ops, output_paths, pdf_ops, update_check
from app import license as license_mod
from app.version import APP_NAME, APP_VERSION

SUGGEST_EMAIL = "hello@captainmunar.com"


def _open_pdf_in_memory(path: str) -> fitz.Document:
    """Opens a PDF from a copy of its bytes, so no file stays open.
    Windows refuses to overwrite, rename or delete a file that is still
    open: with fitz.open(path) the second tool used on a document failed
    with "Access is denied" (its own first result was the open file), and
    the user's original stayed locked while the app was running."""
    return fitz.open(stream=Path(path).read_bytes(), filetype="pdf")


def _hex_to_rgb01(hex_color: str | None) -> tuple[float, float, float] | None:
    """'#ff0000' -> (1.0, 0.0, 0.0); None/empty -> None (no color, i.e.
    no stroke or no fill, as fitz's draw_* functions expect)."""
    if not hex_color:
        return None
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return None
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return (r, g, b)


class Api:
    def __init__(self):
        # Underscore prefix is load-bearing, not style: pywebview's own
        # JS-API introspection (webview/util.py::inject_pywebview ->
        # get_functions) walks every non-underscore, non-callable
        # attribute on this class recursively to build window.pywebview.
        # A plain `self.window` pointing at the real webview.Window object
        # got walked straight into window.native -> WinForms'
        # AccessibilityObject.Bounds.Empty -- which returns a freshly
        # marshaled pythonnet object on every access, defeating
        # pywebview's identity-based cycle guard -- causing genuinely
        # unbounded recursion that froze the app completely before the
        # license screen even rendered. get_functions explicitly skips
        # any name starting with "_", so that's the fix, not a style
        # choice. See app/license_gate.py for the identical pattern.
        self._window = None
        self.session_dir = Path(tempfile.mkdtemp(prefix="simple_pdf_editor_"))
        self.doc: fitz.Document | None = None
        self.original_path: str | None = None  # real source path, if known -- None means bytes-only load
        self.original_name: str = "document.pdf"
        self.edit_dirty = False  # True if Edit-mode changes haven't been Saved yet
        self.output_paths_this_lineage: set[Path] = set()

    def set_window(self, window) -> None:
        self._window = window

    def shutdown(self) -> None:
        if self.doc is not None:
            self.doc.close()
            self.doc = None
        try:
            import shutil
            shutil.rmtree(self.session_dir, ignore_errors=True)
        except OSError:
            pass

    def check_for_updates(self) -> dict:
        return update_check.check_for_update()

    def get_app_info(self) -> dict:
        return {"name": APP_NAME, "version": APP_VERSION}

    # --- Free / Pro ----------------------------------------------------

    def get_licence_status(self) -> dict:
        st = license_mod.status()
        st["buy_url"] = license_mod.BUY_URL
        st["price"] = license_mod.PRO_PRICE_TEXT
        st["trial_days"] = license_mod.TRIAL_DAYS
        return st

    def activate_licence(self, key: str) -> dict:
        try:
            license_mod.activate(key)
        except license_mod.LicenseError as e:
            return {"ok": False, "error": str(e)}
        except Exception:
            return {"ok": False, "error": "The key could not be checked. Please try again."}
        return {"ok": True}

    def _require_pro(self) -> dict | None:
        if license_mod.pro_allowed():
            return None
        return {"ok": False, "pro_required": True,
                "error": "The page editor is part of Pro. The free trial on this computer has ended."}

    def open_suggestion_mail(self, text: str) -> dict:
        """Opens the user's own mail program with the suggestion filled
        in. Nothing is sent by the app itself."""
        text = (text or "").strip()
        if len(text) < 5:
            return {"ok": False, "error": "Please write a few words first."}
        subject = f"{APP_NAME} suggestion (v{APP_VERSION})"
        url = (f"mailto:{SUGGEST_EMAIL}?subject={urllib.parse.quote(subject)}"
               f"&body={urllib.parse.quote(text[:4000])}")
        try:
            webbrowser.open(url)
        except Exception:
            return {"ok": False, "error": f"No mail program opened. Please write to {SUGGEST_EMAIL}."}
        return {"ok": True}

    def open_external_url(self, url: str) -> dict:
        """Opens a URL in the user's default system browser -- a plain
        <a> tag inside the pywebview window would try to navigate the
        app's own window to that page instead."""
        if not url.startswith(("https://", "http://")):
            return {"ok": False, "error": "Not a valid web address."}
        webbrowser.open(url)
        return {"ok": True}

    # --- loading -------------------------------------------------------

    def browse_pdf(self) -> dict:
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, file_types=("PDF files (*.pdf)",),
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        return self._load_from_path(paths[0])

    def load_pdf_bytes(self, filename: str, base64_data: str) -> dict:
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "Could not read the dropped file."}

        dest = self.session_dir / "dropped_input.pdf"
        dest.write_bytes(raw)
        result = self._load_from_path(str(dest), display_name=filename)
        self.original_path = None  # bytes-only: no real source folder to save next to
        return result

    def save_temp_upload(self, filename: str, base64_data: str) -> dict:
        """Writes dropped-file bytes to a real path in the session temp
        dir and hands the path back -- used by tools (Merge) that need
        multiple real file paths as input, not just "the current
        document". Callers must not treat the returned path as a
        permanent location: it's cleaned up when the app closes."""
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "Could not read the dropped file."}

        safe_name = Path(filename).name or "upload.pdf"
        dest = self.session_dir / f"upload_{len(list(self.session_dir.glob('upload_*')))}_{safe_name}"
        dest.write_bytes(raw)
        try:
            fitz.open(str(dest)).close()  # validate it's actually a readable PDF
        except Exception as e:
            return {"ok": False, "error": f"Could not open this PDF: {e}"}
        return {"ok": True, "path": str(dest)}

    def _load_from_path(self, path: str, display_name: str | None = None) -> dict:
        try:
            doc = _open_pdf_in_memory(path)
        except Exception as e:
            return {"ok": False, "error": f"Could not open this PDF: {e}"}

        if self.doc is not None:
            self.doc.close()
        self.doc = doc
        self.original_path = path
        self.original_name = display_name or Path(path).name
        self.edit_dirty = False
        self.output_paths_this_lineage = set()
        return self.get_document_info()

    def get_document_info(self) -> dict:
        if self.doc is None:
            return {"ok": True, "loaded": False}
        return {
            "ok": True,
            "loaded": True,
            "name": self.original_name,
            "page_count": self.doc.page_count,
        }

    def get_document_bytes(self) -> dict:
        if self.doc is None:
            return {"ok": False, "error": "No document loaded."}
        try:
            data = self.doc.tobytes()
        except Exception as e:
            return {"ok": False, "error": f"Could not read this document: {e}"}
        return {"ok": True, "data": base64.b64encode(data).decode("ascii")}

    def close_document(self) -> dict:
        if self.doc is not None:
            self.doc.close()
        self.doc = None
        self.original_path = None
        self.original_name = "document.pdf"
        self.edit_dirty = False
        self.output_paths_this_lineage = set()
        return {"ok": True}

    # --- shared helpers ------------------------------------------------

    def _resolve_output_path(self, filename: str) -> Path:
        """Where to write output for `filename` in the one shared
        output folder. Reuses the exact path already claimed by this
        document's current lineage if `filename` matches a prior step
        (so Compress -> Rotate -> Edit Save keeps overwriting the same
        file); otherwise runs a fresh collision check against whatever
        else is already in the shared folder, so an unrelated earlier
        file is never silently clobbered."""
        out_dir = output_paths.get_output_dir()
        candidate = out_dir / filename
        if candidate not in self.output_paths_this_lineage and candidate.exists():
            candidate = output_paths.resolve_collision(out_dir, filename)
        self.output_paths_this_lineage.add(candidate)
        return candidate

    def _materialize_current_doc(self, name: str = "working.pdf") -> str:
        """Writes the in-memory current document to a real temp file --
        pdf_ops.py's pikepdf-based functions need an actual file path."""
        path = self.session_dir / name
        self.doc.save(str(path))
        return str(path)

    def _adopt_as_current_document(self, path: str, display_name: str) -> None:
        """After a batch tool writes its output, that output becomes the
        new current document so the next tool the user picks continues
        from it -- e.g. Compress then Rotate acts on the compressed file."""
        if self.doc is not None:
            self.doc.close()
        self.doc = _open_pdf_in_memory(path)
        self.original_path = path
        self.original_name = display_name
        self.edit_dirty = False

    def _require_document(self) -> dict | None:
        if self.doc is None:
            return {"ok": False, "error": "No document loaded."}
        return None

    # --- merge (its own multi-file input, not "the current document") ------

    def browse_files_for_merge(self) -> dict:
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, file_types=("PDF files (*.pdf)",), allow_multiple=True,
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "paths": list(paths)}

    def run_merge(self, paths: list[str]) -> dict:
        if not paths or len(paths) < 2:
            return {"ok": False, "error": "Choose at least two PDFs to merge."}

        # Merge always starts a fresh lineage -- its input is its own
        # explicit file list, not "the current document".
        self.output_paths_this_lineage = set()
        out_path = self._resolve_output_path("merged.pdf")
        try:
            page_count = pdf_ops.merge_pdfs(paths, str(out_path))
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"Could not merge these PDFs: {e}"}

        self._adopt_as_current_document(str(out_path), out_path.name)
        return {
            "ok": True,
            "message": f"Merged {len(paths)} PDFs into {page_count} pages -> "
                       f"{output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}",
            "page_count": page_count,
        }

    # --- split / extract -----------------------------------------------

    def run_split(self, mode: str, page_spec: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        try:
            groups = pdf_ops.parse_page_groups(page_spec, self.doc.page_count)
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}

        try:
            src_path = self._materialize_current_doc()
            out_dir = output_paths.get_output_dir()
            stem = Path(self.original_name).stem

            if mode == "split":
                # Split-into-files produces several parts at once (not
                # "the current document" to chain further tools onto),
                # so this checks all of them together against a single
                # adjusted stem rather than the lineage-reuse tracking
                # used elsewhere -- a collision on any one part bumps
                # the whole group's stem, keeping "stem_part1.pdf",
                # "stem_part2.pdf", ... consistent with each other.
                safe_stem = stem
                bump = 1
                while any((out_dir / f"{safe_stem}_part{i}.pdf").exists() for i in range(1, len(groups) + 1)):
                    safe_stem = f"{stem} ({bump})"
                    bump += 1
                results = pdf_ops.split_into_files(src_path, groups, out_dir, safe_stem)
                return {
                    "ok": True,
                    "message": f"Created {len(results)} file(s) -> {output_paths.OUTPUT_FOLDER_NAME}/",
                    "output_paths": [str(p) for p in results],
                }
            else:
                out_path = self._resolve_output_path(f"{stem}_extracted.pdf")
                pdf_ops.extract_pages(src_path, pdf_ops.flatten_groups(groups), str(out_path))
                self._adopt_as_current_document(str(out_path), out_path.name)
                return {
                    "ok": True,
                    "message": f"Saved -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}",
                    "page_count": self.doc.page_count,
                }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # --- reorder ---------------------------------------------------------

    def run_reorder(self, new_order: list[int]) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        try:
            src_path = self._materialize_current_doc()
            out_path = self._resolve_output_path(self.original_name)
            pdf_ops.reorder_pages(src_path, new_order, str(out_path))
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

        self._adopt_as_current_document(str(out_path), out_path.name)
        return {"ok": True, "message": f"Saved reordered -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}"}

    # --- delete ------------------------------------------------------------

    def run_delete(self, page_spec: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        try:
            indices = pdf_ops.parse_page_indices(page_spec, self.doc.page_count)
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}

        try:
            src_path = self._materialize_current_doc()
            out_path = self._resolve_output_path(self.original_name)
            pdf_ops.delete_pages(src_path, indices, str(out_path))
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

        self._adopt_as_current_document(str(out_path), out_path.name)
        return {
            "ok": True,
            "message": f"Deleted {len(indices)} page(s) -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}",
            "page_count": self.doc.page_count,
        }

    # --- rotate ------------------------------------------------------------

    def run_rotate(self, page_spec: str, degrees: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        indices = None
        if page_spec.strip():
            try:
                indices = pdf_ops.parse_page_indices(page_spec, self.doc.page_count)
            except pdf_ops.PdfOpsError as e:
                return {"ok": False, "error": str(e)}

        try:
            src_path = self._materialize_current_doc()
            out_path = self._resolve_output_path(self.original_name)
            pdf_ops.rotate_pages(src_path, indices, degrees, str(out_path))
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

        self._adopt_as_current_document(str(out_path), out_path.name)
        what = "all pages" if indices is None else f"{len(indices)} page(s)"
        return {"ok": True, "message": f"Rotated {what} {degrees}° -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}"}

    # --- compress ----------------------------------------------------------

    def run_compress(self, preset: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        try:
            src_path = self._materialize_current_doc()
            out_path = self._resolve_output_path(self.original_name)
            result = pdf_ops.compress_pdf(src_path, str(out_path), preset=preset)
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

        self._adopt_as_current_document(str(out_path), out_path.name)
        before_mb = result["original_size"] / (1024 * 1024)
        after_mb = result["compressed_size"] / (1024 * 1024)
        return {
            "ok": True,
            "message": f"{before_mb:.2f} MB -> {after_mb:.2f} MB -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}",
            "original_size": result["original_size"],
            "compressed_size": result["compressed_size"],
        }

    # --- edit mode: page geometry -------------------------------------

    def get_page_size(self, page_index: int) -> dict:
        """Page width/height in PDF points -- the frontend uses this to
        size its Fabric.js overlay canvas so canvas-pixel-to-PDF-point
        coordinate translation is a single scale factor, no y-flip."""
        missing = self._require_document()
        if missing:
            return missing
        if page_index < 0 or page_index >= self.doc.page_count:
            return {"ok": False, "error": f"Page {page_index + 1} doesn't exist in this document."}
        rect = self.doc[page_index].rect
        return {"ok": True, "width": rect.width, "height": rect.height}

    def get_text_spans(self, page_index: int) -> dict:
        """Existing text spans on the page (bbox/origin/size/color) for
        Edit mode's click-to-edit-existing-text feature."""
        missing = self._require_document()
        if missing:
            return missing
        try:
            spans = edit_ops.get_text_spans(self.doc, page_index)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "spans": spans}

    # --- edit mode: text / shapes / images ------------------------------

    def edit_add_text(self, page_index: int, x: float, y: float, text: str,
                       font_size: float, color: str, font_family: str = "Helvetica",
                       bold: bool = False, italic: bool = False) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.add_text(self.doc, page_index, x, y, text, font_size, _hex_to_rgb01(color) or (0, 0, 0),
                               font_family, bold, italic)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_shape(self, page_index: int, shape_type: str, x0: float, y0: float, x1: float, y1: float,
                        stroke: str | None, fill: str | None, width: float) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        func = edit_ops.add_ellipse if shape_type == "ellipse" else edit_ops.add_rectangle
        try:
            func(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(stroke), _hex_to_rgb01(fill), width)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_redaction(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            fill: str) -> dict:
        """Precise single-box redaction -- used internally by
        click-to-edit-existing-text. The user-facing Eraser tool uses
        edit_erase_stroke() below instead."""
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.redact_area(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(fill) or (1, 1, 1))
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_erase_stroke(self, page_index: int, points: list[list[float]], brush_width: float,
                           fill: str) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        point_tuples = [(x, y) for x, y in points]
        try:
            edit_ops.erase_stroke(self.doc, page_index, point_tuples, brush_width, _hex_to_rgb01(fill) or (1, 1, 1))
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_image(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                        base64_data: str) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "Could not read this image."}
        try:
            edit_ops.add_image(self.doc, page_index, x0, y0, x1, y1, raw)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: highlight / strikeout / freehand --------------------

    def edit_add_highlight(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            color: str) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.add_highlight(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(color) or (1, 1, 0))
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_strikeout(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            color: str) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.add_strikeout(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(color) or (1, 0, 0))
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_freehand(self, page_index: int, strokes: list[list[list[float]]],
                           color: str, width: float) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        point_strokes = [[(x, y) for x, y in stroke] for stroke in strokes]
        try:
            edit_ops.add_freehand_drawing(self.doc, page_index, point_strokes,
                                           _hex_to_rgb01(color) or (0, 0, 0), width)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: form fields -------------------------------------
    # Unlike the Fabric-based tools above, form fields are applied
    # immediately (not deferred to Save) -- once rendered, each is a
    # real interactive HTML input positioned over the page, not a
    # Fabric canvas object, so there's nothing to translate at Save
    # time. Save still persists whatever's already in self.doc either way.

    def get_form_fields(self, page_index: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        try:
            fields = edit_ops.get_form_fields(self.doc, page_index)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "fields": fields}

    def edit_fill_form_field(self, page_index: int, field_name: str, value) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.fill_form_field(self.doc, page_index, field_name, value)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_add_form_field(self, page_index: int, field_type: str, x0: float, y0: float, x1: float, y1: float,
                             field_name: str, choices: list[str] | None = None) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.add_form_field(self.doc, page_index, field_type, x0, y0, x1, y1, field_name, choices)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: links ---------------------------------------------
    # Same immediate-apply pattern as form fields (see above) -- links
    # are rendered as a real clickable overlay, not a Fabric object.

    def get_links(self, page_index: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        try:
            links = edit_ops.get_links(self.doc, page_index)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "links": links}

    def edit_add_link(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                       kind: str, target) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.add_link(self.doc, page_index, x0, y0, x1, y1, kind, target)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    def edit_delete_link(self, page_index: int, x0: float, y0: float, x1: float, y1: float) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            edit_ops.delete_link_at(self.doc, page_index, x0, y0, x1, y1)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: find and replace ------------------------------------
    # Same immediate-apply pattern as form fields/links -- operates on
    # the whole document at once rather than staging per-match previews.

    def edit_find_and_replace(self, search_term: str, replacement: str) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing
        try:
            changed = edit_ops.find_and_replace_all(self.doc, search_term, replacement)
        except edit_ops.EditOpsError as e:
            return {"ok": False, "error": str(e)}
        if changed:
            self.edit_dirty = True
        return {"ok": True, "changed": changed}

    # --- edit mode: save/export --------------------------------------

    def edit_save(self) -> dict:
        blocked = self._require_pro()
        if blocked:
            return blocked
        missing = self._require_document()
        if missing:
            return missing

        out_path = self._resolve_output_path(self.original_name)

        # Save to a temp file, then replace the target. Chained tools can save
        # onto the file self.doc is open from, which fitz refuses; this also
        # means a failed save never corrupts the previous good file.
        tmp_path = self.session_dir / f"_edit_save_tmp_{out_path.name}"
        try:
            self.doc.save(str(tmp_path))
        except Exception as e:
            return {"ok": False, "error": f"Could not save: {e}"}

        self.doc.close()
        os.replace(tmp_path, out_path)
        self.doc = _open_pdf_in_memory(str(out_path))

        self.original_path = str(out_path)
        self.original_name = out_path.name
        self.edit_dirty = False
        return {"ok": True, "message": f"Saved -> {output_paths.OUTPUT_FOLDER_NAME}/{out_path.name}"}
