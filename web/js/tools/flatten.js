// Flatten: filled form fields and notes become part of the page.
import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';
import { plural } from '../util.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Flatten</div>
    <div class="panel-hint">Makes filled form fields and notes (highlights, pen marks, text notes) part of the page.
      They look the same and can not be changed any more. Fill the form first, in Edit or in your PDF reader.</div>
    <div id="flatten-info" class="panel-fact"></div>
    <div class="panel-controls">
      <button id="flatten-run-btn" class="primary-btn" disabled>Flatten</button>
    </div>
    <div id="flatten-status" class="status-message"></div>
    <div id="flatten-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  panelEl.innerHTML = template();
  const info = await window.pywebview.api.get_flatten_info();
  const line = panelEl.querySelector('#flatten-info');
  const runBtn = panelEl.querySelector('#flatten-run-btn');
  if (info.ok && (info.fields || info.notes)) {
    const parts = [];
    if (info.fields) parts.push(plural(info.fields, 'form field'));
    if (info.notes) parts.push(`${info.notes} ${info.notes === 1 ? 'note or mark' : 'notes or marks'}`);
    line.textContent = `This PDF has ${parts.join(' and ')}.`;
    runBtn.disabled = false;
  } else {
    line.textContent = 'This PDF has no form fields and no notes or marks. There is nothing to flatten.';
  }
  runBtn.addEventListener('click', run);
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#flatten-preview'));
}

async function run() {
  const status = () => panelRef.querySelector('#flatten-status');
  const runBtn = panelRef.querySelector('#flatten-run-btn');
  runBtn.disabled = true;
  const result = await runJob(status(), 'Flattening', () => window.pywebview.api.run_flatten());
  if (runBtn.isConnected) runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('flatten', { activate: render, onDocumentChanged: render });
}
