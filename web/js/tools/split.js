import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Split / Extract</div>
    <div class="panel-hint">Takes pages out of the PDF into new files. The open PDF keeps all its pages.</div>
    <div class="panel-controls">
      <label><input type="radio" name="split-mode" value="extract" checked> One new PDF with these pages</label>
      <label><input type="radio" name="split-mode" value="split"> Several PDFs, one for each part between commas</label>
    </div>
    <div class="panel-controls">
      <label for="split-pages">Pages</label>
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
    panelEl.innerHTML = emptyStateHtml();
    return;
  }

  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#split-preview'));

  panelEl.querySelectorAll('input[name="split-mode"]').forEach((radio) => {
    radio.addEventListener('change', updateButtonLabel);
  });
  updateButtonLabel();
  panelEl.querySelector('#split-run-btn').addEventListener('click', runSplit);
}

function updateButtonLabel() {
  const mode = panelRef.querySelector('input[name="split-mode"]:checked').value;
  panelRef.querySelector('#split-run-btn').textContent =
    mode === 'split' ? 'Split into Files' : 'Extract Pages';
}

async function runSplit() {
  const status = () => panelRef.querySelector('#split-status');
  const runBtn = panelRef.querySelector('#split-run-btn');
  const mode = panelRef.querySelector('input[name="split-mode"]:checked').value;
  const pageSpec = panelRef.querySelector('#split-pages').value;

  runBtn.disabled = true;
  const result = await runJob(status(), 'Working', () => window.pywebview.api.run_split(mode, pageSpec));
  runBtn.disabled = false;
  // Extract makes its result the open PDF; Split into files does not.
  await finishJob(result, status, { changedDocument: mode === 'extract' });
}

export function init(registerTool) {
  registerTool('split', { activate: render, onDocumentChanged: render });
}
