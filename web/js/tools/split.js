import { emptyStateHtml, isDocumentLoaded, setStatus } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Split / Extract</div>
    <div class="panel-hint">Pull specific pages out of the current document.</div>
    <div class="panel-controls">
      <label><input type="radio" name="split-mode" value="extract" checked> Extract into one new PDF</label>
      <label><input type="radio" name="split-mode" value="split"> Split into separate files (one per comma group)</label>
    </div>
    <div class="panel-controls">
      <label for="split-pages">Pages (e.g. 1,3,5-8):</label>
      <input type="text" id="split-pages" placeholder="1,3,5-8">
      <button id="split-run-btn" class="primary-btn">Extract Pages</button>
    </div>
    <div id="split-status" class="status-message"></div>
    <div id="split-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml('No PDF loaded yet for Split / Extract.');
    return;
  }

  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#split-preview'));

  const runBtn = panelEl.querySelector('#split-run-btn');
  panelEl.querySelectorAll('input[name="split-mode"]').forEach((radio) => {
    radio.addEventListener('change', updateButtonLabel);
  });
  updateButtonLabel();

  runBtn.addEventListener('click', runSplit);
}

function updateButtonLabel() {
  const mode = panelRef.querySelector('input[name="split-mode"]:checked').value;
  panelRef.querySelector('#split-run-btn').textContent =
    mode === 'split' ? 'Split into Files' : 'Extract Pages';
}

async function runSplit() {
  const statusEl = panelRef.querySelector('#split-status');
  const runBtn = panelRef.querySelector('#split-run-btn');
  const mode = panelRef.querySelector('input[name="split-mode"]:checked').value;
  const pageSpec = panelRef.querySelector('#split-pages').value;

  runBtn.disabled = true;
  setStatus(statusEl, 'Working...');

  const result = await window.pywebview.api.run_split(mode, pageSpec);
  runBtn.disabled = false;

  if (!result.ok) {
    setStatus(statusEl, result.error, true);
    return;
  }
  if (mode === 'extract') {
    // notifyDocumentChanged() rebuilds this panel (its onDocumentChanged
    // is this same render()), which would wipe a status message set
    // beforehand -- so rebuild first, then set the message on the fresh element.
    await window.notifyDocumentChanged();
    setStatus(panelRef.querySelector('#split-status'), result.message);
  } else {
    setStatus(statusEl, result.message);
  }
}

export function init(registerTool) {
  registerTool('split', { activate: render, onDocumentChanged: render });
}
