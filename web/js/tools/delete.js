import { emptyStateHtml, isDocumentLoaded, setStatus } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Delete Pages</div>
    <div class="panel-hint">Choose which pages to remove from the current document.</div>
    <div class="panel-controls">
      <label for="delete-pages">Pages to delete (e.g. 1,3,5-8):</label>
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
    panelEl.innerHTML = emptyStateHtml('No PDF loaded yet for Delete Pages.');
    return;
  }
  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#delete-preview'));
  panelEl.querySelector('#delete-run-btn').addEventListener('click', runDelete);
}

async function runDelete() {
  const statusEl = panelRef.querySelector('#delete-status');
  const runBtn = panelRef.querySelector('#delete-run-btn');
  const pageSpec = panelRef.querySelector('#delete-pages').value;

  runBtn.disabled = true;
  setStatus(statusEl, 'Deleting...');

  const result = await window.pywebview.api.run_delete(pageSpec);
  runBtn.disabled = false;

  if (!result.ok) {
    setStatus(statusEl, result.error, true);
    return;
  }
  // notifyDocumentChanged() rebuilds this panel (its onDocumentChanged is
  // this same render()), which would wipe a status set beforehand -- so
  // rebuild first, then set the message on the fresh element.
  await window.notifyDocumentChanged();
  setStatus(panelRef.querySelector('#delete-status'), result.message);
}

export function init(registerTool) {
  registerTool('delete', { activate: render, onDocumentChanged: render });
}
