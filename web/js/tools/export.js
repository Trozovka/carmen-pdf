// Export: pages as pictures, the text of the PDF, or the pictures stored inside it.
import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

const BUTTON_LABEL = { pages: 'Make pictures', text: 'Save text', inside: 'Save pictures' };

function template() {
  return `
    <div class="panel-heading">Export</div>
    <div class="panel-hint">Saves what is in the open PDF in another form. The PDF itself is not changed.</div>
    <div class="choice-list">
      <label><input type="radio" name="export-what" value="pages" checked> Each page as a picture</label>
      <label><input type="radio" name="export-what" value="text"> The text of the PDF, as one text file (.txt)</label>
      <label><input type="radio" name="export-what" value="inside"> The pictures inside the PDF, as they are stored</label>
    </div>
    <div class="panel-controls" id="export-picture-row">
      <label><input type="radio" name="export-format" value="png" checked> PNG (sharp text)</label>
      <label><input type="radio" name="export-format" value="jpg"> JPG (smaller files)</label>
      <label><input type="radio" name="export-format" value="tif"> TIFF</label>
      <label>Quality
        <select id="export-dpi">
          <option value="72">Screen (72 dpi)</option>
          <option value="150" selected>Good (150 dpi)</option>
          <option value="300">Print (300 dpi)</option>
        </select>
      </label>
    </div>
    <div id="export-text-note" class="panel-fact hidden">Only text that is stored as text can be saved.
      A scan is a picture of text and gives nothing.</div>
    <div class="panel-controls">
      <label for="export-pages" id="export-pages-label">Pages</label>
      <input type="text" id="export-pages" placeholder="all pages">
      <button id="export-run-btn" class="primary-btn">Make pictures</button>
    </div>
    <div id="export-status" class="status-message"></div>
    <div id="export-preview"></div>
  `;
}

function what() {
  return panelRef.querySelector('input[name="export-what"]:checked').value;
}

function updateForChoice() {
  const choice = what();
  panelRef.querySelector('#export-picture-row').classList.toggle('hidden', choice !== 'pages');
  panelRef.querySelector('#export-text-note').classList.toggle('hidden', choice !== 'text');
  // the text file always holds all pages
  panelRef.querySelector('#export-pages').disabled = choice === 'text';
  panelRef.querySelector('#export-run-btn').textContent = BUTTON_LABEL[choice];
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
  panelEl.querySelectorAll('input[name="export-what"]').forEach((el) => el.addEventListener('change', updateForChoice));
  updateForChoice();
  panelEl.querySelector('#export-run-btn').addEventListener('click', run);
}

async function run() {
  const status = () => panelRef.querySelector('#export-status');
  const runBtn = panelRef.querySelector('#export-run-btn');
  const api = window.pywebview.api;
  const choice = what();
  const pages = panelRef.querySelector('#export-pages').value;
  let label = 'Making pictures';
  let call;
  if (choice === 'text') {
    label = 'Reading the text';
    call = () => api.run_export_text();
  } else if (choice === 'inside') {
    label = 'Saving pictures';
    call = () => api.run_export_embedded_images(pages);
  } else {
    const fmt = panelRef.querySelector('input[name="export-format"]:checked').value;
    const dpi = Number(panelRef.querySelector('#export-dpi').value);
    call = () => api.run_export_images(fmt, dpi, pages);
  }
  runBtn.disabled = true;
  const result = await runJob(status(), label, call);
  runBtn.disabled = false;
  await finishJob(result, status, { changedDocument: false });
}

export function init(registerTool) {
  registerTool('export', { activate: render, onDocumentChanged: render });
}
