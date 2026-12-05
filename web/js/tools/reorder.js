import { emptyStateHtml, isDocumentLoaded, setStatus } from '../tool-helpers.js';

let panelRef = null;
let order = []; // current display order, as original 0-indexed page numbers

function template() {
  return `
    <div class="panel-heading">Reorder</div>
    <div class="panel-hint">Drag a page to move it to a new position, then Save Reordered.</div>
    <div class="panel-controls">
      <button id="reorder-save-btn" class="primary-btn">Save Reordered</button>
    </div>
    <div id="reorder-status" class="status-message"></div>
    <div id="reorder-list" class="page-list reorder-list"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml('No PDF loaded yet for Reorder.');
    return;
  }

  panelEl.innerHTML = template();
  const { getPageCount, renderPageToCanvas } = await import('../pdf-view.js');
  const pageCount = await getPageCount();
  order = Array.from({ length: pageCount }, (_, i) => i);

  const listEl = panelEl.querySelector('#reorder-list');
  for (let i = 0; i < pageCount; i++) {
    const wrap = document.createElement('div');
    wrap.className = 'page-thumb-wrap';
    wrap.draggable = true;
    wrap.dataset.originalIndex = String(i);

    const canvas = document.createElement('canvas');
    wrap.appendChild(canvas);
    const caption = document.createElement('div');
    caption.className = 'page-caption';
    caption.textContent = `Page ${i + 1}`;
    wrap.appendChild(caption);

    listEl.appendChild(wrap);
    await renderPageToCanvas(i + 1, canvas, 160);
  }

  setupDragReorder(listEl);
  panelEl.querySelector('#reorder-save-btn').addEventListener('click', runSave);
}

function setupDragReorder(listEl) {
  let dragEl = null;

  listEl.querySelectorAll('.page-thumb-wrap').forEach((wrap) => {
    wrap.addEventListener('dragstart', () => {
      dragEl = wrap;
      wrap.classList.add('dragging');
    });
    wrap.addEventListener('dragend', () => wrap.classList.remove('dragging'));
    wrap.addEventListener('dragover', (e) => {
      e.preventDefault();
      if (!dragEl || dragEl === wrap) return;
      const rect = wrap.getBoundingClientRect();
      const before = e.clientX < rect.left + rect.width / 2;
      listEl.insertBefore(dragEl, before ? wrap : wrap.nextSibling);
    });
    wrap.addEventListener('drop', (e) => {
      e.preventDefault();
      e.stopPropagation();
      order = Array.from(listEl.querySelectorAll('.page-thumb-wrap')).map((w) =>
        Number(w.dataset.originalIndex),
      );
    });
  });
}

async function runSave() {
  const statusEl = panelRef.querySelector('#reorder-status');
  const saveBtn = panelRef.querySelector('#reorder-save-btn');
  saveBtn.disabled = true;
  setStatus(statusEl, 'Saving...');

  const result = await window.pywebview.api.run_reorder(order);
  saveBtn.disabled = false;

  if (!result.ok) {
    setStatus(statusEl, result.error, true);
    return;
  }
  // notifyDocumentChanged() rebuilds this panel (its onDocumentChanged is
  // this same render()), which would wipe a status set beforehand -- so
  // rebuild first, then set the message on the fresh element.
  await window.notifyDocumentChanged();
  setStatus(panelRef.querySelector('#reorder-status'), result.message);
}

export function init(registerTool) {
  registerTool('reorder', { activate: render, onDocumentChanged: render });
}
