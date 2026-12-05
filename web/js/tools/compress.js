import { emptyStateHtml, isDocumentLoaded, setStatus } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Compress</div>
    <div class="panel-hint">Recompress embedded images and strip redundant data to shrink file size.</div>
    <div class="panel-controls">
      <label><input type="radio" name="compress-preset" value="standard" checked> Standard</label>
      <label><input type="radio" name="compress-preset" value="strong"> Strong (smaller, more quality loss)</label>
      <button id="compress-run-btn" class="primary-btn">Compress</button>
    </div>
    <div id="compress-status" class="status-message"></div>
    <div id="compress-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml('No PDF loaded yet for Compress.');
    return;
  }
  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#compress-preview'));
  panelEl.querySelector('#compress-run-btn').addEventListener('click', runCompress);
}

async function runCompress() {
  const statusEl = panelRef.querySelector('#compress-status');
  const runBtn = panelRef.querySelector('#compress-run-btn');
  const preset = panelRef.querySelector('input[name="compress-preset"]:checked').value;

  runBtn.disabled = true;
  setStatus(statusEl, 'Compressing...');

  const result = await window.pywebview.api.run_compress(preset);
  runBtn.disabled = false;

  if (!result.ok) {
    setStatus(statusEl, result.error, true);
    return;
  }
  // notifyDocumentChanged() rebuilds this panel (its onDocumentChanged is
  // this same render()), which would wipe a status set beforehand -- so
  // rebuild first, then set the message on the fresh element.
  await window.notifyDocumentChanged();
  setStatus(panelRef.querySelector('#compress-status'), result.message);
}

export function init(registerTool) {
  registerTool('compress', { activate: render, onDocumentChanged: render });
}
