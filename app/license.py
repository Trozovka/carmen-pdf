"""
Licence activation and the device lock.

Two kinds of Pro key work:
  - Keys from the captainmunar.com shop (CP-XXXXX-XXXXX-XXXXX-XXXXX).
    They are checked by the licence server (see app/licence_server.py):
    the server answers with a signed licence (a token) for this computer,
    two computers per key. Every start checks the token offline. When it
    is 30 days old or more it is renewed quietly in the background; a
    refunded purchase is refused there and Pro switches off.
  - Older keys bought on Gumroad before the shop opened. They still
    activate the old way, below.

The older Gumroad path (see README for the full writeup of what this does
and doesn't protect against):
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
import logging
import os
import time
import uuid
from pathlib import Path

import threading

import requests

from app import licence_server
from app.net import HardTimeoutError, WorkerCallError, run_worker_subprocess

log = logging.getLogger(__name__)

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
OWNER_OVERRIDE_KEY_CARMEN = os.environ.get("CARMEN_OWNER_KEY", "")

APP_DATA_FOLDER_NAME = "CarmenPDF"
# The settings folders of the program under its older names: Kantan PDF
# 2.0 first, then Simple PDF Editor 1.x. The licence, the trial start
# date and the preferences are copied over once (see
# migrate_old_app_data) and the old folders are left where they are.
OLD_APP_DATA_FOLDER_NAMES = ("KantanPDF", "SimplePdfEditor")
MIGRATED_MARKER = "copied-from-older-version.txt"
ACTIVATION_FILENAME = "activation.json"
SETTINGS_FILENAME = "settings.json"

# Free and Pro in one program. Pro = the page editor (Edit). The other
# tools are free for good. Every new install gets all of Pro for
# TRIAL_DAYS, counted from the first start.
TRIAL_DAYS = 30
TRIAL_FILENAME = "trial.json"
BUY_URL = "https://captainmunar.com/carmen/#buy"
PRO_PRICE_TEXT = "USD 12, one payment"

# The licence server's name for this program and the first two letters
# of its shop keys.
SHOP_PRODUCT = "carmenpdf"
SHOP_KEY_PREFIX = "CP"
SHOP_PLATFORM = "windows"
UNREACHABLE_MESSAGE = (
    "Could not reach the licence server to check your key. Check your internet "
    "connection and try again."
)


class LicenseError(Exception):
    """User-facing licensing failure — message is safe to show as-is."""


INVALID_KEY_MESSAGE = "This key is not valid. Check it and try again."
NO_KEY_MESSAGE = "Type your licence key first."


class KeyRefused(LicenseError):
    """The key server answered that the key is not good. The user gets
    the program's own sentence; the server's sentence (in its own
    words and spelling) is kept in server_text for the log only."""

    def __init__(self, server_text: str = ""):
        super().__init__(INVALID_KEY_MESSAGE)
        self.server_text = server_text


def migrate_old_app_data(old_dirs, new_dir: Path) -> list[str]:
    """Copies the licence, the trial start date and the preferences of
    an older version into the Carmen PDF settings folder. old_dirs is
    one folder or several, newest first: each file is taken from the
    first folder that has it. Runs once: a marker file in the new folder
    says it is done. A file already in the new folder is never
    overwritten. The old folders are not changed. Returns the names of
    the files copied. Never raises."""
    if isinstance(old_dirs, Path):
        old_dirs = [old_dirs]
    copied: list[str] = []
    try:
        marker = new_dir / MIGRATED_MARKER
        if marker.exists():
            return copied
        for name in (ACTIVATION_FILENAME, TRIAL_FILENAME, SETTINGS_FILENAME):
            dst = new_dir / name
            if dst.exists():
                continue
            for old_dir in old_dirs:
                src = old_dir / name
                if src.is_file():
                    dst.write_bytes(src.read_bytes())
                    copied.append(name)
                    break
        marker.write_text("Settings of the older version were copied here once.\n", encoding="utf-8")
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
    migrate_old_app_data([base / name for name in OLD_APP_DATA_FOLDER_NAMES], d)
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


def _save_activation(license_key: str, fingerprint: str, token: str | None = None) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    if token:
        data["token"] = token
    _activation_file().write_text(json.dumps(data), encoding="utf-8")


def _remove_activation() -> None:
    try:
        _activation_file().unlink()
    except OSError:
        pass


def _token_payload(token, now: float | None = None) -> dict | None:
    """The token's contents when it is good for this program on this
    computer, None otherwise. PUBLIC_KEY_B64 is read at call time so
    tests can put in their own key."""
    now = time.time() if now is None else now
    return licence_server.check_token(
        token, SHOP_PRODUCT, get_machine_fingerprint(), now,
        public_b64=licence_server.PUBLIC_KEY_B64,
    )


def has_valid_local_activation() -> bool:
    """True if this machine already has a matching activation record —
    no internet needed. This is what makes every launch after the first
    work fully offline. A shop key needs a good signed token for this
    computer; an older Gumroad key or the owner key needs the computer's
    fingerprint to match."""
    record = _load_activation()
    if not record:
        return False
    if record.get("token") or licence_server.looks_like_shop_key(record.get("license_key", ""), SHOP_KEY_PREFIX):
        return _token_payload(record.get("token")) is not None
    return record.get("fingerprint") == get_machine_fingerprint()


def _do_gumroad_request(license_key: str) -> dict:
    """The actual Gumroad HTTP call plus response validation. Runs
    inside the isolated worker subprocess in production (see
    verify_license_online / app/worker.py) -- kept as a standalone
    function so it's also directly unit-testable without spawning
    anything."""
    license_key = (license_key or "").strip()
    if not license_key:
        raise LicenseError(NO_KEY_MESSAGE)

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
        raise KeyRefused(str(data.get("message") or ""))

    return data


def _verify_via_worker(license_key: str) -> dict:
    """Indirection point so tests can bypass the real subprocess spawn
    (see tests/test_license.py) while production always goes through
    the isolated worker -- see run_worker_subprocess for why."""
    return run_worker_subprocess("verify-license", [license_key], timeout=VERIFY_HARD_TIMEOUT_SECONDS)


def verify_license_online(license_key: str) -> dict:
    license_key = (license_key or "").strip()
    if not license_key:
        raise LicenseError(NO_KEY_MESSAGE)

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
            "The key could not be checked. Check your internet connection and try again."
        ) from e

    if not result.get("ok"):
        if result.get("refused"):
            # The server's own sentence goes to the log, never the key.
            said = str(result.get("server_text") or "").replace(license_key, "[key]")
            log.info("The key server did not accept the key. Its answer: %s", said[:300])
            raise LicenseError(INVALID_KEY_MESSAGE)
        raise LicenseError(result.get("error") or INVALID_KEY_MESSAGE)

    return result["data"]


def _shop_via_worker(path: str, body: dict) -> dict:
    """One call to the licence server, made in the isolated worker
    subprocess with the same hard time limit as the key check. Tests
    replace this function."""
    return run_worker_subprocess("shop-call", [path, json.dumps(body)], timeout=VERIFY_HARD_TIMEOUT_SECONDS)


def _activate_shop_key(license_key: str) -> None:
    fingerprint = get_machine_fingerprint()
    body = {"key": license_key, "mid": fingerprint, "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    try:
        result = _shop_via_worker("/api/activate", body)
    except HardTimeoutError as e:
        raise LicenseError(
            "Could not reach the licence server to check your key (timed out). This can "
            "happen when antivirus or security software holds up the internet "
            "connection. Check your connection and try again."
        ) from e
    except WorkerCallError as e:
        raise LicenseError(UNREACHABLE_MESSAGE) from e
    if not result.get("ok"):
        raise LicenseError(UNREACHABLE_MESSAGE)

    code = int(result.get("status") or 0)
    data = result.get("data") or {}
    token = data.get("token")
    if code == 200 and token and _token_payload(token) is not None:
        _save_activation(license_key, fingerprint, token)
        return
    message = str(data.get("message") or "").strip()
    if 400 <= code < 500 and message:
        # The server's sentences are written for the user already
        # ("This licence key is not valid for this product.", seats full).
        raise LicenseError(message[:300])
    log.info("Unexpected answer from the licence server: status %s", code)
    raise LicenseError("Unexpected answer from the licence server. Please try again.")


def activate(license_key: str) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure.
    """
    license_key = (license_key or "").strip()

    for owner_key in (OWNER_OVERRIDE_KEY, OWNER_OVERRIDE_KEY_KANTAN, OWNER_OVERRIDE_KEY_CARMEN):
        if owner_key and license_key and hmac.compare_digest(license_key, owner_key):
            # Owner bypass: no Gumroad call, no internet needed at all.
            _save_activation(license_key, get_machine_fingerprint())
            return

    if licence_server.looks_like_shop_key(license_key, SHOP_KEY_PREFIX):
        _activate_shop_key(license_key)
        return

    # An older key bought on Gumroad before the shop opened.
    data = verify_license_online(license_key)
    uses = data.get("uses", 1)

    if uses is not None and uses > 1:
        raise LicenseError(
            "This licence is already active on another computer. "
            "Buy another licence if you need it on a second computer."
        )

    _save_activation(license_key, get_machine_fingerprint())


def renew_quietly(now: float | None = None) -> str:
    """Renews a shop licence that is 30 days old or more. Returns what
    happened: "none" (nothing to do), "renewed", "removed" (the server
    said the purchase is no longer active or this computer was released:
    Pro switches off) or "error" (no answer: nothing changes, the token
    stays good until its end date)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record or not record.get("token"):
        return "none"
    token = record["token"]
    payload = _token_payload(token, now)
    if payload is not None and not licence_server.renew_due(payload, now):
        return "none"
    try:
        result = _shop_via_worker("/api/renew", {"token": token, "key": record.get("license_key", "")})
    except (HardTimeoutError, WorkerCallError):
        return "error"
    if not result.get("ok"):
        return "error"
    code = int(result.get("status") or 0)
    data = result.get("data") or {}
    new_token = data.get("token")
    if code == 200 and new_token and _token_payload(new_token, now) is not None:
        _save_activation(record.get("license_key", ""), get_machine_fingerprint(), new_token)
        return "renewed"
    message = str(data.get("message") or "").lower()
    if data.get("error") in ("revoked", "seat") or "no longer active" in message or "released" in message:
        _remove_activation()
        log.info("The licence server ended Pro on this computer (status %s)", code)
        return "removed"
    return "error"


def _renew_in_background() -> None:
    try:
        log.info("licence renewal: %s", renew_quietly())
    except Exception:
        log.exception("licence renewal failed")


def start_quiet_renewal() -> threading.Thread:
    """Runs renew_quietly in a background thread. Never blocks the
    window and never raises."""
    t = threading.Thread(target=_renew_in_background, daemon=True)
    t.start()
    return t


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
