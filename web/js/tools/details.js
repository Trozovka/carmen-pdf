// Document details: title, author, subject, keywords.
import { emptyStateHtml, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';

let panelRef = null;
const FIELDS = ['title', 'author', 'subject', 'keywords'];

function template() {
  return `
    <div class="panel-heading">Document details</div>
    <div class="panel-hint">These are stored inside the PDF. A reader shows them under "Properties". Leave a field empty to clear it.</div>
    <div class="form-grid">
      <label for="details-title">Title</label><input type="text" id="details-title" maxlength="500">
      <label for="details-author">Author</label><input type="text" id="details-author" maxlength="500">
      <label for="details-subject">Subject</label><input type="text" id="details-subject" maxlength="500">
      <label for="details-keywords">Keywords</label><input type="text" id="details-keywords" maxlength="1000" placeholder="words with commas between them">
    </div>
    <div class="panel-controls">
      <button id="details-run-btn" class="primary-btn">Save details</button>
    </div>
    <div id="details-status" class="status-message"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  panelEl.innerHTML = template();
  const details = await window.pywebview.api.get_document_details();
  if (details.ok) {
    FIELDS.forEach((f) => { panelEl.querySelector(`#details-${f}`).value = details[f] || ''; });
  } else {
    setStatus(panelEl.querySelector('#details-status'), details.error, true);
  }
  panelEl.querySelector('#details-run-btn').addEventListener('click', run);
}

async function run() {
  const status = () => panelRef.querySelector('#details-status');
  const runBtn = panelRef.querySelector('#details-run-btn');
  const values = FIELDS.map((f) => panelRef.querySelector(`#details-${f}`).value);
  runBtn.disabled = true;
  const result = await runJob(status(), 'Saving', () => window.pywebview.api.run_set_details(...values));
  runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('details', { activate: render, onDocumentChanged: render });
}
