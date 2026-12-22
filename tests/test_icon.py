"""The December icon (two pages, white on red) is the one the program
shows: window and taskbar (the icon packed into the program file, and
on Linux the picture given to the window), About and the "new version
is ready" notice."""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
RED = (220, 68, 58)


def _is_red(rgb) -> bool:
    r, g, b = rgb[:3]
    return r > g + 100 and r > b + 100 and abs(r - RED[0]) < 40


def test_the_icon_pictures_are_the_red_one():
    small = Image.open(ROOT / "web" / "img" / "app-icon.png").convert("RGB")
    assert small.size == (128, 128)
    big = Image.open(ROOT / "assets" / "app-icon-512.png").convert("RGB")
    ico = Image.open(ROOT / "assets" / "app.ico")
    assert max(ico.size) >= 256, "the icon file has a large picture for the taskbar"
    ico = ico.convert("RGB")
    for name, im in (("web", small), ("512", big), ("ico", ico)):
        w, h = im.size
        assert _is_red(im.getpixel((w // 2, h // 10))), name       # the tile
        assert min(im.getpixel((w // 2 - w // 12, h // 2))) > 230, name  # the white page


def test_about_and_the_update_notice_show_the_icon():
    js = ROOT / "web" / "js"
    settings = (js / "settings.js").read_text(encoding="utf-8")
    about = settings[settings.index("export async function showAbout"):]
    assert 'src="img/app-icon.png"' in about
    modal = (js / "modal.js").read_text(encoding="utf-8")
    notice = modal[modal.index("export function updateNotice"):modal.index("export function confirmDialog")]
    assert 'src="img/app-icon.png"' in notice and "A new version is ready" in notice
    app = (js / "app.js").read_text(encoding="utf-8")
    update = app[app.index("async function checkForUpdates"):app.index("function removeStartupOverlay")]
    assert "updateNotice(" in update and "window.confirm" not in update
    assert 'href="img/app-icon.png"' in (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def test_window_and_installer_use_the_icon():
    assert 'icon=str(_resource_path("assets", "app-icon-512.png"))' in (ROOT / "main.py").read_text(encoding="utf-8")
    build = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "--icon assets\\app.ico" in build
    assert "SetupIconFile=assets\\app.ico" in (ROOT / "installer.iss").read_text(encoding="utf-8")
