// Pages to pictures: each page of the open PDF saved as PNG or JPG.
import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Pages to pictures</div>
    <div class="panel-hint">Saves pages of the open PDF as picture files, one file for each page, in a folder of their own.</div>
    <div class="panel-controls">
      <label><input type="radio" name="export-format" value="png" checked> PNG (sharp text)</label>
      <label><input type="radio" name="export-format" value="jpg"> JPG (smaller files)</label>
      <label>Quality
        <select id="export-dpi">
          <option value="72">Screen (72 dpi)</option>
          <option value="150" selected>Good (150 dpi)</option>
          <option value="300">Print (300 dpi)</option>
        </select>
      </label>
    </div>
    <div class="panel-controls">
      <label for="export-pages">Pages</label>
      <input type="text" id="export-pages" placeholder="all pages">
      <button id="export-run-btn" class="primary-btn">Make pictures</button>
    </div>
    <div id="export-status" class="status-message"></div>
    <div id="export-preview"></div>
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
  await renderPageThumbnails(panelEl.querySelector('#export-preview'));
  panelEl.querySelector('#export-run-btn').addEventListener('click', run);
}

async function run() {
  const status = () => panelRef.querySelector('#export-status');
  const runBtn = panelRef.querySelector('#export-run-btn');
  const fmt = panelRef.querySelector('input[name="export-format"]:checked').value;
  const dpi = Number(panelRef.querySelector('#export-dpi').value);
  const pages = panelRef.querySelector('#export-pages').value;
  runBtn.disabled = true;
  const result = await runJob(status(), 'Making pictures', () => window.pywebview.api.run_export_images(fmt, dpi, pages));
  runBtn.disabled = false;
  await finishJob(result, status, { changedDocument: false });
}

export function init(registerTool) {
  registerTool('export', { activate: render, onDocumentChanged: render });
}
