"""First size of the window.

Windows has a setting "Text size" (Accessibility). The page inside the
window follows it: at 134 % everything is drawn a third bigger, so a
window of 1200 x 800 then shows no more than a 900 x 600 one. The window
opens bigger by the same factor, but never bigger than the screen.
"""
import os

BASE_WIDTH = 1200
BASE_HEIGHT = 800
MIN_SIZE = (900, 600)
# room for the window frame and a little of the desktop around it
SCREEN_MARGIN = 40


def fit(text_scale: int, work_width: int, work_height: int) -> tuple[int, int]:
    """Window size for a text size in percent on a screen whose free area
    (without the taskbar) is work_width x work_height."""
    factor = min(max(text_scale, 100), 225) / 100
    width, height = round(BASE_WIDTH * factor), round(BASE_HEIGHT * factor)
    if work_width > 0 and work_height > 0:
        width = min(width, work_width - SCREEN_MARGIN)
        height = min(height, work_height - SCREEN_MARGIN)
    return max(width, MIN_SIZE[0]), max(height, MIN_SIZE[1])


def _text_scale() -> int:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as key:
            value, _ = winreg.QueryValueEx(key, "TextScaleFactor")
        return int(value)
    except (ImportError, OSError, ValueError, TypeError):
        return 100


def _work_area() -> tuple[int, int]:
    try:
        import ctypes
        import ctypes.wintypes as wt
        rect = wt.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return rect.right - rect.left, rect.bottom - rect.top
    except (ImportError, AttributeError, OSError):
        pass
    return 0, 0


def initial_size() -> tuple[int, int]:
    if os.name != "nt":
        return BASE_WIDTH, BASE_HEIGHT
    return fit(_text_scale(), *_work_area())
