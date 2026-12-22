import random
import sys
from pathlib import Path

import fitz
import pikepdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def isolated_output_folder(tmp_path, monkeypatch):
    """Every test that writes tool output (run_merge, edit_save, etc.)
    goes through app.output_paths.get_output_dir(), which resolves
    against the real Documents folder by default -- autouse so no test
    ever touches the developer's actual filesystem or leaves files
    behind there. A test that wants to verify the real resolution
    behavior for a specific fake home can still call
    monkeypatch.setattr(output_paths.Path, "home", ...) itself; since
    that happens inside the test body (after this fixture already
    ran), it simply overrides this default for that one test."""
    from app import output_paths

    fake_home = tmp_path / "isolated_home"
    fake_home.mkdir()
    monkeypatch.setattr(output_paths.Path, "home", lambda: fake_home)
    # On Windows the app asks Windows itself for the Documents folder and
    # never looks at Path.home(): without this line a test run on Windows
    # writes into the real Documents folder (it did, once, 4 Dec 2026).
    monkeypatch.setattr(output_paths, "_known_documents_folder", lambda: None)
    # and a stand-in Documents folder set on the developer's computer
    # (see output_paths.DOCUMENTS_OVERRIDE_VARIABLE) must not leak in
    monkeypatch.delenv(output_paths.DOCUMENTS_OVERRIDE_VARIABLE, raising=False)


@pytest.fixture(autouse=True)
def windows_update_entry(monkeypatch):
    """The tests of the update check describe the Windows program, also
    when they run on Linux. tests/test_linux.py sets this back itself."""
    from app import update_check

    monkeypatch.setattr(update_check, "LINUX", False)


@pytest.fixture
def make_pdf(tmp_path):
    """Factory fixture: make_pdf(name, page_count) -> str path to a
    freshly created PDF with that many blank pages."""
    def _make(name: str, page_count: int) -> str:
        pdf = pikepdf.Pdf.new()
        for _ in range(page_count):
            pdf.add_blank_page(page_size=(200, 200))
        out = tmp_path / name
        pdf.save(out)
        return str(out)
    return _make


@pytest.fixture
def pdf_with_image(tmp_path):
    """A one-page PDF with a real, non-uniform embedded raster image
    large enough (800x600) for compress_pdf() to meaningfully shrink --
    a flat/uniform image would compress to near-nothing at any quality
    and defeat the "did it actually get smaller" checks."""
    img = Image.new("RGB", (800, 600))
    pixels = img.load()
    random.seed(1)
    for x in range(0, 800, 4):
        for y in range(0, 600, 4):
            color = (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
            for dx in range(4):
                for dy in range(4):
                    pixels[x + dx, y + dy] = color
    png_path = tmp_path / "source.png"
    img.save(png_path)

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(fitz.Rect(20, 20, 592, 500), filename=str(png_path))
    out = tmp_path / "with_image.pdf"
    doc.save(out)
    doc.close()
    return str(out)


@pytest.fixture(autouse=True)
def isolated_licence_folder(tmp_path, monkeypatch):
    """The licence and trial files go to a temp folder, never to the
    developer's own settings folder. A fresh folder = a fresh trial, so
    the Pro tools are allowed unless a test says otherwise."""
    from app import license as license_mod

    fake_dir = tmp_path / "isolated_appdata"
    fake_dir.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    # what an earlier test remembered about the clock does not carry over
    monkeypatch.setattr(license_mod, "_seen", None)
    monkeypatch.setattr(license_mod, "_clock_back", False)
