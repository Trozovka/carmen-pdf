"""
Screen pictures of the front end without starting the real program.

The front end is plain HTML, so it can be loaded in headless Microsoft
Edge with a small stand-in for the pywebview API (the STUB below) and a
made-up PDF. Each picture shows the page only, never the desktop.

    python tools/preview.py            # all scenes, Day and Night
    python tools/preview.py edit menu  # only these scenes

Run from WSL on the Windows laptop. Pictures go to
C:\\Users\\Public\\kantan-pdf-preview\\shots. This is a developer tool; it
is not part of the installed program. What it cannot show: the native
file dialogs, drag and drop from Explorer, and the real window frame.
"""
import base64
import http.server
import shutil
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
OUT = Path("/mnt/c/Users/Public/kantan-pdf-preview")
WIN_OUT = "C:\\Users\\Public\\kantan-pdf-preview"
EDGE = "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"

EXTRA = ""  # "&diag=1" adds a line with how many page pictures were drawn
PAGES = 40
SCENES = ["start", "open", "edit", "redact", "merge", "compress", "addpw", "details", "result",
          "preferences", "menu", "howto", "about", "licence", "password", "progress", "drawcheck"]


def sample_pdf() -> bytes:
    doc = fitz.open()
    for n in range(1, PAGES + 1):
        page = doc.new_page()  # A4
        page.insert_text((72, 90), f"Sample voyage report, page {n}", fontsize=20)
        page.insert_text((72, 130), "This is a made-up document for screen pictures.", fontsize=12)
        y = 170
        for line in range(1, 16):
            page.insert_text((72, y), f"Line {line}: cargo figures, times and remarks go here.", fontsize=11)
            y += 22
        page.insert_text((72, 540), "Passport number: N1234567", fontsize=12)
        page.draw_rect(fitz.Rect(72, 580, 520, 760), color=(0, 0.41, 0.36), width=1)
        page.insert_text((84, 604), "Table or picture area", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


STUB = r"""
// Stand-in for window.pywebview.api, for screen pictures only.
(function () {
  const q = new URLSearchParams(location.hash.slice(1));
  const scene = q.get('scene') || 'start';
  const theme = q.get('theme') || 'day';
  const withDoc = !['start', 'merge', 'password'].includes(scene);
  const PDF = '__PDF__';
  let prefs = { output_mode: 'app_folder', compress_preset: 'standard', theme };
  const ok = (extra) => Promise.resolve(Object.assign({ ok: true }, extra || {}));
  const never = () => new Promise(() => {});
  const api = {
    get_preferences: () => ok(Object.assign({ output_folder: 'C:\\Users\\You\\Documents\\Kantan PDF Output' }, prefs)),
    set_preferences: (c) => { prefs = Object.assign(prefs, c); return ok(prefs); },
    get_app_info: () => Promise.resolve({ name: 'Kantan PDF', version: '2.0.0' }),
    get_licence_status: () => Promise.resolve({ plan: q.get('plan') || 'trial', trial_days_left: 30, trial_days: 30,
      price: 'USD 10, one payment', buy_url: 'https://example.com' }),
    activate_licence: () => ok(),
    check_for_updates: () => Promise.resolve({ status: 'up_to_date' }),
    get_progress: () => ok({ text: scene === 'progress' ? 'Page 3 of __PAGES__' : '' }),
    get_document_info: () => Promise.resolve(withDoc
      ? { ok: true, loaded: true, name: 'voyage report.pdf', page_count: __PAGES__, has_password: scene === 'addpw' }
      : { ok: true, loaded: false }),
    get_document_bytes: () => ok({ data: PDF }),
    get_page_sizes: () => ok({ sizes: Array.from({ length: __PAGES__ }, () => [595, 842]) }),
    get_page_size: () => ok({ width: 595, height: 842 }),
    get_text_spans: () => ok({ spans: [] }),
    get_form_fields: () => ok({ fields: [] }),
    get_links: () => ok({ links: [] }),
    get_document_details: () => ok({ title: 'Voyage report', author: 'Master', subject: '', keywords: 'voyage, report' }),
    open_external_url: () => ok(),
    open_result: () => ok(),
    open_suggestion_mail: () => ok(),
    browse_pdf: () => Promise.resolve({ ok: false, needs_password: true, name: 'crew list.pdf' }),
    open_with_password: () => Promise.resolve({ ok: false, needs_password: true, wrong_password: true,
      error: 'That password is not right. Try again.' }),
    cancel_password_open: () => ok(),
    run_compress: () => (scene === 'progress' ? never() : ok({
      message: 'From 4.20 MB down to 1.35 MB. Saved as "voyage report.pdf" in the folder "Kantan PDF Output".',
      output_path: 'C:\\x\\voyage report.pdf', output_dir: 'C:\\x' })),
    edit_apply_batch: (ops) => { window.__ops = ops; return ok({
      message: 'Changes saved. Saved as "voyage report.pdf" in the folder "Kantan PDF Output".',
      output_path: 'C:\\x\\voyage report.pdf', output_dir: 'C:\\x', applied: ops.length }); },
    browse_files_for_merge: () => ok({ paths: ['C:\\papers\\port clearance.pdf', 'C:\\papers\\crew list <final>.pdf', 'C:\\papers\\stores.pdf'] }),
  };
  window.pywebview = { api };
  const note = (text) => {
    let box = document.getElementById('preview-errors');
    if (!box) {
      box = document.createElement('pre');
      box.id = 'preview-errors';
      box.style.cssText = 'position:fixed;left:0;bottom:0;z-index:9999;margin:0;padding:6px;background:#b00;color:#fff;font-size:11px;max-width:100vw;white-space:pre-wrap';
      document.documentElement.appendChild(box);
    }
    box.textContent += text + '\n';
  };
  window.addEventListener('error', (e) => note('error: ' + e.message + ' ' + (e.filename || '') + ':' + e.lineno));
  window.addEventListener('unhandledrejection', (e) => note('rejection: ' + (e.reason && e.reason.stack || e.reason)));
  const realError = console.error;
  console.error = (...a) => { note('console.error: ' + a.join(' ')); realError.apply(console, a); };
  const realWarn = console.warn;
  console.warn = (...a) => { note('warn: ' + a.join(' ')); realWarn.apply(console, a); };

  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const click = (sel) => { const el = document.querySelector(sel); if (el) el.click(); return el; };
  async function until(test, tries) {
    for (let i = 0; i < (tries || 100); i++) { if (test()) return true; await wait(50); }
    return false;
  }
  // The picture is taken when the page has finished loading. This
  // picture file is held back by the preview server for a few seconds,
  // so the scene below has time to be drawn first.
  document.addEventListener('DOMContentLoaded', () => {
    const hold = new Image();
    hold.src = '/hold.png';
    hold.style.display = 'none';
    document.body.appendChild(hold);
  });
  window.addEventListener('DOMContentLoaded', async () => {
    await until(() => !document.getElementById('startup-overlay'));
    if (withDoc) { await window.notifyDocumentChanged(); }
    const menuItems = ['howto', 'preferences', 'licence', 'about'];
    if (scene === 'menu') click('#settings-btn');
    else if (menuItems.includes(scene)) click('#settings-menu button[data-item=' + scene + ']');
    else if (scene === 'password') click('#open-file-btn'), await until(() => document.querySelector('#open-password')),
      (document.querySelector('#open-password').value = 'guess'), click('#open-password-ok');
    else if (scene === 'merge') { await window.switchTool('merge'); click('#merge-choose-btn'); }
    else if (scene === 'result' || scene === 'progress') {
      await window.switchTool('compress');
      await until(() => document.querySelector('#compress-run-btn'));
      click('#compress-run-btn');
    } else if (scene === 'edit' || scene === 'redact') {
      await window.switchTool(scene);
      await until(() => document.querySelector('.edit-page.ready'));
      if (scene === 'redact') window.__editDebug.addRedactBox(0, 88, 200, 320, 24);
    } else if (scene === 'drawcheck') {
      // Draws a redaction box with real mouse events, presses Save, and
      // writes on the picture what was sent to the backend.
      await window.switchTool('redact');
      await until(() => document.querySelector('.edit-page.ready .upper-canvas'));
      const canvas = document.querySelector('.edit-page.ready .upper-canvas');
      const r = canvas.getBoundingClientRect();
      const fire = (target, type, x, y) => target.dispatchEvent(new MouseEvent(type, {
        bubbles: true, cancelable: true, clientX: r.left + x, clientY: r.top + y, button: 0, buttons: 1 }));
      fire(canvas, 'mousedown', 90, 100);
      fire(document, 'mousemove', 200, 110);
      fire(document, 'mousemove', 400, 130);
      fire(document, 'mouseup', 400, 130);
      await wait(200);
      if (q.get('nosave')) { document.title = 'READY'; return; }
      note('objects on pages after drawing: ' + JSON.stringify(window.__editDebug.objectCounts()));
      click('#edit-save-btn');
      await until(() => window.__ops);
      await wait(1500);
      note('sent to backend in one call: ' + JSON.stringify(window.__ops));
      note('objects on pages after Save: ' + JSON.stringify(window.__editDebug.objectCounts()));
    } else if (!['start', 'open'].includes(scene)) await window.switchTool(scene);
    await wait(400);
    if (q.get('diag')) (await wait(3000), note('page pictures drawn: ' + document.querySelectorAll('.page-thumb-wrap.drawn, .edit-page.ready').length + ' of ' + document.querySelectorAll('.page-thumb-wrap, .edit-page').length));
    document.title = 'READY';
  });
})();
"""


def build() -> None:
    web_out = OUT / "web"
    if web_out.exists():
        shutil.rmtree(web_out)
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "web", web_out)
    stub = STUB.replace("__PDF__", base64.b64encode(sample_pdf()).decode("ascii")).replace("__PAGES__", str(PAGES))
    (web_out / "preview-stub.js").write_text(stub, encoding="utf-8")
    index = (web_out / "index.html").read_text(encoding="utf-8")
    marker = '<script src="vendor/fabric/fabric.min.js" defer></script>'
    assert marker in index
    (web_out / "preview.html").write_text(
        index.replace(
            marker,
            '<script src="preview-stub.js"></script>\n' + marker), encoding="utf-8")
    (OUT / "shots").mkdir(exist_ok=True)


HOLD_SECONDS = 6
PORT = 8765
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".mjs": "text/javascript"}

    def do_GET(self):
        if self.path.startswith("/hold.png"):
            time.sleep(HOLD_SECONDS)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(PNG_1X1)))
            self.end_headers()
            self.wfile.write(PNG_1X1)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


def serve() -> str:
    """Serves the copy of web/ from WSL, the way pywebview serves it in
    the real program (plain http, not file://). Returns the address
    Windows can reach."""
    handler = partial(Handler, directory=str(OUT / "web"))
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
    finally:
        probe.close()
    return f"http://{ip}:{PORT}"


def shoot(base: str, scene: str, theme: str, size: str = "1200,800", tag: str = "") -> Path:
    name = f"{scene}-{theme}{tag}.png"
    target = OUT / "shots" / name
    target.unlink(missing_ok=True)
    url = f"{base}/preview.html#scene={scene}&theme={theme}{EXTRA}"
    subprocess.run([
        EDGE, "--headless=new", f"--screenshot={WIN_OUT}\\shots\\{name}", f"--window-size={size}",
        "--no-first-run", "--disable-extensions", "--hide-scrollbars",
        f"--user-data-dir={WIN_OUT}\\edge-profile", url,
    ], check=False, capture_output=True, timeout=120)
    return target


if __name__ == "__main__":
    wanted = [a for a in sys.argv[1:] if a in SCENES] or SCENES
    build()
    address = serve()
    for scene in wanted:
        for theme in ("day", "night"):
            path = shoot(address, scene, theme)
            print(("ok   " if path.exists() else "FAIL ") + str(path))
