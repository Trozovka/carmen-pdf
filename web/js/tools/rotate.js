import { emptyStateHtml, isDocumentLoaded, setStatus } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Rotate</div>
    <div class="panel-hint">Rotate all pages, or just the ones you specify.</div>
    <div class="panel-controls">
      <label><input type="radio" name="rotate-degrees" value="90" checked> 90°</label>
      <label><input type="radio" name="rotate-degrees" value="180"> 180°</label>
      <label><input type="radio" name="rotate-degrees" value="270"> 270°</label>
    </div>
    <div class="panel-controls">
      <label><input type="checkbox" id="rotate-all-pages" checked> Rotate all pages</label>
      <label for="rotate-pages">or specific pages:</label>
      <input type="text" id="rotate-pages" placeholder="1,3,5-8" disabled>
      <button id="rotate-run-btn" class="primary-btn">Rotate</button>
    </div>
    <div id="rotate-status" class="status-message"></div>
    <div id="rotate-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml('No PDF loaded yet for Rotate.');
    return;
  }
  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#rotate-preview'));

  const allPagesCheckbox = panelEl.querySelector('#rotate-all-pages');
  const pagesInput = panelEl.querySelector('#rotate-pages');
  allPagesCheckbox.addEventListener('change', () => {
    pagesInput.disabled = allPagesCheckbox.checked;
  });

  panelEl.querySelector('#rotate-run-btn').addEventListener('click', runRotate);
}

async function runRotate() {
  const statusEl = panelRef.querySelector('#rotate-status');
  const runBtn = panelRef.querySelector('#rotate-run-btn');
  const degrees = Number(panelRef.querySelector('input[name="rotate-degrees"]:checked').value);
  const allPages = panelRef.querySelector('#rotate-all-pages').checked;
  const pageSpec = allPages ? '' : panelRef.querySelector('#rotate-pages').value;

  runBtn.disabled = true;
  setStatus(statusEl, 'Rotating...');

  const result = await window.pywebview.api.run_rotate(pageSpec, degrees);
  runBtn.disabled = false;

  if (!result.ok) {
    setStatus(statusEl, result.error, true);
    return;
  }
  // notifyDocumentChanged() rebuilds this panel (its onDocumentChanged is
  // this same render()), which would wipe a status set beforehand -- so
  // rebuild first, then set the message on the fresh element.
  await window.notifyDocumentChanged();
  setStatus(panelRef.querySelector('#rotate-status'), result.message);
}

export function init(registerTool) {
  registerTool('rotate', { activate: render, onDocumentChanged: render });
}
