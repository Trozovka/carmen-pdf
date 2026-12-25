"""Part F 9 of HQ's hand test (25 Dec 2026): a message must not push the
boxes under it down. Each tool page is drawn in a real browser engine at
the smallest window, with the real style sheet and the real setStatus;
what stands under the message line must keep its place when a long red
message, a short one, or the progress line comes and goes."""
import json
import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu --allow-file-access-from-files")
QtCore = pytest.importorskip("PyQt6.QtCore")
QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
QtWebEngineWidgets = pytest.importorskip("PyQt6.QtWebEngineWidgets")

from app import window_size  # noqa: E402

WEB = Path(__file__).resolve().parent.parent / "web"
LONG = ("Page 3: The text runs over the edge of the page. Make the box wider or the text shorter. "
        "Nothing was saved. Your changes are still on the page.")


def _templates() -> dict[str, str]:
    """tool name -> the page text of each tool that has a message line."""
    found = {}
    for js in sorted((WEB / "js" / "tools").glob("*.js")):
        for n, body in enumerate(re.findall(r"`([^`]*class=\"status-message\"[^`]*)`", js.read_text("utf-8"))):
            if "${" not in body:
                found[f"{js.stem}{n or ''}"] = body
    return found


PAGE_SCRIPT = r"""
import { setStatus, runJob } from './js/tool-helpers.js';
window.clearResult = () => {};
window.pywebview = { api: { get_progress: async () => ({ text: 'Page 3 of 40' }) } };
// measure only once the fonts and pictures are in: they change the layout
await new Promise((r) => (document.readyState === 'complete' ? r() : addEventListener('load', r)));
await Promise.all([...document.fonts].map((f) => f.load().catch(() => null)));
await document.fonts.ready;
const panel = document.getElementById('panel-test');
const results = {};
for (const [name, html] of Object.entries(TEMPLATES)) {
  panel.innerHTML = html;
  const lines = [...panel.querySelectorAll('.status-message')];
  const boxes = [...panel.querySelectorAll('input:not([type=hidden]):not(.hidden), select, textarea, button, div, span')];
  const place = () => boxes.map((b) => { const r = b.getBoundingClientRect(); return [r.left, r.top]; });
  const before = place();
  const moved = [];
  for (const line of lines) {
    for (const [text, isError] of [[LONG, true], ['Saved.', false], ['', false]]) {
      setStatus(line, text, isError);
      const now = place();
      boxes.forEach((b, i) => {
        if (line.contains(b) || b.contains(line)) return;
        if (now[i][0] !== before[i][0] || now[i][1] !== before[i][1]) moved.push(`${b.id || b.tagName} for "${text.slice(0, 20)}" in ${line.id}: ${before[i]} -> ${now[i]}`);
      });
      if (text === LONG && line.title !== LONG) moved.push(`${line.id}: no tooltip`);
    }
    let release;
    const job = runJob(line, 'Working', () => new Promise((r) => { release = r; }));
    await new Promise((r) => setTimeout(r, 400));
    const now = place();
    boxes.forEach((b, i) => {
      if (line.contains(b) || b.contains(line)) return;
      if (now[i][1] !== before[i][1]) moved.push(`${b.id || b.tagName} for the progress line in ${line.id}: ${before[i]} -> ${now[i]}`);
    });
    release({ ok: true });
    await job;
    setStatus(line, '');
  }
  results[name] = { lines: lines.length, boxes: boxes.length, moved: moved.slice(0, 3) };
}
document.title = 'done:' + JSON.stringify(results);
"""


def _measure(tmp_path) -> dict:
    page_html = (WEB / "index.html").read_text("utf-8")
    page_html = re.sub(r"<script\b[^>]*>.*?</script>", "", page_html, flags=re.S)
    page_html = page_html.replace("<head>", f'<head><base href="{WEB.as_uri()}/">', 1)
    page_html = page_html.replace(
        '<section class="tool-panel" id="panel-home"></section>',
        '<section class="tool-panel active" id="panel-test"></section>', 1)
    script = (f"const TEMPLATES = {json.dumps(_templates())};\nconst LONG = {json.dumps(LONG)};\n"
              + PAGE_SCRIPT.replace("import { setStatus, runJob } from './js/tool-helpers.js';", ""))
    page_html = page_html.replace(
        "</body>",
        "<script type=\"module\">import { setStatus, runJob } from './js/tool-helpers.js';\n"
        f"{script}</script></body>", 1)
    page = tmp_path / "page.html"
    page.write_text(page_html, "utf-8")

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["carmen-pdf-test"])
    view = QtWebEngineWidgets.QWebEngineView()
    view.resize(*window_size.MIN_SIZE)
    answer = {}

    def title_changed(title):
        if title.startswith("done:"):
            try:
                answer.update(json.loads(title[5:]))
            except ValueError:
                answer["unreadable answer"] = {"lines": 0, "boxes": 0, "moved": [title[:200]]}
            app.quit()

    view.titleChanged.connect(title_changed)
    QtCore.QTimer.singleShot(60000, app.quit)
    view.load(QtCore.QUrl.fromLocalFile(str(page)))
    view.show()
    app.exec()
    view.close()
    view.deleteLater()
    return answer


def test_a_message_does_not_move_the_boxes_under_it(tmp_path):
    results = _measure(tmp_path)
    assert {"edit", "split", "sign", "crop", "merge"} <= set(results), sorted(results)
    for name, facts in results.items():
        assert facts["lines"] >= 1 and facts["boxes"] >= 1, name
        assert facts["moved"] == [], (name, facts["moved"][:5])
