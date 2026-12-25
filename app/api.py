"""
The pywebview JS-API bridge: every method on Api is callable from the
frontend as `window.pywebview.api.<name>(...)`. Holds the session's
current working document in memory (as a fitz.Document) so every tool
operates on the same loaded file without re-uploading.

Where results go is a preference (app/settings.py): the app's own output
folder (the default), beside the source file, or a Save As dialog each
time. In every case a file that is already there is never overwritten
without the user knowing: a new name "name (1).pdf" is taken instead.
The one exception is a CHAINED sequence of operations on the SAME loaded
document (Compress -> Rotate -> Edit Save): it keeps writing its own
result file, not "(1) (1)" copies. output_paths_this_lineage holds the
paths this document's lineage has already claimed. It resets whenever a
new document is loaded.

Every result is written to a temp file beside the target and then moved
over it in one step. A failed write (target open in another program,
folder not writable) leaves both the old file and the working document
as they were.

One lock guards the working document. A job (Rotate, Save, ...) that is
started while another one runs is refused with a "busy" answer; small
edit calls and readers wait their turn.
"""
import base64
import functools
import inspect
import logging
import os
import shutil
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from pathlib import Path

import fitz
import webview

from app import edit_ops, output_paths, page_tools, pdf_ops, settings, sign_store, update_check
from app import licence_server
from app import license as license_mod
from app.version import APP_NAME, APP_VERSION

log = logging.getLogger(__name__)

SUGGEST_EMAIL = "hello@captainmunar.com"

FILE_BUSY_MESSAGE = "The file is open in another program. Close it there and save again."
BUSY_MESSAGE = "The last job is still running. Wait for it to finish."
WRONG_PASSWORD_MESSAGE = "That password is not right. Try again."


class OutputError(Exception):
    """User-facing failure while writing a result -- safe to show as-is."""


class _Cancelled(Exception):
    """The user closed a Save As / folder dialog."""


def _keep_signature(wrapper, method):
    # pywebview reads the argument names of every API method with
    # inspect.getfullargspec to build window.pywebview.api. That call does
    # not look through functools.wraps, but it does honour __signature__.
    wrapper.__signature__ = inspect.signature(method)
    return wrapper


def _answer_for(e: Exception) -> dict:
    if isinstance(e, _Cancelled):
        return {"ok": False, "cancelled": True}
    if isinstance(e, (OutputError, pdf_ops.PdfOpsError, edit_ops.EditOpsError, sign_store.SignStoreError)):
        return {"ok": False, "error": str(e)}
    log.exception("job failed")
    return {"ok": False, "error": f"This could not be done: {e}"}


def _job(method):
    """A user-started job on the working document. Refused while another
    one runs, so two fast clicks cannot run two operations on one
    document. Any error comes back as {"ok": False, "error": ...}."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "error": BUSY_MESSAGE}
        try:
            self._progress = ""
            return method(self, *args, **kwargs)
        except Exception as e:
            return _answer_for(e)
        finally:
            self._progress = ""
            self._forget_working_copy()
            self._lock.release()
    return _keep_signature(wrapper, method)


def _serial(method):
    """A short call that reads or changes the working document. Waits
    for its turn instead of being refused."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            try:
                return method(self, *args, **kwargs)
            except Exception as e:
                return _answer_for(e)
    return _keep_signature(wrapper, method)


def _shell_open(target: str) -> None:
    """Opens a file or a folder with the program Windows uses for it
    (on Linux: the program the desktop uses for it, by xdg-open)."""
    if os.name == "nt":
        os.startfile(target)  # type: ignore[attr-defined]  # Windows only
    else:
        import subprocess
        subprocess.Popen(["xdg-open", target], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _hex_to_rgb01(hex_color: str | None) -> tuple[float, float, float] | None:
    """'#ff0000' -> (1.0, 0.0, 0.0); None/empty -> None (no color, i.e.
    no stroke or no fill, as fitz's draw_* functions expect)."""
    if not hex_color:
        return None
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return None
    try:
        r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return None
    return (r, g, b)


def _release_pdf_memory() -> None:
    """The PDF library keeps fonts and pictures of documents it has
    shown in a store of its own (up to 256 MB). After a document is
    closed or replaced that store is emptied."""
    try:
        fitz.TOOLS.store_shrink(100)
    except Exception:
        pass


def _tidy_window_library() -> None:
    try:
        import clr  # noqa: F401  (pythonnet, part of the window library on Windows)
        from System import GC
        from System.Runtime import GCLargeObjectHeapCompactionMode, GCSettings
        GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce
        GC.Collect()
        GC.WaitForPendingFinalizers()
        GC.Collect()
    except Exception:
        log.debug("the window library could not be told to tidy up", exc_info=True)


SESSION_PREFIX = "carmen_pdf_"
SESSION_OWNER_FILE = "owner.pid"
_UNMARKED_SESSION_MAX_AGE = 24 * 3600  # seconds; a folder of a version that wrote no owner file


def _mark_session_dir(folder: Path) -> None:
    try:
        (folder / SESSION_OWNER_FILE).write_text(str(os.getpid()), encoding="ascii")
    except OSError:
        pass


def _process_is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: the process is there
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def remove_stale_session_dirs(keep: Path | None = None, temp_root: Path | None = None, now: float | None = None) -> int:
    """Deletes session temp folders ("carmen_pdf_...") whose program is
    not running any more. A folder says who made it in owner.pid; one
    without that file (an older version) goes when it is older than a
    day. A folder of a copy that is still running is never touched.
    Returns how many were removed. Never raises."""
    removed = 0
    try:
        root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
        now = time.time() if now is None else now
        for folder in root.glob(SESSION_PREFIX + "*"):
            try:
                if not folder.is_dir() or (keep is not None and folder == keep):
                    continue
                owner = folder / SESSION_OWNER_FILE
                if owner.is_file():
                    try:
                        pid = int(owner.read_text(encoding="ascii").strip())
                    except (OSError, ValueError):
                        pid = 0
                    if pid and _process_is_running(pid):
                        continue
                elif now - folder.stat().st_mtime < _UNMARKED_SESSION_MAX_AGE:
                    continue
                shutil.rmtree(folder, ignore_errors=True)
                removed += not folder.exists()
            except OSError:
                continue
    except Exception:
        log.exception("old session folders could not be looked through")
    return removed


def _cannot_open(path) -> str:
    """The message for a file that cannot be opened as a PDF."""
    try:
        if Path(path).stat().st_size == 0:
            return "This file is empty."
    except OSError:
        return "This file could not be read."
    return "This file is damaged."


def _dialog_path(picked) -> str | None:
    """pywebview gives a file dialog result as a string or as a tuple,
    depending on the dialog and the version."""
    if not picked:
        return None
    if isinstance(picked, (str, os.PathLike)):
        return str(picked)
    return str(picked[0])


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
        # unbounded recursion that froze the app completely. get_functions
        # explicitly skips any name starting with "_", so that's the fix,
        # not a style choice. New state added here is private for the
        # same reason.
        self._window = None
        self._lock = threading.RLock()
        self._progress = ""
        self.session_dir = Path(tempfile.mkdtemp(prefix=SESSION_PREFIX))
        _mark_session_dir(self.session_dir)
        self.doc: fitz.Document | None = None
        self.original_path: str | None = None  # real source path, if known -- None means bytes-only load
        self.original_name: str = "document.pdf"
        self.edit_dirty = False  # True if Edit-mode changes haven't been Saved yet
        self.output_paths_this_lineage: set[Path] = set()
        # Folder of the file the user opened, for "save beside the source
        # file". None for a dropped file: the app only gets its bytes.
        self._source_dir: Path | None = None
        # Password the current document was opened with (or was given by
        # Add password). The working copy in memory is not encrypted;
        # every result is written with this password again.
        self._password: str | None = None
        self._pending_open: dict | None = None
        self._produced: set[str] = set()
        self._upload_counter = 0
        self._info_cache: dict = {"ok": True, "loaded": False}
        # The document as it was opened or last written to a file. The
        # page editor goes back to this when the user gives up changes.
        self._base_bytes: bytes | None = None
        # The saved signature or stamp removed last, for Undo.
        self._removed_mark: dict | None = None
        self._tidy_timer: threading.Timer | None = None
        # Set by stop_job(): a long job that can be stopped stops at its
        # next page (Compress to a size).
        self._stop_asked = False

    def set_window(self, window) -> None:
        self._window = window

    def shutdown(self) -> None:
        if self.doc is not None:
            self.doc.close()
            self.doc = None
        self._base_bytes = None
        shutil.rmtree(self.session_dir, ignore_errors=True)

    def clean_old_sessions(self) -> int:
        """Removes the temp folders of earlier runs that ended without
        tidying up (the computer was switched off, the program was
        ended by force). Run once at the start, in the background."""
        return remove_stale_session_dirs(keep=self.session_dir)

    def check_for_updates(self) -> dict:
        return update_check.check_for_update()

    def get_app_info(self) -> dict:
        return {"name": APP_NAME, "version": APP_VERSION}

    def get_progress(self) -> dict:
        """A short text about the running job ("Page 3 of 40"), or "".
        Takes no lock: the page asks for it while a job runs."""
        return {"ok": True, "text": self._progress}

    def _set_progress(self, text: str) -> None:
        self._progress = text

    # --- preferences -----------------------------------------------------

    def get_preferences(self) -> dict:
        prefs = settings.load()
        try:
            folder = str(output_paths.get_output_dir())
        except OSError:
            folder = ""
        return {"ok": True, **prefs, "output_folder": folder}

    def set_preferences(self, changes: dict) -> dict:
        try:
            prefs = settings.save(changes)
        except OSError:
            return {"ok": False, "error": "The preferences could not be saved."}
        return {"ok": True, **prefs}

    # --- Free / Pro ----------------------------------------------------

    # Set by main.py when Pro ended at this start (shown once).
    start_notice = ""

    def get_licence_status(self) -> dict:
        st = license_mod.status()
        st.update(license_mod.licence_lines())
        st["buy_url"] = license_mod.BUY_URL
        st["price"] = license_mod.PRO_PRICE_TEXT
        st["trial_days"] = license_mod.TRIAL_DAYS
        st["lost_key_url"] = licence_server.LOST_KEY_URL
        st["lost_key_button"] = licence_server.LOST_KEY_BUTTON
        st["privacy_line"] = licence_server.PRIVACY_LINE
        st["release_title"] = licence_server.RELEASE_TITLE
        st["release_text"] = licence_server.RELEASE_TEXT
        st["start_notice"], self.start_notice = self.start_notice, ""
        return st

    def activate_licence(self, key: str, move: bool = False, code: str | None = None) -> dict:
        """move=True only after the buyer pressed "Move it here". code:
        what the buyer typed in the code box (the 6 digits from the
        email). When the server wants that code, the answer has
        ask_code and the texts of the code box."""
        try:
            if code is not None:
                license_mod.activate(key, move=True, code=str(code))
            elif move:
                license_mod.activate(key, move=True)
            else:
                license_mod.activate(key)
        except license_mod.MoveQuestion as e:
            return {"ok": False, "ask_move": True, "question": str(e),
                    "yes": licence_server.MOVE_YES, "no": licence_server.MOVE_NO}
        except license_mod.CodeNeeded:
            return self.send_move_code(key)
        except license_mod.MoveCodeError as e:
            return {"ok": False, "error": str(e), "stops": e.stops, "clear": e.clear}
        except license_mod.LicenseError as e:
            return {"ok": False, "error": str(e)}
        except Exception:
            return {"ok": False, "error": "The key could not be checked. Please try again."}
        return {"ok": True}

    def send_move_code(self, key: str) -> dict:
        """Asks the server to email the move code (also "Send the code
        again"). ok when no code is needed and Pro is active here now;
        else ask_code with the texts of the code box, or the error."""
        try:
            to = license_mod.request_move_code(key)
            if to is None:
                license_mod.activate(key)
                return {"ok": True}
        except license_mod.MoveCodeError as e:
            return {"ok": False, "error": str(e), "stops": e.stops, "clear": e.clear}
        except license_mod.LicenseError as e:
            return {"ok": False, "error": str(e)}
        except Exception:
            return {"ok": False, "error": "The key could not be checked. Please try again."}
        return {"ok": False, "ask_code": True, "to": to,
                "title": licence_server.CODE_TITLE,
                "text": licence_server.code_text(to, license_mod.PRO_NAME),
                "hint": licence_server.CODE_HINT,
                "move": licence_server.CODE_MOVE,
                "again": licence_server.CODE_AGAIN,
                "sent_again": licence_server.CODE_SENT_AGAIN}

    def move_licence_away(self) -> dict:
        """ "Move to another computer" in Settings > Licence."""
        try:
            return {"ok": True, "message": license_mod.move_away()}
        except license_mod.LicenseError as e:
            return {"ok": False, "error": str(e)}
        except Exception:
            return {"ok": False, "error": license_mod.UNREACHABLE_MESSAGE}

    def _require_pro(self, what: str = "The page editor is") -> dict | None:
        if license_mod.pro_allowed():
            return None
        return {"ok": False, "pro_required": True,
                "error": f"{what} part of Pro. The free trial on this computer has ended."}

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
        app's own window to that page instead. Web addresses, and a mail
        to the author's own address, nothing else."""
        if url == f"mailto:{SUGGEST_EMAIL}":
            webbrowser.open(url)
            return {"ok": True}
        if not url.startswith(("https://", "http://")):
            return {"ok": False, "error": "Not a valid web address."}
        webbrowser.open(url)
        return {"ok": True}

    def open_result(self, path: str, what: str = "file") -> dict:
        """"Open file" / "Open folder" on the result line. Only opens
        something this session itself has written."""
        if path not in self._produced:
            return {"ok": False, "error": "This result is not known any more."}
        target = Path(path)
        if what == "folder" and not target.is_dir():
            target = target.parent
        if not target.exists():
            return {"ok": False, "error": "It is not there any more. It may have been moved or deleted."}
        try:
            _shell_open(str(target))
        except Exception:
            return {"ok": False, "error": f"Could not open it. Look in: {target}"}
        return {"ok": True}

    # --- loading -------------------------------------------------------

    @_job
    def browse_pdf(self) -> dict:
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, file_types=("PDF files (*.pdf)",),
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        return self._load_from_path(paths[0])

    @_job
    def load_pdf_bytes(self, filename: str, base64_data: str) -> dict:
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "Could not read the dropped file."}

        dest = self.session_dir / "dropped_input.pdf"
        dest.write_bytes(raw)
        # bytes-only: no real source folder to save next to
        return self._load_from_path(str(dest), display_name=filename, bytes_only=True)

    def _save_upload(self, filename: str, base64_data: str) -> Path | None:
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return None
        safe_name = Path(filename).name or "upload"
        self._upload_counter += 1
        dest = self.session_dir / f"upload_{self._upload_counter}_{safe_name}"
        dest.write_bytes(raw)
        return dest

    def forget_uploads(self, kind: str, keep: list[str] | None = None) -> dict:
        """Deletes the copies of dropped files that the list of Merge
        (kind "pdf") or of Images to PDF (kind "image") does not hold
        any more. `keep`: the paths still in that list. Before, every
        dropped file stayed in the temp folder until the program was
        closed."""
        if kind not in ("pdf", "image"):
            return {"ok": False, "error": "Unknown kind of file."}
        wanted = {str(p) for p in (keep or [])}
        removed = 0
        for path in self.session_dir.glob("upload_*"):
            is_pdf = path.suffix.lower() == ".pdf"
            if (kind == "pdf") != is_pdf or str(path) in wanted:
                continue
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return {"ok": True, "removed": removed}

    def save_temp_upload(self, filename: str, base64_data: str) -> dict:
        """Writes dropped-file bytes to a real path in the session temp
        dir and hands the path back -- used by tools (Merge) that need
        multiple real file paths as input, not just "the current
        document". Callers must not treat the returned path as a
        permanent location: it's cleaned up when the app closes."""
        dest = self._save_upload(filename, base64_data)
        if dest is None:
            return {"ok": False, "error": "Could not read the dropped file."}
        try:
            fitz.open(str(dest)).close()  # validate it's actually a readable PDF
        except Exception:
            return {"ok": False, "error": _cannot_open(dest)}
        return {"ok": True, "path": str(dest)}

    def save_temp_image(self, filename: str, base64_data: str) -> dict:
        """The same for a dropped picture (Images to PDF)."""
        if not filename.lower().endswith(pdf_ops.IMAGE_EXTENSIONS):
            return {"ok": False, "error": "This is not a picture file."}
        dest = self._save_upload(filename, base64_data)
        if dest is None:
            return {"ok": False, "error": "Could not read the dropped file."}
        try:
            pdf_ops._picture_bytes(str(dest))
        except pdf_ops.PdfOpsError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "path": str(dest)}

    def _set_working_doc(self, doc: fitz.Document) -> None:
        if self.doc is not None and self.doc is not doc:
            self.doc.close()
            _release_pdf_memory()
        self.doc = doc

    def _load_from_path(self, path: str, display_name: str | None = None,
                        password: str | None = None, bytes_only: bool = False) -> dict:
        name = display_name or Path(path).name
        try:
            doc = fitz.open(stream=Path(path).read_bytes(), filetype="pdf")
        except Exception:
            return {"ok": False, "error": _cannot_open(path)}

        opened_with = None
        if doc.needs_pass:
            # Ask for the password; the document that is open now stays
            # open until the new one really opens.
            if password is None:
                doc.close()
                self._pending_open = {"path": path, "display_name": display_name, "bytes_only": bytes_only}
                return {"ok": False, "needs_password": True, "name": name}
            if not doc.authenticate(password):
                doc.close()
                return {"ok": False, "needs_password": True, "wrong_password": True, "name": name,
                        "error": WRONG_PASSWORD_MESSAGE}
            try:
                # The working copy in memory carries no encryption, so
                # every tool can read it. Results get the password again.
                plain = doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
                doc.close()
                doc = fitz.open(stream=plain, filetype="pdf")
            except Exception:
                return {"ok": False, "error": _cannot_open(path)}
            opened_with = password

        self._pending_open = None
        self._set_working_doc(doc)
        self._base_bytes = doc.tobytes()
        self.original_path = None if bytes_only else path
        self.original_name = name
        self.edit_dirty = False
        self.output_paths_this_lineage = set()
        self._source_dir = None if bytes_only else Path(path).parent
        self._password = opened_with
        return self.get_document_info()

    @_job
    def open_with_password(self, password: str) -> dict:
        """Second step of opening a password-protected file."""
        pending = self._pending_open
        if not pending:
            return {"ok": False, "error": "Open the file again."}
        return self._load_from_path(pending["path"], pending["display_name"],
                                    password=password or "", bytes_only=pending["bytes_only"])

    def cancel_password_open(self) -> dict:
        self._pending_open = None
        return {"ok": True}

    def get_document_info(self) -> dict:
        """Name and page count of the open document. The page asks for
        this often, also while a job runs: then it gets the last known
        answer instead of waiting for (or reading into) the job."""
        if self._lock.acquire(blocking=False):
            try:
                self._info_cache = self._document_info_now()
            finally:
                self._lock.release()
        return dict(self._info_cache)

    def _document_info_now(self) -> dict:
        if self.doc is None:
            return {"ok": True, "loaded": False}
        return {
            "ok": True,
            "loaded": True,
            "name": self.original_name,
            "page_count": self.doc.page_count,
            "has_password": bool(self._password),
        }

    @_serial
    def get_document_bytes(self) -> dict:
        if self.doc is None:
            return {"ok": False, "error": "No document loaded."}
        try:
            data = self.doc.tobytes()
        except Exception as e:
            return {"ok": False, "error": f"Could not read this document: {e}"}
        self._tidy_window_library_soon()
        return {"ok": True, "data": base64.b64encode(data).decode("ascii")}

    def _tidy_window_library_soon(self) -> None:
        """The document goes to the page view as text inside a piece of
        script (the bridge of the window library can pass nothing
        else). The .NET part of the library keeps those big texts until
        it tidies up by itself, which can be much later: for a 10 MB
        PDF about 100 MB stayed held. A few seconds after the hand-over
        it is told to tidy up now. (Fetching the bytes over a local web
        address was tried and measured: the Python part held less, but
        the browser part then kept 220 MB more, so the bridge stays.)"""
        if self._window is None or os.name != "nt":
            return
        if self._tidy_timer is not None:
            self._tidy_timer.cancel()
        self._tidy_timer = threading.Timer(4.0, _tidy_window_library)
        self._tidy_timer.daemon = True
        self._tidy_timer.start()

    @_job
    def close_document(self) -> dict:
        if self.doc is not None:
            self.doc.close()
        self.doc = None
        _release_pdf_memory()
        self._tidy_window_library_soon()
        (self.session_dir / "dropped_input.pdf").unlink(missing_ok=True)
        self.original_path = None
        self.original_name = "document.pdf"
        self.edit_dirty = False
        self.output_paths_this_lineage = set()
        self._source_dir = None
        self._password = None
        self._pending_open = None
        self._base_bytes = None
        return {"ok": True}

    # --- shared helpers ------------------------------------------------

    def _output_mode(self) -> str:
        return settings.load()["output_mode"]

    def _output_dir(self) -> Path:
        """Folder for results when no dialog is asked for."""
        if self._output_mode() == "beside_source" and self._source_dir is not None and self._source_dir.is_dir():
            return self._source_dir
        return output_paths.get_output_dir()

    def _resolve_output_path(self, filename: str, suffix: str = ".pdf",
                             file_types: tuple = ("PDF files (*.pdf)",), fresh: bool = False) -> Path:
        """Where to write the result named `filename`. With "ask each
        time" this is a Save As dialog (the dialog itself asks before it
        replaces a file). Otherwise: the exact path already claimed by
        this document's lineage if `filename` matches a prior step (so
        Compress -> Rotate -> Edit Save keeps writing the same result
        file), else a fresh collision check, so a file that was there
        before -- the user's original included -- is never overwritten.
        fresh=True for a tool whose result is NOT the next open document
        (Extract, text): it never writes over a file, its own last result
        included, and does not join the lineage."""
        if self._output_mode() == "ask" and self._window is not None:
            start = self._source_dir if self._source_dir is not None else Path.home()
            picked = _dialog_path(self._window.create_file_dialog(
                webview.SAVE_DIALOG, directory=str(start), save_filename=filename,
                file_types=file_types,
            ))
            if not picked:
                raise _Cancelled()
            candidate = Path(picked)
            if candidate.suffix.lower() != suffix:
                candidate = candidate.with_name(candidate.name + suffix)
            if not fresh:
                self.output_paths_this_lineage.add(candidate)
            return candidate

        out_dir = self._output_dir()
        candidate = out_dir / filename
        if (fresh or candidate not in self.output_paths_this_lineage) and candidate.exists():
            candidate = output_paths.resolve_collision(out_dir, filename)
        if not fresh:
            self.output_paths_this_lineage.add(candidate)
        return candidate

    def _resolve_output_folder(self) -> Path:
        """Folder for a job that writes several files (Split into files,
        Pages to pictures). A folder dialog with "ask each time"."""
        if self._output_mode() == "ask" and self._window is not None:
            start = self._source_dir if self._source_dir is not None else Path.home()
            picked = _dialog_path(self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=str(start)))
            if not picked:
                raise _Cancelled()
            return Path(picked)
        return self._output_dir()

    def _commit(self, out_path: Path, produce, password: str | None) -> bytes:
        """Runs produce(temp path) and moves the finished file to
        out_path in one step. The temp file sits beside the target, so
        the move never crosses to another drive. With a password the file
        is encrypted before the move. Returns the bytes of the result
        WITHOUT encryption (the next working document). On any failure
        nothing is left behind and out_path is as it was."""
        token = uuid.uuid4().hex[:8]
        tmp = out_path.with_name(f"~carmen-{token}.tmp")
        tmp_enc = out_path.with_name(f"~carmen-{token}-p.tmp")
        try:
            try:
                produce(str(tmp))
                plain = tmp.read_bytes()
                final = tmp
                if password:
                    pdf_ops.encrypt_pdf(str(tmp), str(tmp_enc), password)
                    final = tmp_enc
            except PermissionError as e:
                raise OutputError(
                    f"Nothing can be saved in the folder {out_path.parent}. "
                    "Choose another place in Settings > Preferences."
                ) from e
            try:
                os.replace(final, out_path)
            except PermissionError as e:
                raise OutputError(FILE_BUSY_MESSAGE) from e
            except OSError as e:
                raise OutputError(f"The file could not be saved: {e.strerror or e}") from e
            return plain
        finally:
            for leftover in (tmp, tmp_enc):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass

    def _result(self, text: str, out_path: Path | None, out_dir: Path | None = None, **extra) -> dict:
        """The answer for a finished job: a plain line plus what "Open
        file" and "Open folder" need."""
        folder = out_dir if out_dir is not None else out_path.parent
        if out_path is not None:
            self._produced.add(str(out_path))
            where = f'Saved as "{out_path.name}" in the folder "{folder.name}".'
        else:
            where = f'Saved in the folder "{folder.name}".'
        self._produced.add(str(folder))
        note = " The result keeps the password." if (self._password and out_path is not None) else ""
        return {
            "ok": True,
            "message": f"{text} {where}{note}".strip(),
            "output_path": str(out_path) if out_path is not None else None,
            "output_dir": str(folder),
            **extra,
        }

    def _materialize_current_doc(self, name: str = "working.pdf") -> str:
        """Writes the in-memory current document to a real temp file --
        pdf_ops.py's pikepdf-based functions need an actual file path."""
        path = self.session_dir / name
        self.doc.save(str(path))
        return str(path)

    def _forget_working_copy(self) -> None:
        """The temp copy the pikepdf tools read from is deleted as soon
        as the job is over. For a password-protected file that copy is
        not encrypted, so it must not lie in the temp folder for the
        whole session."""
        try:
            (self.session_dir / "working.pdf").unlink(missing_ok=True)
        except OSError:
            pass

    def _adopt_bytes(self, plain: bytes, out_path: Path) -> None:
        """After a tool writes its result, that result becomes the new
        current document so the next tool the user picks continues from
        it -- e.g. Compress then Rotate acts on the compressed file."""
        self._set_working_doc(fitz.open(stream=plain, filetype="pdf"))
        self._base_bytes = plain
        self.original_path = str(out_path)
        self.original_name = out_path.name
        self.edit_dirty = False

    def _run_file_tool(self, filename: str, produce, password="keep") -> Path:
        """The common path of the tools that turn the current document
        into one new file: pick the target, write, adopt the result."""
        if password == "keep":
            password = self._password
        out_path = self._resolve_output_path(filename)
        plain = self._commit(out_path, produce, password)
        self._adopt_bytes(plain, out_path)
        return out_path

    def _changed_copy(self, change) -> tuple[bytes, object]:
        """Runs change(copy) on a copy of the open document and returns
        (the changed document as bytes, what change returned). The open
        document is not touched, so a failure half way changes nothing,
        and a wrong input is refused before any Save As window opens."""
        copy = fitz.open(stream=self.doc.tobytes(), filetype="pdf")
        try:
            answer = change(copy)
            return copy.tobytes(**pdf_ops.fitz_save_options(copy)), answer
        finally:
            copy.close()

    def _run_doc_tool(self, change, filename: str | None = None) -> tuple[Path, object]:
        """The common path of the tools that change pages with PyMuPDF:
        change a copy, write it as the result, make it the open document."""
        data, answer = self._changed_copy(change)
        out_path = self._run_file_tool(filename or self.original_name, lambda tmp: Path(tmp).write_bytes(data))
        return out_path, answer

    def _pages_or_all(self, page_spec: str) -> list[int] | None:
        """'' = all pages (None), else the pages typed like 1,3,5-8."""
        if not (page_spec or "").strip():
            return None
        return pdf_ops.parse_page_indices(page_spec, self.doc.page_count)

    def _preview_png(self, change, page_index: int) -> dict:
        """One page of the open document as it would look after
        change(copy), as a PNG. Nothing is saved or kept."""
        # Only that one page is copied: a long scan would take seconds
        # to copy whole, and the picture is asked for while typing.
        page_index = max(0, min(int(page_index), self.doc.page_count - 1))
        copy = fitz.open()
        try:
            copy.insert_pdf(self.doc, from_page=page_index, to_page=page_index)
            change(copy)
            page = copy[0]
            zoom = min(2.0, 900 / max(page.rect.width, page.rect.height))
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            return {"ok": True, "page": page_index, "width": pix.width, "height": pix.height,
                    "data": base64.b64encode(pix.tobytes("png")).decode("ascii")}
        finally:
            copy.close()

    def _require_document(self) -> dict | None:
        if self.doc is None:
            return {"ok": False, "error": "No document loaded."}
        return None

    def _input_folder(self, paths: list[str]) -> Path | None:
        """Folder of the first input file that is a real file of the
        user (not a dropped copy in the session temp folder)."""
        for p in paths:
            parent = Path(p).parent
            if parent != self.session_dir:
                return parent
        return None

    # --- merge (its own multi-file input, not "the current document") ------

    def browse_files_for_merge(self) -> dict:
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, file_types=("PDF files (*.pdf)",), allow_multiple=True,
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "paths": list(paths)}

    @_job
    def run_merge(self, paths: list[str], mode: str = "join", reverse_second: bool = False) -> dict:
        """mode "join": one file after the other. mode "alternate": two
        files, the fronts and the backs of a two-sided paper, mixed page
        by page."""
        if not paths or len(paths) < 2:
            return {"ok": False, "error": "Choose at least two PDFs to merge."}
        if mode not in ("join", "alternate"):
            return {"ok": False, "error": "Unknown way to merge."}
        if mode == "alternate" and len(paths) != 2:
            return {"ok": False, "error": "Fronts and backs need two PDFs: the fronts first, then the backs."}

        # Merge always starts a fresh lineage -- its input is its own
        # explicit file list, not "the current document".
        previous = (self.output_paths_this_lineage, self._source_dir)
        self.output_paths_this_lineage = set()
        self._source_dir = self._input_folder(paths)
        counted = {}

        def produce(tmp):
            if mode == "alternate":
                counted["pages"] = pdf_ops.interleave_pdfs(paths[0], paths[1], tmp, bool(reverse_second),
                                                           progress=self._set_progress)
            else:
                counted["pages"] = pdf_ops.merge_pdfs(paths, tmp, progress=self._set_progress)

        try:
            out_path = self._resolve_output_path("merged.pdf")
            plain = self._commit(out_path, produce, None)
        except Exception:
            self.output_paths_this_lineage, self._source_dir = previous
            raise
        self._password = None
        self._adopt_bytes(plain, out_path)
        text = (f"Fronts and backs put together: {counted['pages']} pages." if mode == "alternate"
                else f"Merged {len(paths)} PDFs into {counted['pages']} pages.")
        return self._result(text, out_path, page_count=counted["pages"])

    # --- pictures to PDF (its own multi-file input too) ---------------------

    def browse_images(self) -> dict:
        pattern = ";".join(f"*{ext}" for ext in pdf_ops.IMAGE_EXTENSIONS)
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, file_types=(f"Pictures ({pattern})",), allow_multiple=True,
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "paths": list(paths)}

    @_job
    def run_images_to_pdf(self, paths: list[str], page_size: str = "a4") -> dict:
        if not paths:
            return {"ok": False, "error": "Choose at least one picture."}

        previous = (self.output_paths_this_lineage, self._source_dir)
        self.output_paths_this_lineage = set()
        self._source_dir = self._input_folder(paths)
        counted = {}

        def produce(tmp):
            counted["pages"] = pdf_ops.images_to_pdf(paths, tmp, page_size, progress=self._set_progress)

        try:
            out_path = self._resolve_output_path("pictures.pdf")
            plain = self._commit(out_path, produce, None)
        except Exception:
            self.output_paths_this_lineage, self._source_dir = previous
            raise
        self._password = None
        self._adopt_bytes(plain, out_path)
        pages = counted["pages"]
        return self._result(f"Made a PDF of {pages} page{'' if pages == 1 else 's'}.", out_path, page_count=pages)

    # --- split / extract -----------------------------------------------

    @_job
    def run_split(self, mode: str, page_spec: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing

        groups = pdf_ops.parse_page_groups(page_spec, self.doc.page_count)
        src_path = self._materialize_current_doc()
        stem = Path(self.original_name).stem

        if mode == "split":
            # Split-into-files produces several parts at once (not "the
            # current document" to chain further tools onto), so this
            # checks all of them together against a single adjusted
            # stem -- a collision on any one part bumps the whole
            # group's stem, keeping "stem_part1.pdf", "stem_part2.pdf",
            # ... consistent with each other.
            out_dir = self._resolve_output_folder()
            work_dir = Path(tempfile.mkdtemp(prefix="split_", dir=self.session_dir))
            try:
                parts = pdf_ops.split_into_files(src_path, groups, work_dir, stem)
                results = self._write_parts(parts, out_dir, stem)
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)
            return self._result(f"Made {len(results)} file{'' if len(results) == 1 else 's'}.", None, out_dir,
                                output_paths=[str(p) for p in results])

        # The new file is written beside; the open PDF stays the open
        # one, as with Split into files, so a second Extract takes its
        # pages from the same file.
        out_path = self._resolve_output_path(f"{stem}_extracted.pdf", fresh=True)
        self._commit(out_path,
                     lambda tmp: pdf_ops.extract_pages(src_path, pdf_ops.flatten_groups(groups), tmp),
                     self._password)
        return self._result("Pages extracted.", out_path, page_count=self.doc.page_count)

    def _write_parts(self, parts: list[Path], out_dir: Path, stem: str) -> list[Path]:
        """Moves finished part files ("<stem>_part1.pdf", ...) into the
        output folder. All parts share one name: when any "..._partN.pdf"
        is already there, the whole set gets "<stem> (1)_part1.pdf" and so
        on, so the parts of one job always belong together and nothing
        that was there is replaced."""
        safe_stem = stem
        bump = 1
        while any((out_dir / f"{safe_stem}_part{i}.pdf").exists() for i in range(1, len(parts) + 1)):
            safe_stem = f"{stem} ({bump})"
            bump += 1
        results = []
        for number, part in enumerate(parts, start=1):
            self._set_progress(f"File {number} of {len(parts)}")
            target = out_dir / f"{safe_stem}_part{number}.pdf"
            self._commit(target, lambda tmp, part=part: shutil.copyfile(part, tmp), self._password)
            self._produced.add(str(target))
            results.append(target)
        return results

    @_job
    def run_split_by_size(self, max_mb: float) -> dict:
        """Parts not bigger than max_mb megabytes each, for an email
        limit. The open PDF stays as it is."""
        missing = self._require_document()
        if missing:
            return missing
        try:
            max_mb = float(max_mb)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Type the largest size of one part in MB, like 10."}
        if not pdf_ops.MIN_PART_MB <= max_mb <= pdf_ops.MAX_PART_MB:
            return {"ok": False, "error": "Type the largest size of one part in MB, like 10."}
        max_bytes = int(max_mb * 1024 * 1024)
        if self._password:
            max_bytes -= 4096  # room for what the password adds to each part
        src_path = self._materialize_current_doc()
        stem = Path(self.original_name).stem
        out_dir = self._resolve_output_folder()
        work_dir = Path(tempfile.mkdtemp(prefix="split_", dir=self.session_dir))
        try:
            parts, too_big = pdf_ops.split_by_size(src_path, max_bytes, work_dir, stem, progress=self._set_progress)
            results = self._write_parts(parts, out_dir, stem)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
        n = len(results)
        if n == 1 and not too_big:
            text = f"The whole PDF is not bigger than {max_mb:g} MB. Made 1 file."
        else:
            text = f"Made {n} file{'' if n == 1 else 's'}, each not bigger than {max_mb:g} MB."
        if too_big:
            text = (f"Made {n} file{'' if n == 1 else 's'}. {too_big} of them {'is' if too_big == 1 else 'are'} "
                    f"bigger than {max_mb:g} MB: one page alone is bigger. Compress the PDF first.")
        return self._result(text, None, out_dir, output_paths=[str(p) for p in results], too_big=too_big)

    @_job
    def run_split_in_half(self, direction: str, page_spec: str = "") -> dict:
        """Two pages on one sheet -> two pages. The result is one new
        PDF and becomes the open document."""
        missing = self._require_document()
        if missing:
            return missing
        pages = self._pages_or_all(page_spec)
        stem = Path(self.original_name).stem
        out_path, count = self._run_doc_tool(
            lambda copy: page_tools.split_in_half(copy, pages, direction), f"{stem}_halves.pdf")
        return self._result(f"Pages cut in half. The PDF now has {count} pages.", out_path, page_count=count)

    # --- reorder ---------------------------------------------------------

    @_job
    def run_reorder(self, new_order: list[int]) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        src_path = self._materialize_current_doc()
        out_path = self._run_file_tool(self.original_name,
                                       lambda tmp: pdf_ops.reorder_pages(src_path, new_order, tmp))
        return self._result("Pages put in the new order.", out_path)

    # --- delete ------------------------------------------------------------

    @_job
    def run_delete(self, page_spec: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        indices = pdf_ops.parse_page_indices(page_spec, self.doc.page_count)
        src_path = self._materialize_current_doc()
        out_path = self._run_file_tool(self.original_name,
                                       lambda tmp: pdf_ops.delete_pages(src_path, indices, tmp))
        return self._result(f"Deleted {pdf_ops.count_of(len(indices), 'page')}.", out_path, page_count=self.doc.page_count)

    # --- rotate ------------------------------------------------------------

    @_job
    def run_rotate(self, page_spec: str, degrees: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        indices = None
        if page_spec.strip():
            indices = pdf_ops.parse_page_indices(page_spec, self.doc.page_count)
        src_path = self._materialize_current_doc()
        out_path = self._run_file_tool(self.original_name,
                                       lambda tmp: pdf_ops.rotate_pages(src_path, indices, degrees, tmp))
        what = "all pages" if indices is None else pdf_ops.count_of(len(indices), "page")
        return self._result(f"Rotated {what} by {degrees}°.", out_path)

    # --- compress ----------------------------------------------------------

    @_job
    def run_compress(self, preset: str, grayscale: bool = False) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        src_path = self._materialize_current_doc()
        sizes = {}

        def produce(tmp):
            sizes.update(pdf_ops.compress_pdf(src_path, tmp, preset=preset, progress=self._set_progress,
                                              grayscale=bool(grayscale)))

        out_path = self._run_file_tool(self.original_name, produce)
        before = pdf_ops.size_text(sizes["original_size"])
        after = pdf_ops.size_text(sizes["compressed_size"])
        if sizes["compressed_size"] >= sizes["original_size"]:
            text = f"This file could not be made smaller ({before})."
        else:
            text = f"From {before} down to {after}."
        return self._result(text, out_path, original_size=sizes["original_size"],
                            compressed_size=sizes["compressed_size"])

    def stop_job(self) -> dict:
        """The Stop button of a long job. Not a job itself: it must work
        while the job holds the lock."""
        self._stop_asked = True
        return {"ok": True}

    @_job
    def run_compress_to_size(self, max_mb: float, grayscale: bool = False) -> dict:
        """Pro. The file not bigger than max_mb megabytes, with the best
        picture quality that fits (see pdf_ops.compress_to_size). When
        it cannot be reached the smallest result is kept, and Split by
        size is offered."""
        blocked = self._require_pro("Compress to a size is") or self._require_document()
        if blocked:
            return blocked
        try:
            max_mb = float(max_mb)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Type the largest size in MB, like 5."}
        if not pdf_ops.MIN_PART_MB <= max_mb <= pdf_ops.MAX_PART_MB:
            return {"ok": False, "error": "Type the largest size in MB, like 5."}
        max_bytes = int(max_mb * 1024 * 1024)
        if self._password:
            max_bytes -= 4096  # room for what the password adds
        self._stop_asked = False
        src_path = self._materialize_current_doc()
        work_dir = Path(tempfile.mkdtemp(prefix="compress_", dir=self.session_dir))
        try:
            sizes = pdf_ops.compress_to_size(src_path, max_bytes, work_dir, progress=self._set_progress,
                                             grayscale=bool(grayscale), should_stop=lambda: self._stop_asked)
            before = pdf_ops.size_text(sizes["original_size"])
            if sizes["best"] is None:
                if sizes["reached"]:
                    text = f"This file is already not bigger than {max_mb:g} MB ({before}). Nothing was changed."
                else:
                    text = (f"This file could not be made smaller ({before}): it has no pictures that can be "
                            "made smaller. Use Split by size to send it in parts.")
                return {"ok": True, "message": text, "output_path": None, "output_dir": None,
                        "unchanged": True, "offer_split": not sizes["reached"], "max_mb": max_mb}
            best = sizes["best"]
            out_path = self._run_file_tool(self.original_name, lambda tmp: shutil.copyfile(best, tmp))
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
        after = pdf_ops.size_text(sizes["compressed_size"])
        if sizes["reached"]:
            text = f"From {before} down to {after}: not bigger than {max_mb:g} MB."
        else:
            text = (f"Could not get it down to {max_mb:g} MB. The smallest is {after} (from {before}); "
                    "it is saved. Text and drawings cannot be made smaller. Use Split by size to send it in parts.")
        return self._result(text, out_path, original_size=sizes["original_size"],
                            compressed_size=sizes["compressed_size"], reached=sizes["reached"],
                            offer_split=not sizes["reached"], max_mb=max_mb)

    # --- pages to pictures ---------------------------------------------------

    @_job
    def run_export_images(self, fmt: str, dpi: int, page_spec: str = "") -> dict:
        missing = self._require_document()
        if missing:
            return missing
        if page_spec.strip():
            indices = pdf_ops.parse_page_indices(page_spec, self.doc.page_count)
        else:
            indices = list(range(self.doc.page_count))
        src_path = self._materialize_current_doc()
        stem = Path(self.original_name).stem

        if fmt not in pdf_ops.EXPORT_FORMATS:
            return {"ok": False, "error": "Choose PNG, JPG or TIFF."}
        if int(dpi) not in pdf_ops.EXPORT_DPI_CHOICES:
            return {"ok": False, "error": "Choose 72, 150 or 300 dpi."}
        # Many files: they go into a folder of their own, a new one each time.
        out_dir = self._new_folder(f"{stem} pages")
        try:
            files = pdf_ops.export_page_images(src_path, indices, out_dir, stem, fmt, int(dpi),
                                               progress=self._set_progress)
        except Exception:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise
        for f in files:
            self._produced.add(str(f))
        n = len(files)
        kind = {"tif": "TIFF"}.get(fmt, fmt.upper())
        return self._result(f"Made {n} picture{'' if n == 1 else 's'} ({kind}).", None, out_dir,
                            output_paths=[str(f) for f in files])

    def _new_folder(self, name: str) -> Path:
        """A new folder of its own for a job that writes many files."""
        base = self._resolve_output_folder()
        out_dir = base / name
        counter = 1
        while out_dir.exists():
            out_dir = base / f"{name} ({counter})"
            counter += 1
        try:
            out_dir.mkdir(parents=True)
        except OSError as e:
            raise OutputError(f"Nothing can be saved in the folder {base}. "
                              "Choose another place in Settings > Preferences.") from e
        return out_dir

    @_job
    def run_export_text(self) -> dict:
        """All the text of the open PDF as one .txt file."""
        missing = self._require_document()
        if missing:
            return missing
        src_path = self._materialize_current_doc()
        stem = Path(self.original_name).stem
        # Read first: a scan has no text, and that is said before any
        # Save As window opens.
        draft = self.session_dir / "text.txt"
        try:
            counted = pdf_ops.extract_text(src_path, str(draft), progress=self._set_progress)
            out_path = self._resolve_output_path(f"{stem}.txt", ".txt", ("Text files (*.txt)",), fresh=True)
            # not a PDF: no password is put on it, and it does not become the open document
            self._commit(out_path, lambda tmp: shutil.copyfile(draft, tmp), None)
        finally:
            draft.unlink(missing_ok=True)
        note = ""
        if counted["pages_with_text"] < counted["pages"]:
            empty = counted["pages"] - counted["pages_with_text"]
            note = f" {empty} page{'' if empty == 1 else 's'} had no text (scans are pictures)."
        answer = self._result(f"Text of {counted['pages_with_text']} page"
                              f"{'' if counted['pages_with_text'] == 1 else 's'} saved.{note}", out_path)
        if self._password:
            answer["message"] = answer["message"].replace(" The result keeps the password.",
                                                          " The text file has no password.")
        return answer

    @_job
    def run_export_embedded_images(self, page_spec: str = "") -> dict:
        """The pictures stored inside the pages, as picture files."""
        missing = self._require_document()
        if missing:
            return missing
        indices = self._pages_or_all(page_spec)
        if indices is None:
            indices = list(range(self.doc.page_count))
        src_path = self._materialize_current_doc()
        stem = Path(self.original_name).stem
        out_dir = self._new_folder(f"{stem} pictures")
        try:
            files = pdf_ops.extract_images(src_path, indices, out_dir, stem, progress=self._set_progress)
        except Exception:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise
        for f in files:
            self._produced.add(str(f))
        n = len(files)
        return self._result(f"Saved {n} picture{'' if n == 1 else 's'} from inside the PDF.", None, out_dir,
                            output_paths=[str(f) for f in files])

    # --- page numbers, header and footer --------------------------------------------

    def _header_footer_change(self, options: dict, pages, total: int | None = None):
        options = options if isinstance(options, dict) else {}
        position = options.get("number_position") or None

        def change(copy):
            return page_tools.add_header_footer(
                copy, pages,
                number_position=position,
                number_style=options.get("number_style", "n"),
                start=options.get("start", 1),
                header_text=str(options.get("header_text") or ""),
                header_align=options.get("header_align", "center"),
                footer_text=str(options.get("footer_text") or ""),
                footer_align=options.get("footer_align", "center"),
                font_size=options.get("font_size", 10),
                total=total,
            )
        return change

    @_job
    def run_header_footer(self, options: dict) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        pages = self._pages_or_all((options or {}).get("pages", "") if isinstance(options, dict) else "")
        out_path, count = self._run_doc_tool(self._header_footer_change(options, pages))
        return self._result(f"Written on {count} page{'' if count == 1 else 's'}.", out_path)

    @_serial
    def preview_header_footer(self, options: dict, page_index: int = 0) -> dict:
        """How one page would look. The numbers are those of the real
        job: the page keeps its place among the chosen pages."""
        missing = self._require_document()
        if missing:
            return missing
        options = dict(options) if isinstance(options, dict) else {}
        pages = self._pages_or_all(options.get("pages", ""))
        chosen = pages if pages is not None else list(range(self.doc.page_count))
        page_index = int(page_index)
        if page_index not in chosen:
            page_index = chosen[0]
        # one page is cut out for the picture: give it the number and
        # the total it has in the whole document
        start = options.get("start", 1)
        try:
            start = int(start)
        except (TypeError, ValueError):
            start = 1
        place = chosen.index(page_index)
        total = start + len(chosen) - 1
        change = self._header_footer_change({**options, "start": start + place}, None, total)
        return self._preview_png(change, page_index)

    # --- watermark (Pro) -------------------------------------------------------------

    def _watermark_change(self, options: dict, pages):
        options = options if isinstance(options, dict) else {}
        image = None
        if options.get("image"):
            try:
                image = base64.b64decode(options["image"])
            except Exception:
                raise pdf_ops.PdfOpsError("This picture could not be read.") from None
        try:
            opacity = float(options.get("opacity", 30)) / 100
        except (TypeError, ValueError):
            raise pdf_ops.PdfOpsError("The strength must be a number.") from None

        def change(copy):
            return page_tools.add_watermark(
                copy, pages,
                text="" if image else str(options.get("text") or ""),
                image_bytes=image,
                diagonal=bool(options.get("diagonal", True)),
                size=options.get("size", "medium"),
                opacity=opacity,
                color=options.get("color", "grey"),
            )
        return change

    @_job
    def run_watermark(self, options: dict) -> dict:
        blocked = self._require_pro("Watermark is") or self._require_document()
        if blocked:
            return blocked
        pages = self._pages_or_all((options or {}).get("pages", "") if isinstance(options, dict) else "")
        out_path, count = self._run_doc_tool(self._watermark_change(options, pages))
        return self._result(f"Watermark put on {count} page{'' if count == 1 else 's'}.", out_path)

    @_serial
    def preview_watermark(self, options: dict, page_index: int = 0) -> dict:
        blocked = self._require_pro("Watermark is") or self._require_document()
        if blocked:
            return blocked
        pages = self._pages_or_all((options or {}).get("pages", "") if isinstance(options, dict) else "")
        if pages is not None and int(page_index) not in pages:
            page_index = pages[0]
        return self._preview_png(self._watermark_change(options, None), page_index)

    # --- flatten ----------------------------------------------------------------------

    @_serial
    def get_flatten_info(self) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        fields, notes = page_tools.count_fields_and_notes(self.doc)
        return {"ok": True, "fields": fields, "notes": notes}

    @_job
    def run_flatten(self) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        out_path, counted = self._run_doc_tool(page_tools.flatten)
        parts = []
        if counted["fields"]:
            parts.append(f"{counted['fields']} form field{'' if counted['fields'] == 1 else 's'}")
        if counted["notes"]:
            parts.append(f"{counted['notes']} note{'' if counted['notes'] == 1 else 's'} or mark"
                         f"{'' if counted['notes'] == 1 else 's'}")
        return self._result(f"Flattened: {' and '.join(parts)} made part of the page.", out_path, **counted)

    # --- crop --------------------------------------------------------------------------

    @_job
    def run_crop(self, mode: str, box: list[float] | None = None, page_spec: str = "") -> dict:
        """mode "box": the box drawn on the preview, as parts (0 to 1)
        of the page. mode "auto": the white edge of each page is cut
        off. page_spec '' = all pages."""
        missing = self._require_document()
        if missing:
            return missing
        if mode not in ("box", "auto"):
            return {"ok": False, "error": "Unknown way to crop."}
        pages = self._pages_or_all(page_spec)
        if mode == "box":
            out_path, count = self._run_doc_tool(lambda copy: page_tools.crop_pages(copy, pages, box))
            return self._result(f"Cropped {count} page{'' if count == 1 else 's'}.", out_path)

        def change(copy):
            counted = page_tools.trim_margins(copy, pages)
            if not counted["changed"]:
                raise pdf_ops.PdfOpsError("No white edge was found to cut off. Nothing was changed.")
            return counted

        out_path, counted = self._run_doc_tool(change)
        text = f"White edge cut off on {counted['changed']} page{'' if counted['changed'] == 1 else 's'}."
        if counted["unchanged"]:
            text += f" {counted['unchanged']} left as {'it was' if counted['unchanged'] == 1 else 'they were'}."
        return self._result(text, out_path, **counted)

    # --- sign ---------------------------------------------------------------------------
    # Free: ONE saved signature, plus a date and typed text. Pro: more
    # signatures, initials and stamps. The rule is kept here, not only
    # on the screen.

    def _mark_is_free(self, mark: dict, marks: list[dict]) -> bool:
        first_signature = next((m for m in marks if m["kind"] == "signature"), None)
        return first_signature is not None and mark["id"] == first_signature["id"]

    @_serial
    def sign_list(self) -> dict:
        pro = license_mod.pro_allowed()
        marks = sign_store.list_marks()
        out = []
        for mark in marks:
            try:
                data = sign_store.read_mark(mark["id"])
            except sign_store.SignStoreError:
                continue
            out.append({**mark, "locked": not (pro or self._mark_is_free(mark, marks)),
                        "data": base64.b64encode(data).decode("ascii")})
        return {"ok": True, "marks": out, "pro": pro, "can_undo": self._removed_mark is not None}

    @_serial
    def sign_add(self, kind: str, base64_data: str, clear_white: bool = False) -> dict:
        """Saves a drawn or loaded picture for next time."""
        if kind not in sign_store.KINDS:
            return {"ok": False, "error": "Unknown kind of mark."}
        marks = sign_store.list_marks()
        needs_pro = kind != "signature" or any(m["kind"] == "signature" for m in marks)
        if needs_pro:
            what = {"signature": "A second saved signature is", "initials": "Saved initials are",
                    "stamp": "A saved stamp is"}[kind]
            blocked = self._require_pro(what)
            if blocked:
                return blocked
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "This picture could not be read."}
        mark = sign_store.add_mark(kind, raw, bool(clear_white))
        return {"ok": True, "id": mark["id"]}

    @_serial
    def sign_delete(self, mark_id: str) -> dict:
        self._removed_mark = sign_store.delete_mark(mark_id)
        return {"ok": True}

    @_serial
    def sign_undo_delete(self) -> dict:
        if self._removed_mark is None:
            return {"ok": False, "error": "There is nothing to put back."}
        sign_store.restore_mark(self._removed_mark)
        self._removed_mark = None
        return {"ok": True}

    def _apply_sign_op(self, copy: fitz.Document, op: dict, pictures: dict) -> None:
        try:
            kind = op["op"]
            index = int(op["page"])
            if index < 0 or index >= copy.page_count:
                raise pdf_ops.PdfOpsError(f"Page {index + 1} is not in this document.")
            if kind == "mark":
                mark_id = op["id"]
                if mark_id not in pictures:
                    pictures[mark_id] = [sign_store.read_mark(mark_id), 0]
                data, xref = pictures[mark_id]
                pictures[mark_id][1] = page_tools.place_picture(
                    copy[index], op["x0"], op["y0"], op["x1"], op["y1"],
                    image_bytes=None if xref else data, xref=xref)
            elif kind == "text":
                edit_ops.add_text(copy, index, op["x"], op["y"], op["text"], op.get("font_size", 12),
                                  _hex_to_rgb01(op.get("color")) or (0, 0, 0),
                                  op.get("font_family", "Helvetica"), bool(op.get("bold")), bool(op.get("italic")))
            else:
                raise pdf_ops.PdfOpsError("One of the things on the page is of an unknown kind.")
        except (pdf_ops.PdfOpsError, edit_ops.EditOpsError, sign_store.SignStoreError):
            raise
        except (KeyError, TypeError, ValueError) as e:
            raise pdf_ops.PdfOpsError("One of the things on the page could not be read.") from e

    @_job
    def sign_apply(self, ops: list[dict]) -> dict:
        """Writes the placed signatures, stamps, dates and texts into
        the pages and saves, as one step: all of them or none."""
        missing = self._require_document()
        if missing:
            return missing
        ops = [op for op in (ops or []) if isinstance(op, dict)]
        if not ops:
            return {"ok": False, "error": "Put a signature, a date or a text on the page first."}
        marks = sign_store.list_marks()
        by_id = {m["id"]: m for m in marks}
        for op in ops:
            if op.get("op") != "mark":
                continue
            mark = by_id.get(op.get("id"))
            if mark is None:
                return {"ok": False, "error": "A saved picture on the page is not there any more. Take it off the page."}
            if not self._mark_is_free(mark, marks):
                what = {"signature": "More than one saved signature is", "initials": "Saved initials are",
                        "stamp": "A saved stamp is"}[mark["kind"]]
                blocked = self._require_pro(what)
                if blocked:
                    return blocked

        def change(copy):
            pictures: dict = {}
            for number, op in enumerate(ops, start=1):
                self._set_progress(f"{number} of {len(ops)}")
                self._apply_sign_op(copy, op, pictures)
            return len(ops)

        out_path, count = self._run_doc_tool(change)
        return self._result("Signed and saved.", out_path, applied=count)

    # --- document details ------------------------------------------------------

    DETAIL_KEYS = ("title", "author", "subject", "keywords")

    @_serial
    def get_document_details(self) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        meta = self.doc.metadata or {}
        return {"ok": True, **{k: meta.get(k) or "" for k in self.DETAIL_KEYS}}

    @_job
    def run_set_details(self, title: str, author: str, subject: str, keywords: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        new = {"title": title, "author": author, "subject": subject, "keywords": keywords}
        snapshot = self.doc.tobytes()

        def produce(tmp):
            copy = fitz.open(stream=snapshot, filetype="pdf")
            try:
                meta = dict(copy.metadata or {})
                for key in self.DETAIL_KEYS:
                    meta[key] = (new[key] or "").strip()
                meta.pop("format", None)
                meta.pop("encryption", None)
                copy.set_metadata(meta)
                # A second, older copy of the details (XMP) would still
                # show the old title in some readers.
                copy.del_xml_metadata()
                copy.save(tmp, **pdf_ops.fitz_save_options(copy))
            finally:
                copy.close()

        out_path = self._run_file_tool(self.original_name, produce)
        return self._result("Document details changed.", out_path)

    # --- password ---------------------------------------------------------------

    @_job
    def run_add_password(self, password: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        password = pdf_ops.check_new_password(password)
        src_path = self._materialize_current_doc()
        had_one = bool(self._password)
        out_path = self._run_file_tool(self.original_name, lambda tmp: shutil.copyfile(src_path, tmp),
                                       password=password)
        self._password = password
        text = "The password was changed." if had_one else "This PDF now asks for the password when it is opened."
        return self._result(text, out_path)

    @_job
    def run_remove_password(self, password: str) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        if not self._password:
            return {"ok": False, "error": "This file has no password."}
        if (password or "") != self._password:
            return {"ok": False, "error": WRONG_PASSWORD_MESSAGE}
        src_path = self._materialize_current_doc()
        out_path = self._run_file_tool(self.original_name, lambda tmp: shutil.copyfile(src_path, tmp),
                                       password=None)
        self._password = None
        return self._result("The password was removed.", out_path)

    # --- edit mode: page geometry -------------------------------------

    @_serial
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

    @_serial
    def get_page_sizes(self) -> dict:
        """All page sizes in one call, so the page view can lay out a
        long document without one call per page."""
        missing = self._require_document()
        if missing:
            return missing
        sizes = []
        for page in self.doc:
            sizes.append([page.rect.width, page.rect.height])
        return {"ok": True, "sizes": sizes}

    @_serial
    def get_text_spans(self, page_index: int) -> dict:
        """Existing text spans on the page (bbox/origin/size/color) for
        Edit mode's click-to-edit-existing-text feature."""
        missing = self._require_document()
        if missing:
            return missing
        return {"ok": True, "spans": edit_ops.get_text_spans(self.doc, page_index)}

    # --- edit mode: text / shapes / images ------------------------------

    def _edit_gate(self) -> dict | None:
        return self._require_pro() or self._require_document()

    @_serial
    def edit_add_text(self, page_index: int, x: float, y: float, text: str,
                       font_size: float, color: str, font_family: str = "Helvetica",
                       bold: bool = False, italic: bool = False) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.add_text(self.doc, page_index, x, y, text, font_size, _hex_to_rgb01(color) or (0, 0, 0),
                          font_family, bold, italic)
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_shape(self, page_index: int, shape_type: str, x0: float, y0: float, x1: float, y1: float,
                        stroke: str | None, fill: str | None, width: float) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        func = edit_ops.add_ellipse if shape_type == "ellipse" else edit_ops.add_rectangle
        func(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(stroke), _hex_to_rgb01(fill), width)
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_redaction(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            fill: str) -> dict:
        """One box: the text under it is removed and the box is filled.
        Used by Redact and by click-to-edit-existing-text."""
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.redact_area(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(fill) or (1, 1, 1))
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_erase_stroke(self, page_index: int, points: list[list[float]], brush_width: float,
                           fill: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        point_tuples = [(x, y) for x, y in points]
        edit_ops.erase_stroke(self.doc, page_index, point_tuples, brush_width, _hex_to_rgb01(fill) or (1, 1, 1))
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_image(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                        base64_data: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        try:
            raw = base64.b64decode(base64_data)
        except Exception:
            return {"ok": False, "error": "Could not read this image."}
        edit_ops.add_image(self.doc, page_index, x0, y0, x1, y1, raw)
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: highlight / strikeout / freehand --------------------

    @_serial
    def edit_add_highlight(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            color: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.add_highlight(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(color) or (1, 1, 0))
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_strikeout(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                            color: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.add_strikeout(self.doc, page_index, x0, y0, x1, y1, _hex_to_rgb01(color) or (1, 0, 0))
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_freehand(self, page_index: int, strokes: list[list[list[float]]],
                           color: str, width: float) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        point_strokes = [[(x, y) for x, y in stroke] for stroke in strokes]
        edit_ops.add_freehand_drawing(self.doc, page_index, point_strokes,
                                      _hex_to_rgb01(color) or (0, 0, 0), width)
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: all drawn objects in one step ---------------------------

    def _apply_op(self, op: dict) -> None:
        """One drawn object from the page view. Raises EditOpsError."""
        try:
            kind = op["op"]
            page = int(op["page"])
            if kind == "text":
                edit_ops.add_text(self.doc, page, op["x"], op["y"], op["text"], op.get("font_size", 14),
                                  _hex_to_rgb01(op.get("color")) or (0, 0, 0),
                                  op.get("font_family", "Helvetica"), bool(op.get("bold")), bool(op.get("italic")),
                                  op.get("angle", 0))
            elif kind == "shape":
                func = edit_ops.add_ellipse if op.get("shape") == "ellipse" else edit_ops.add_rectangle
                func(self.doc, page, op["x0"], op["y0"], op["x1"], op["y1"],
                     _hex_to_rgb01(op.get("stroke")), _hex_to_rgb01(op.get("fill")), op.get("width", 1.5))
            elif kind == "redaction":
                edit_ops.redact_area(self.doc, page, op["x0"], op["y0"], op["x1"], op["y1"],
                                     _hex_to_rgb01(op.get("fill")) or (1, 1, 1))
            elif kind == "erase":
                edit_ops.erase_stroke(self.doc, page, [(x, y) for x, y in op["points"]],
                                      op.get("brush_width", 12), _hex_to_rgb01(op.get("fill")) or (1, 1, 1))
            elif kind == "image":
                try:
                    raw = base64.b64decode(op["data"])
                except Exception:
                    raise edit_ops.EditOpsError("Could not read this image.") from None
                edit_ops.add_image(self.doc, page, op["x0"], op["y0"], op["x1"], op["y1"], raw)
            elif kind == "highlight":
                edit_ops.add_highlight(self.doc, page, op["x0"], op["y0"], op["x1"], op["y1"],
                                       _hex_to_rgb01(op.get("color")) or (1, 1, 0))
            elif kind == "strikeout":
                edit_ops.add_strikeout(self.doc, page, op["x0"], op["y0"], op["x1"], op["y1"],
                                       _hex_to_rgb01(op.get("color")) or (1, 0, 0))
            elif kind == "freehand":
                strokes = [[(x, y) for x, y in stroke] for stroke in op["strokes"]]
                edit_ops.add_freehand_drawing(self.doc, page, strokes,
                                              _hex_to_rgb01(op.get("color")) or (0, 0, 0), op.get("width", 2))
            else:
                raise edit_ops.EditOpsError("One of the objects on the page is of an unknown kind.")
        except edit_ops.EditOpsError:
            raise
        except (KeyError, TypeError, ValueError) as e:
            raise edit_ops.EditOpsError("One of the objects on the page could not be read.") from e

    @_job
    def edit_apply_batch(self, ops: list[dict]) -> dict:
        """Burns every drawn object into the document and saves, as ONE
        step. If any object fails, or the save fails, the document goes
        back to what it was before the call and nothing counts as
        applied: the objects stay on the page view and a second Save
        cannot write the first ones twice."""
        blocked = self._edit_gate()
        if blocked:
            return blocked
        ops = list(ops or [])
        snapshot = self.doc.tobytes()
        was_dirty = self.edit_dirty
        index = 0
        try:
            for index, op in enumerate(ops):
                self._set_progress(f"Object {index + 1} of {len(ops)}")
                self._apply_op(op)
            self._set_progress("Saving")
            out_path = self._save_working_doc()
        except Exception as e:
            self._set_working_doc(fitz.open(stream=snapshot, filetype="pdf"))
            self.edit_dirty = was_dirty
            answer = _answer_for(e)
            answer["applied"] = 0
            if index < len(ops) and not isinstance(e, (OutputError, _Cancelled)):
                answer["failed_index"] = index
                answer["failed_page"] = ops[index].get("page") if isinstance(ops[index], dict) else None
            return answer
        return self._result("Changes saved.", out_path, applied=len(ops))

    # --- edit mode: form fields -------------------------------------
    # Unlike the Fabric-based tools above, form fields are applied
    # immediately (not deferred to Save) -- once rendered, each is a
    # real interactive HTML input positioned over the page, not a
    # Fabric canvas object, so there's nothing to translate at Save
    # time. Save still persists whatever's already in self.doc either way.

    @_serial
    def get_form_fields(self, page_index: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        return {"ok": True, "fields": edit_ops.get_form_fields(self.doc, page_index)}

    @_serial
    def edit_fill_form_field(self, page_index: int, field_name: str, value, xref: int = 0) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.fill_form_field(self.doc, page_index, field_name, value, int(xref or 0))
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_add_form_field(self, page_index: int, field_type: str, x0: float, y0: float, x1: float, y1: float,
                             field_name: str, choices: list[str] | None = None) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.add_form_field(self.doc, page_index, field_type, x0, y0, x1, y1, field_name, choices)
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: links ---------------------------------------------
    # Same immediate-apply pattern as form fields (see above) -- links
    # are rendered as a real clickable overlay, not a Fabric object.

    @_serial
    def get_links(self, page_index: int) -> dict:
        missing = self._require_document()
        if missing:
            return missing
        return {"ok": True, "links": edit_ops.get_links(self.doc, page_index)}

    @_serial
    def edit_add_link(self, page_index: int, x0: float, y0: float, x1: float, y1: float,
                       kind: str, target) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.add_link(self.doc, page_index, x0, y0, x1, y1, kind, target)
        self.edit_dirty = True
        return {"ok": True}

    @_serial
    def edit_delete_link(self, page_index: int, x0: float, y0: float, x1: float, y1: float) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        edit_ops.delete_link_at(self.doc, page_index, x0, y0, x1, y1)
        self.edit_dirty = True
        return {"ok": True}

    # --- edit mode: find and replace ------------------------------------
    # Two steps: edit_find_count says how many matches there are and
    # whether the replace can be done without damage; the page asks the
    # user to confirm; edit_find_and_replace then does it.

    @_serial
    def edit_find_count(self, search_term: str, replacement: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        return {"ok": True, **edit_ops.check_replace(self.doc, search_term, replacement)}

    @_job
    def edit_find_and_replace(self, search_term: str, replacement: str) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        snapshot = self.doc.tobytes()
        try:
            changed = edit_ops.find_and_replace_all(self.doc, search_term, replacement)
        except Exception:
            # The check runs before anything is changed, but a failure
            # half way must not leave a half-replaced document either.
            self._set_working_doc(fitz.open(stream=snapshot, filetype="pdf"))
            raise
        if changed:
            self.edit_dirty = True
        return {"ok": True, "changed": changed}

    # --- edit mode: save/export --------------------------------------

    def _save_working_doc(self) -> Path:
        """Writes the working document as the result file. The document
        stays open and unchanged if the write fails."""
        out_path = self._resolve_output_path(self.original_name)
        snapshot = self.doc.tobytes()

        def produce(tmp):
            # Saved from a copy: cleaning up unused objects must not
            # touch the working document while the write can still fail.
            copy = fitz.open(stream=snapshot, filetype="pdf")
            try:
                copy.save(tmp, **pdf_ops.fitz_save_options(copy))
            finally:
                copy.close()

        plain = self._commit(out_path, produce, self._password)
        self._adopt_bytes(plain, out_path)
        return out_path

    @_job
    def discard_unsaved_changes(self) -> dict:
        """The user left the page editor without saving and agreed to
        lose the changes. Form fields, links and find and replace go
        into the working document at once, so "lose" has to be done
        here: the document goes back to how it was opened or last
        written. Not a Pro call: giving up changes is always allowed."""
        missing = self._require_document()
        if missing:
            return missing
        if self.edit_dirty and self._base_bytes is not None:
            self._set_working_doc(fitz.open(stream=self._base_bytes, filetype="pdf"))
        self.edit_dirty = False
        return {"ok": True}

    @_job
    def edit_save(self) -> dict:
        blocked = self._edit_gate()
        if blocked:
            return blocked
        out_path = self._save_working_doc()
        return self._result("Changes saved.", out_path)
