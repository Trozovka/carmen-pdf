"""
Checks a small public version manifest for a newer release.

The build repo is private, so a shipped .exe can't query GitHub's API for
its own latest release (that needs a token, and a token must never be put
in a program). https://github.com/Trozovka/app-versions is a
separate, small PUBLIC repo whose versions.json this polls instead, keyed
by this repo's name. Keep APP_VERSION (app/version.py) and that manifest's
"carmen-pdf" entry (older: "kantan-pdf", "simple-pdf-editor") in sync on each release -- see that repo's
README for the (manual, not yet CI-automated) update steps.
"""
import sys

import requests

from app.net import run_worker_subprocess
from app.version import APP_NAME, APP_VERSION

VERSIONS_MANIFEST_URL = "https://raw.githubusercontent.com/Trozovka/app-versions/main/versions.json"
MANIFEST_KEY = "carmen-pdf"
# The keys of the older names. Read, in this order, when the new key is
# not in the file yet.
OLD_MANIFEST_KEYS = ("kantan-pdf", "simple-pdf-editor")
# The Linux program asks only for its own entry ("carmen-pdf-linux"), so
# it never points to the Windows installer. While the file has no Linux
# entry there is no newer Linux version to tell about.
LINUX = sys.platform.startswith("linux")
LINUX_MANIFEST_KEY = MANIFEST_KEY + "-linux"

# Buffer above the requests-level timeout= passed to the worker, so the
# parent's subprocess.run() ceiling is always a little looser than the
# child's own socket timeout -- see app/net.py for why the parent's
# ceiling is what actually matters (a separate process, not a thread).
HARD_TIMEOUT_BUFFER_SECONDS = 5


def _parse_version(text: str) -> tuple[int, ...] | None:
    try:
        return tuple(int(part) for part in text.strip().split("."))
    except (ValueError, AttributeError):
        return None


def _fetch_manifest_entry(timeout: int) -> dict:
    """The actual manifest HTTP call plus parsing. Runs inside the
    isolated worker subprocess in production (see check_for_update /
    app/worker.py) -- kept as a standalone function so it's also
    directly unit-testable without spawning anything."""
    response = requests.get(
        VERSIONS_MANIFEST_URL,
        timeout=timeout,
        headers={"User-Agent": f"{APP_NAME.replace(' ', '')}-App"},
    )
    response.raise_for_status()
    manifest = response.json()
    if LINUX and LINUX_MANIFEST_KEY not in manifest:
        return {"version": APP_VERSION, "url": ""}
    keys = (LINUX_MANIFEST_KEY,) if LINUX else (MANIFEST_KEY, *OLD_MANIFEST_KEYS)
    key = next((k for k in keys if k in manifest), keys[0])
    entry = manifest[key]
    if _parse_version(entry["version"]) is None:
        raise ValueError(f"Unparseable version in manifest: {entry['version']!r}")
    return entry


def _check_via_worker(timeout: int) -> dict:
    """Indirection point so tests can bypass the real subprocess spawn
    (see tests/test_update_check.py) while production always goes
    through the isolated worker -- see run_worker_subprocess for why."""
    return run_worker_subprocess("check-update", [str(timeout)], timeout=timeout + HARD_TIMEOUT_BUFFER_SECONDS)


def check_for_update(timeout: int = 10) -> dict:
    """Single on-demand check -- never called on a timer.

    Returns {"status": "up_to_date" | "update_available" | "error",
             "latest_version": str | None, "url": str | None}.
    """
    try:
        result = _check_via_worker(timeout)
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or "worker failed")
        entry = result["data"]
        latest_version = entry["version"]
        url = entry["url"]
        latest = _parse_version(latest_version)
    except Exception:
        return {"status": "error", "latest_version": None, "url": None}

    current = _parse_version(APP_VERSION)
    if current is not None and latest > current:
        return {"status": "update_available", "latest_version": latest_version, "url": url}
    return {"status": "up_to_date", "latest_version": latest_version, "url": url}
