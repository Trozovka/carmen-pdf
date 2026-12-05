"""
Headless entry point for short-lived child processes that each make a
single blocking network call outside the running GUI process. See
app/net.py::run_worker_subprocess for why this exists.

Invoked as: <exe> --headless-worker <task> <task-args...>
Always prints exactly one JSON line to stdout: {"ok": bool, ...}.
"""
import json


def run(task: str, args: list[str]) -> int:
    if task == "verify-license":
        from app.license import LicenseError, _do_gumroad_request
        try:
            data = _do_gumroad_request(args[0] if args else "")
            print(json.dumps({"ok": True, "data": data}))
        except LicenseError as e:
            print(json.dumps({"ok": False, "error": str(e)}))
        except Exception as e:
            print(json.dumps({"ok": False, "error": f"Unexpected error verifying license: {e}"}))
        return 0

    if task == "check-update":
        from app.update_check import _fetch_manifest_entry
        try:
            entry = _fetch_manifest_entry(int(args[0]) if args else 10)
            print(json.dumps({"ok": True, "data": entry}))
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}))
        return 0

    print(json.dumps({"ok": False, "error": f"Unknown worker task: {task!r}"}))
    return 1
