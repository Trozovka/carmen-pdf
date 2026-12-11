"""Entry point for Carmen PDF."""
import logging
import mimetypes
import os
import sys
import threading
from pathlib import Path

import webview

from app import license as license_mod
from app import window_size
from app.api import Api

log = logging.getLogger(__name__)


def _setup_logging() -> None:
    # Writes to the same per-user folder as activation.json, so there's
    # exactly one place to look. This exists because pywebview can fail
    # to initialize WebView2 (e.g. the Runtime is missing/broken on a
    # given machine) completely silently -- see
    # webview/platforms/edgechromium.py's on_webview_ready: a failed
    # init just calls logger.error(...) and returns, leaving the window
    # permanently blank with no exception and no visible error. Without
    # a configured log handler that message goes nowhere. A --noconsole
    # build has no console to see it in either way.
    log_path = license_mod.app_data_dir() / "app.log"
    logging.basicConfig(
        filename=str(log_path),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _warn_if_slow_to_load(loaded, timeout: float = 25.0) -> None:
    # `loaded` is a webview.event.Event (from window.events.loaded) --
    # it exposes the same .wait(timeout) interface as threading.Event.
    if loaded.wait(timeout):
        return
    log.error(
        "Main window did not finish loading within %ss -- most likely cause: "
        "the Microsoft Edge WebView2 Runtime is missing or broken on this machine.",
        timeout,
    )
    if os.name != "nt":
        return
    try:
        import ctypes
        log_path = license_mod.app_data_dir() / "app.log"
        ctypes.windll.user32.MessageBoxW(
            0,
            "Carmen PDF is taking much longer than expected to start.\n\n"
            "This usually means the Microsoft Edge WebView2 Runtime is missing "
            "or blocked on this computer.\n\n"
            "Try installing it from:\n"
            "https://developer.microsoft.com/microsoft-edge/webview2/\n\n"
            "If that doesn't fix it, send this log file to support:\n"
            f"{log_path}",
            "Carmen PDF - Slow Startup",
            0x30,  # MB_ICONWARNING
        )
    except Exception:
        log.exception("Failed to show the slow-startup warning dialog")


# pywebview serves the local web/ folder through an internal HTTP
# server (so relative imports/fetches behave like a normal http://
# origin rather than file://, which Chromium/WebView2 restricts for ES
# modules). It sets Content-Type via Python's mimetypes module, which
# on Windows can pull incorrect/missing entries from the registry for
# .js and especially .mjs (a newer extension many registries don't
# know about) -- a wrong MIME type makes WebView2 silently refuse to
# execute the script, which (since app.js imports pdf-view.js imports
# pdf.mjs) can take down the ENTIRE frontend: HTML/CSS still render
# fine, but no JS runs at all -- toolbar and Open button both do
# nothing. Registering these explicitly, before pywebview starts its
# server, removes the OS's mimetypes database as a variable entirely.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")


def _resource_path(*parts: str) -> Path:
    # PyInstaller bundles data (including web/) next to the .exe and
    # exposes that location as sys._MEIPASS at runtime; in normal
    # (non-packaged) runs it's just next to this file.
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    return base.joinpath(*parts)


# How long a save or another job may still run after the window was
# closed before the process is ended anyway.
MAX_WAIT_FOR_RUNNING_JOB_SECONDS = 120.0


def _exit_when_idle(api, grace: float = 4.0, max_wait: float = MAX_WAIT_FOR_RUNNING_JOB_SECONDS,
                    exit_fn=os._exit) -> None:
    """Ends the process `grace` seconds after the window closed, but not
    in the middle of a job: a save that is still writing is given up to
    `max_wait` seconds to finish first. Before 2.0.0 the process was
    killed after 4 seconds no matter what, which could cut a save of a
    large file in half."""
    import time
    time.sleep(grace)
    if api._lock.acquire(timeout=max_wait):
        api._lock.release()
        try:
            api.shutdown()  # closes the document and removes the session's temp folder
        except Exception:
            log.exception("tidying up at the end failed")
    else:
        # the folder is removed at the next start (Api.clean_old_sessions)
        log.error("A job was still running %ss after the window closed -- ending anyway.", max_wait)
    exit_fn(0)


def _force_exit_soon(api) -> None:
    # Safety net for a hung close: if something (a stalled WebView2/.NET
    # control, a non-daemon thread) prevents the process from exiting
    # normally once the window is closing, guarantee it dies anyway
    # rather than sitting there as "Not Responding". Harmless in the
    # normal case -- the process exits on its own well before this fires.
    threading.Thread(target=_exit_when_idle, args=(api,), daemon=True).start()


def _dev_show(window) -> None:
    """For the author's own screen pictures only: with the variable
    CARMEN_PDF_SHOW set (a tool name, or menu / howto / preferences /
    licence / suggest / about) the app opens straight on that screen.
    Unset = nothing happens."""
    what = os.environ.get("CARMEN_PDF_SHOW", "").strip().lower()
    if not what.isalpha():
        return

    def show():
        import time
        time.sleep(4)
        if what == "menu":
            js = "document.getElementById('settings-btn').click()"
        elif what in ("howto", "preferences", "licence", "suggest", "about"):
            js = f"document.querySelector('#settings-menu button[data-item={what}]').click()"
        else:
            js = f"document.querySelector('.tool-btn[data-tool={what}]').click()"
        try:
            window.evaluate_js(js)
        except Exception:
            log.exception("dev show failed")

    window.events.loaded += lambda: threading.Thread(target=show, daemon=True).start()


def main():
    _setup_logging()
    log.info("Starting Carmen PDF %s", getattr(sys, "frozen", False) and "(frozen)" or "(dev)")

    # A licence the server ended in an earlier session switches off now,
    # at the start, never in the middle of a session.
    ended_line = license_mod.begin_session()
    api = Api()
    api.start_notice = ended_line or ""
    threading.Thread(target=api.clean_old_sessions, daemon=True).start()
    # Free and Pro are one program: it always opens. The licence key is
    # entered inside the app (Settings > Licence), never at the door.
    log.info("licence status = %s", license_mod.status())
    # Renewal (30 days old or more) and the silent daily check run in the
    # background; they never block opening, saving or printing.
    license_mod.start_quiet_renewal()

    window_width, window_height = window_size.initial_size()
    log.info("window size = %s x %s", window_width, window_height)
    main_window = webview.create_window(
        "Carmen PDF",
        str(_resource_path("web", "index.html")),
        js_api=api,
        width=window_width,
        height=window_height,
        min_size=window_size.MIN_SIZE,
    )
    api.set_window(main_window)
    main_window.events.closing += lambda: _force_exit_soon(api)

    main_window.events.loaded += lambda: log.info("Main window loaded")
    # pywebview's own Event already exposes .wait()/.is_set() -- reuse it
    # directly as the watchdog's signal rather than wiring up a second one.
    watchdog_event = main_window.events.loaded

    _dev_show(main_window)

    watchdog = threading.Thread(target=_warn_if_slow_to_load, args=(watchdog_event,), daemon=True)
    watchdog.start()

    log.info("Calling webview.start()")
    if os.name == "nt":
        webview.start()
    else:
        # Linux: the window is drawn by Qt (QtWebEngine), packed with the
        # program; the icon is the Carmen icon.
        webview.start(gui="qt", icon=str(_resource_path("assets", "carmen-logo", "carmen-icon-512.png")))
    log.info("webview.start() returned -- shutting down")
    # Not in the middle of a job: wait for a running save first.
    if api._lock.acquire(timeout=MAX_WAIT_FOR_RUNNING_JOB_SECONDS):
        api._lock.release()
    api.shutdown()


if __name__ == "__main__":
    # Dispatch to the headless worker mode used for isolated network
    # calls (license verification, update checks) before touching any
    # GUI/window setup -- see app/net.py::run_worker_subprocess for why
    # these run in a completely separate process invocation rather than
    # a thread inside the main app.
    from app.net import WORKER_FLAG

    if len(sys.argv) > 2 and sys.argv[1] == WORKER_FLAG:
        from app.worker import run as run_worker
        sys.exit(run_worker(sys.argv[2], sys.argv[3:]))

    main()
