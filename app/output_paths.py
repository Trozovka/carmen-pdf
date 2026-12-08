"""
By default every tool writes into ONE shared output folder in the user's
real Documents folder (Preferences can change this to "beside the source
file" or "ask each time", see app/api.py) -- resolved via Windows' actual known-folder API
(SHGetKnownFolderPath), not just Path.home() / "Documents", since that
guess can be wrong under OneDrive-redirected or localized/moved
Documents folders. Deliberately outside the app's own install
directory (the installer creates it separately, see installer.iss),
so uninstalling or reinstalling the app never risks the user's edited
PDFs.

Since every tool now funnels into the same folder instead of a
subfolder next to each source file, the same filename can legitimately
collide between two unrelated source files (e.g. "report.pdf" edited
from two different folders on two different days). Callers use
resolve_collision() to get "name (1).pdf", "name (2).pdf", ... instead
of silently overwriting -- the same convention Windows Explorer itself
uses for copy conflicts.
"""
import ctypes
import os
import uuid
from pathlib import Path

OUTPUT_FOLDER_NAME = "Carmen PDF Output"
# The folders the program made under its older names (Kantan PDF 2.0,
# Simple PDF Editor 1.x). When one is already there the app keeps using
# it, so a user who upgrades finds old and new results in one place.
OLD_OUTPUT_FOLDER_NAMES = ("Kantan PDF Output", "Simple PDF Editor Output")

_FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _known_documents_folder() -> Path | None:
    """The real Windows Documents known-folder path -- None on any
    non-Windows platform, or if the lookup fails for any reason."""
    if os.name != "nt":
        return None
    try:
        guid = _GUID.from_buffer_copy(uuid.UUID(_FOLDERID_DOCUMENTS).bytes_le)
        path_ptr = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(  # type: ignore[attr-defined]
            ctypes.byref(guid), 0, None, ctypes.byref(path_ptr)
        )
        if result != 0 or not path_ptr.value:
            return None
        path = Path(path_ptr.value)
        ctypes.windll.ole32.CoTaskMemFree(path_ptr)  # type: ignore[attr-defined]
        return path
    except Exception:
        return None


# For the author's own checks of the packed program only: with this
# variable set to a folder that is there, that folder is used in place of
# Documents, so a test run never writes into the real Documents folder.
DOCUMENTS_OVERRIDE_VARIABLE = "CARMEN_PDF_DOCUMENTS"


def _documents_folder() -> Path:
    override = os.environ.get(DOCUMENTS_OVERRIDE_VARIABLE, "").strip()
    if override and os.path.isdir(override):
        return Path(override)
    return _known_documents_folder() or (Path.home() / "Documents")


def get_output_dir() -> Path:
    """Creates (if missing) and returns the one shared output folder
    every tool writes into."""
    base = _documents_folder()
    out_dir = base / OUTPUT_FOLDER_NAME
    if not out_dir.is_dir():
        for old_name in OLD_OUTPUT_FOLDER_NAMES:
            if (base / old_name).is_dir():
                return base / old_name
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def resolve_collision(out_dir: Path, filename: str) -> Path:
    """filename itself if free, otherwise the next free "name (1).ext",
    "name (2).ext", ... -- never silently overwrite an unrelated
    existing file with the same name."""
    candidate = out_dir / filename
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        candidate = out_dir / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1
