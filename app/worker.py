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
        from app.license import KeyRefused, LicenseError, _do_gumroad_request
        try:
            data = _do_gumroad_request(args[0] if args else "")
            print(json.dumps({"ok": True, "data": data}))
        except KeyRefused as e:
            print(json.dumps({"ok": False, "refused": True, "error": str(e), "server_text": e.server_text}))
        except LicenseError as e:
            print(json.dumps({"ok": False, "error": str(e)}))
        except Exception:
            print(json.dumps({"ok": False, "error": "The key could not be checked. Please try again."}))
        return 0

    if task == "shop-call":
        from app import licence_server
        path = args[0] if args else ""
        if path not in ("/api/activate", "/api/renew", "/api/release", "/api/check"):
            print(json.dumps({"ok": False, "error": "Unknown licence server call."}))
            return 0
        try:
            body = json.loads(args[1]) if len(args) > 1 else {}
            status, data = licence_server.post(path, body)
            print(json.dumps({"ok": True, "status": status, "data": data}))
        except Exception:
            print(json.dumps({"ok": False, "error": "unreachable"}))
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
