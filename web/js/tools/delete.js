import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Delete Pages</div>
    <div class="panel-hint">Takes pages out of the PDF. The result is a new file.</div>
    <div class="panel-controls">
      <label for="delete-pages">Pages to delete</label>
      <input type="text" id="delete-pages" placeholder="1,3,5-8">
      <button id="delete-run-btn" class="primary-btn">Delete Pages</button>
    </div>
    <div id="delete-status" class="status-message"></div>
    <div id="delete-preview"></div>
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
  await renderPageThumbnails(panelEl.querySelector('#delete-preview'));
  panelEl.querySelector('#delete-run-btn').addEventListener('click', runDelete);
}

async function runDelete() {
  const status = () => panelRef.querySelector('#delete-status');
  const runBtn = panelRef.querySelector('#delete-run-btn');
  const pageSpec = panelRef.querySelector('#delete-pages').value;
  runBtn.disabled = true;
  const result = await runJob(status(), 'Deleting', () => window.pywebview.api.run_delete(pageSpec));
  runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('delete', { activate: render, onDocumentChanged: render });
}
