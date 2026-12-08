"""
The user's saved signatures, initials and stamps: small PNG pictures in
the settings folder ("signatures" inside the same folder as the licence
file), with a list file beside them. Nothing here knows about Free and
Pro; app/api.py decides what may be saved and placed.

The pictures are plain files of this Windows user. They are not
protected by a password: whoever can use this Windows account can use
them. "Remove" deletes the file.
"""
import json
import time
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from app import license as license_mod

FOLDER_NAME = "signatures"
INDEX_FILENAME = "list.json"
KINDS = ("signature", "initials", "stamp")
MAX_MARKS = 20
MAX_SIDE = 1200          # pixels; a larger picture is made smaller
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_WHITE_FROM = 235        # this light and lighter becomes fully see-through
_SOLID_BELOW = 190       # this dark and darker stays fully solid


class SignStoreError(Exception):
    """User-facing failure: the message is safe to show as it is."""


def _folder() -> Path:
    d = license_mod.app_data_dir() / FOLDER_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_index() -> list[dict]:
    try:
        data = json.loads((_folder() / INDEX_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    marks = []
    for item in data if isinstance(data, list) else []:
        if (isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].isalnum()
                and item.get("kind") in KINDS and (_folder() / f"{item['id']}.png").is_file()):
            marks.append({"id": item["id"], "kind": item["kind"], "added": item.get("added", 0),
                          "width": item.get("width", 0), "height": item.get("height", 0)})
    return marks


def _write_index(marks: list[dict]) -> None:
    target = _folder() / INDEX_FILENAME
    tmp = target.with_name(INDEX_FILENAME + ".tmp")
    tmp.write_text(json.dumps(marks), encoding="utf-8")
    tmp.replace(target)


def list_marks() -> list[dict]:
    """Saved marks, oldest first: {"id", "kind", "added", "width", "height"}."""
    return _read_index()


def white_to_clear(img: Image.Image) -> Image.Image:
    """Paper white becomes see-through, ink stays. In between (the soft
    edge of a pen line) becomes partly see-through, so the line has no
    white rim on a coloured page."""
    rgba = img.convert("RGBA")
    light = rgba.convert("L")
    span = _WHITE_FROM - _SOLID_BELOW

    def alpha_for(v: int) -> int:
        if v >= _WHITE_FROM:
            return 0
        if v <= _SOLID_BELOW:
            return 255
        return int(255 * (_WHITE_FROM - v) / span)

    new_alpha = ImageChops.darker(rgba.split()[3], light.point(alpha_for))
    rgba.putalpha(new_alpha)
    return rgba


def clean_picture(image_bytes: bytes, clear_white: bool = False) -> bytes:
    """Any PNG or JPG -> the PNG that is saved: turned the right way up,
    white made see-through when asked, empty edges cut off, not larger
    than MAX_SIDE. Raises SignStoreError for a file that is no picture
    or is empty."""
    if not image_bytes or len(image_bytes) > MAX_UPLOAD_BYTES:
        raise SignStoreError("This picture could not be read.")
    try:
        with Image.open(BytesIO(image_bytes)) as opened:
            opened.load()
            img = ImageOps.exif_transpose(opened).convert("RGBA")
    except Exception as e:
        raise SignStoreError("This picture could not be read. Use a PNG or JPG file.") from e
    if clear_white:
        img = white_to_clear(img)
    box = img.split()[3].point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        raise SignStoreError("There is nothing in this picture. Draw or choose it again.")
    img = img.crop(box)
    if img.width < 4 or img.height < 4:
        raise SignStoreError("There is nothing in this picture. Draw or choose it again.")
    if max(img.size) > MAX_SIDE:
        scale = MAX_SIDE / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    out = BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def add_mark(kind: str, image_bytes: bytes, clear_white: bool = False) -> dict:
    if kind not in KINDS:
        raise SignStoreError("Unknown kind of mark.")
    marks = _read_index()
    if len(marks) >= MAX_MARKS:
        raise SignStoreError(f"There are {MAX_MARKS} saved pictures already. Remove one first.")
    data = clean_picture(image_bytes, clear_white)
    with Image.open(BytesIO(data)) as img:
        width, height = img.size
    mark = {"id": uuid.uuid4().hex[:12], "kind": kind, "added": int(time.time()), "width": width, "height": height}
    try:
        (_folder() / f"{mark['id']}.png").write_bytes(data)
        _write_index(marks + [mark])
    except OSError as e:
        raise SignStoreError("The picture could not be saved in the settings folder.") from e
    return mark


def read_mark(mark_id: str) -> bytes:
    if not isinstance(mark_id, str) or not mark_id.isalnum():
        raise SignStoreError("This saved picture is not there any more.")
    try:
        return (_folder() / f"{mark_id}.png").read_bytes()
    except OSError as e:
        raise SignStoreError("This saved picture is not there any more.") from e


def find_mark(mark_id: str) -> dict | None:
    return next((m for m in _read_index() if m["id"] == mark_id), None)


def delete_mark(mark_id: str) -> dict:
    """Removes the mark and its file. Returns what Undo needs to put it
    back: {"mark": ..., "position": n, "data": bytes}."""
    marks = _read_index()
    position = next((i for i, m in enumerate(marks) if m["id"] == mark_id), None)
    if position is None:
        raise SignStoreError("This saved picture is not there any more.")
    data = read_mark(mark_id)
    mark = marks.pop(position)
    try:
        _write_index(marks)
        (_folder() / f"{mark_id}.png").unlink(missing_ok=True)
    except OSError as e:
        raise SignStoreError("The picture could not be removed.") from e
    return {"mark": mark, "position": position, "data": data}


def restore_mark(removed: dict) -> dict:
    """Undo of delete_mark: same id, same place in the list."""
    mark, data = removed["mark"], removed["data"]
    marks = _read_index()
    if any(m["id"] == mark["id"] for m in marks):
        return mark
    try:
        (_folder() / f"{mark['id']}.png").write_bytes(data)
        marks.insert(min(removed.get("position", len(marks)), len(marks)), mark)
        _write_index(marks)
    except OSError as e:
        raise SignStoreError("The picture could not be put back.") from e
    return mark
