"""
Preferences: where results are saved, the default compress preset and the
Day / Night look. One small JSON file in the app's settings folder (the
same folder as the licence file). A missing or damaged file gives the
defaults; a wrong value is replaced by its default.
"""
import json

from app import license as license_mod

SETTINGS_FILENAME = "settings.json"

OUTPUT_MODES = ("app_folder", "beside_source", "ask")
COMPRESS_PRESETS = ("standard", "strong")
THEMES = ("day", "night")

DEFAULTS = {
    "output_mode": "app_folder",
    "compress_preset": "standard",
    "theme": "day",
}

_ALLOWED = {
    "output_mode": OUTPUT_MODES,
    "compress_preset": COMPRESS_PRESETS,
    "theme": THEMES,
}


def _file():
    return license_mod.app_data_dir() / SETTINGS_FILENAME


def _clean(data) -> dict:
    out = dict(DEFAULTS)
    if isinstance(data, dict):
        for key, allowed in _ALLOWED.items():
            if data.get(key) in allowed:
                out[key] = data[key]
    return out


def load() -> dict:
    try:
        return _clean(json.loads(_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(changes: dict) -> dict:
    """Merges `changes` into the saved preferences and returns the
    result. Unknown keys and wrong values are dropped. Raises OSError
    when the file cannot be written."""
    current = load()
    if isinstance(changes, dict):
        for key, allowed in _ALLOWED.items():
            if changes.get(key) in allowed:
                current[key] = changes[key]
    _file().write_text(json.dumps(current), encoding="utf-8")
    return current
