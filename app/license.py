"""
Gumroad license activation and single-device lock.

How it works (see README for the full writeup of what this does and
doesn't protect against):
  - First launch: user enters their license key, we call Gumroad's
    license verify API with increment_uses_count=true.
  - If Gumroad's returned "uses" count is 1, this is the first-ever
    activation of this key anywhere -> save a local activation record
    tying the key to a fingerprint of this machine.
  - If "uses" is already > 1, this key was already activated on a
    different device before -> refuse, tell the user plainly.
  - Every later launch: if the local record exists and matches this
    machine's fingerprint, skip the online check entirely (works fully
    offline). Only re-verify online if the local record is missing or
    doesn't match.
"""
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path

import requests

from app.net import HardTimeoutError, WorkerCallError, run_worker_subprocess

GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"

# Ceiling enforced on the isolated worker subprocess that actually makes
# this call -- see app/net.py for why it has to be a separate process
# (not just a thread) and app/worker.py for the subprocess entry point.
# Without this, a hung DNS lookup or an AV product suspending the
# process making the call left the activation screen frozen indefinitely
# with no way to recover short of force-closing the app.
VERIFY_HARD_TIMEOUT_SECONDS = 20

# Filled in once the Gumroad product exists — see README "Gumroad setup".
GUMROAD_PRODUCT_ID = "axdBgHZYRxhe_DwQrVCwog=="

# Owner's own activation, so the author does not have to buy from himself.
# The value is not kept in the source. It is read from the environment
# variable SPE_OWNER_KEY on the owner's own computer; when that is not set,
# this path is switched off.
OWNER_OVERRIDE_KEY = os.environ.get("SPE_OWNER_KEY", "")
# The same thing under the new name. Either variable works.
OWNER_OVERRIDE_KEY_KANTAN = os.environ.get("KANTAN_OWNER_KEY", "")

APP_DATA_FOLDER_NAME = "KantanPDF"
# The settings folder of Simple PDF Editor 1.x. Its licence and trial
# files are copied over once (see migrate_old_app_data) and the folder is
# left where it is.
OLD_APP_DATA_FOLDER_NAME = "SimplePdfEditor"
MIGRATED_MARKER = "migrated-from-simple-pdf-editor.txt"
ACTIVATION_FILENAME = "activation.json"

# Free and Pro in one program. Pro = the page editor (Edit). The other
# tools are free for good. Every new install gets all of Pro for
# TRIAL_DAYS, counted from the first start.
TRIAL_DAYS = 30
TRIAL_FILENAME = "trial.json"
BUY_URL = "https://trozovka.gumroad.com/l/simple-pdf-editor"
PRO_PRICE_TEXT = "USD 10, one payment"


class LicenseError(Exception):
    """User-facing licensing failure — message is safe to show as-is."""


def migrate_old_app_data(old_dir: Path, new_dir: Path) -> list[str]:
    """Copies the licence and the trial start date of Simple PDF Editor
    1.x into the Kantan PDF settings folder. Runs once: a marker file in
    the new folder says it is done. A file already in the new folder is
    never overwritten. The old folder is not changed. Returns the names
    of the files copied. Never raises."""
    copied: list[str] = []
    try:
        marker = new_dir / MIGRATED_MARKER
        if marker.exists():
            return copied
        if old_dir.is_dir():
            for name in (ACTIVATION_FILENAME, TRIAL_FILENAME):
                src, dst = old_dir / name, new_dir / name
                if src.is_file() and not dst.exists():
                    dst.write_bytes(src.read_bytes())
                    copied.append(name)
        marker.write_text("Settings of Simple PDF Editor were copied here once.\n", encoding="utf-8")
    except OSError:
        pass
    return copied


def app_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", str(Path.home())))
    else:
        base = Path.home() / ".config"
    d = base / APP_DATA_FOLDER_NAME
    d.mkdir(parents=True, exist_ok=True)
    migrate_old_app_data(base / OLD_APP_DATA_FOLDER_NAME, d)
    return d


def _activation_file() -> Path:
    return app_data_dir() / ACTIVATION_FILENAME


def get_machine_fingerprint() -> str:
    """
    Derived from the Windows install's MachineGuid, readable from the
    registry without admin rights. On non-Windows platforms (this app
    only ships for Windows) falls back to a MAC-address-derived value,
    purely so this module can be exercised during development.
    """
    if os.name == "nt":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            )
            raw, _ = winreg.QueryValueEx(key, "MachineGuid")
            winreg.CloseKey(key)
        except OSError:
            raw = f"fallback-{uuid.getnode()}"
    else:
        raw = f"dev-fallback-{uuid.getnode()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_activation() -> dict | None:
    f = _activation_file()
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_activation(license_key: str, fingerprint: str) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    _activation_file().write_text(json.dumps(data), encoding="utf-8")


def has_valid_local_activation() -> bool:
    """True if this machine already has a matching activation record —
    no internet needed. This is what makes every launch after the first
    work fully offline."""
    record = _load_activation()
    if not record:
        return False
    return record.get("fingerprint") == get_machine_fingerprint()


def _do_gumroad_request(license_key: str) -> dict:
    """The actual Gumroad HTTP call plus response validation. Runs
    inside the isolated worker subprocess in production (see
    verify_license_online / app/worker.py) -- kept as a standalone
    function so it's also directly unit-testable without spawning
    anything."""
    license_key = (license_key or "").strip()
    if not license_key:
        raise LicenseError("Please enter your license key.")

    try:
        resp = requests.post(
            GUMROAD_VERIFY_URL,
            data={
                "product_id": GUMROAD_PRODUCT_ID,
                "license_key": license_key,
                "increment_uses_count": "true",
            },
            timeout=15,
        )
    except requests.RequestException as e:
        raise LicenseError(
            "Could not reach the licence server to check your key. Check your internet "
            "connection and try again."
        ) from e

    try:
        data = resp.json()
    except ValueError as e:
        raise LicenseError("Unexpected answer from the licence server. Please try again.") from e

    if not data.get("success"):
        raise LicenseError(data.get("message") or "That license key isn't valid. Please check it and try again.")

    return data


def _verify_via_worker(license_key: str) -> dict:
    """Indirection point so tests can bypass the real subprocess spawn
    (see tests/test_license.py) while production always goes through
    the isolated worker -- see run_worker_subprocess for why."""
    return run_worker_subprocess("verify-license", [license_key], timeout=VERIFY_HARD_TIMEOUT_SECONDS)


def verify_license_online(license_key: str) -> dict:
    license_key = (license_key or "").strip()
    if not license_key:
        raise LicenseError("Please enter your license key.")

    try:
        result = _verify_via_worker(license_key)
    except HardTimeoutError as e:
        raise LicenseError(
            "Could not reach the licence server to check your key (timed out). This can "
            "happen when antivirus or security software holds up the internet "
            "connection. Check your connection and try again."
        ) from e
    except WorkerCallError as e:
        raise LicenseError(
            "Could not verify your license. Check your internet connection and try again."
        ) from e

    if not result.get("ok"):
        raise LicenseError(result.get("error") or "That license key isn't valid. Please check it and try again.")

    return result["data"]


def activate(license_key: str) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure.
    """
    license_key = (license_key or "").strip()

    for owner_key in (OWNER_OVERRIDE_KEY, OWNER_OVERRIDE_KEY_KANTAN):
        if owner_key and license_key and hmac.compare_digest(license_key, owner_key):
            # Owner bypass: no Gumroad call, no internet needed at all.
            _save_activation(license_key, get_machine_fingerprint())
            return

    data = verify_license_online(license_key)
    uses = data.get("uses", 1)

    if uses is not None and uses > 1:
        raise LicenseError(
            "This licence is already active on another computer. "
            "Buy another licence if you need it on a second computer."
        )

    _save_activation(license_key, get_machine_fingerprint())


def ensure_licensed() -> bool:
    """True if the app can proceed straight into the main window with no
    license prompt (valid local activation already on file)."""
    return has_valid_local_activation()


# --- Free / trial / Pro ---------------------------------------------------

def _trial_file() -> Path:
    return app_data_dir() / TRIAL_FILENAME


def trial_days_left(now: float | None = None) -> int:
    """Days of the free Pro trial still left on this computer. The first
    call writes the start date. A file that cannot be read or written
    counts as a trial that is over: the free tools still work."""
    now = time.time() if now is None else now
    f = _trial_file()
    started = None
    if f.is_file():
        try:
            started = float(json.loads(f.read_text(encoding="utf-8"))["started"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
    if started is None:
        try:
            f.write_text(json.dumps({"started": now}), encoding="utf-8")
        except OSError:
            return 0
        started = now
    if started > now:  # clock was set back
        return 0
    used_days = int((now - started) // 86400)
    return max(0, TRIAL_DAYS - used_days)


def status(now: float | None = None) -> dict:
    """{"plan": "pro" | "trial" | "free", "trial_days_left": int}.
    Never raises and never needs internet."""
    try:
        if has_valid_local_activation():
            return {"plan": "pro", "trial_days_left": 0}
        days = trial_days_left(now)
    except Exception:
        return {"plan": "free", "trial_days_left": 0}
    return {"plan": "trial" if days > 0 else "free", "trial_days_left": days}


def pro_allowed(now: float | None = None) -> bool:
    return status(now)["plan"] in ("pro", "trial")
