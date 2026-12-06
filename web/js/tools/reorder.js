import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;
let order = []; // current display order, as original 0-indexed page numbers

function template() {
  return `
    <div class="panel-heading">Reorder</div>
    <div class="panel-hint">Drag a page to its new place, then press Save new order.</div>
    <div class="panel-controls">
      <button id="reorder-save-btn" class="primary-btn">Save new order</button>
    </div>
    <div id="reorder-status" class="status-message"></div>
    <div id="reorder-list" class="page-list reorder-list"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }

  panelEl.innerHTML = template();
  const { getPageCount, buildPageGrid } = await import('../pdf-view.js');
  const pageCount = await getPageCount();
  order = Array.from({ length: pageCount }, (_, i) => i);

  const listEl = panelEl.querySelector('#reorder-list');
  await buildPageGrid(listEl, {
    decorate: (wrap, pageIndex) => {
      wrap.draggable = true;
      wrap.dataset.originalIndex = String(pageIndex);
    },
  });
  setupDragReorder(listEl);
  panelEl.querySelector('#reorder-save-btn').addEventListener('click', runSave);
}

function setupDragReorder(listEl) {
  let dragEl = null;
  const readOrder = () => {
    order = Array.from(listEl.querySelectorAll('.page-thumb-wrap')).map((w) => Number(w.dataset.originalIndex));
  };

  listEl.querySelectorAll('.page-thumb-wrap').forEach((wrap) => {
    wrap.addEventListener('dragstart', () => {
      dragEl = wrap;
      wrap.classList.add('dragging');
    });
    wrap.addEventListener('dragend', () => {
      wrap.classList.remove('dragging');
      // Read the order here too: a drop outside a page box still leaves
      // the page where the drag put it on screen.
      readOrder();
    });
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
      readOrder();
    });
  });
}

async function runSave() {
  const status = () => panelRef.querySelector('#reorder-status');
  const saveBtn = panelRef.querySelector('#reorder-save-btn');
  saveBtn.disabled = true;
  const result = await runJob(status(), 'Saving', () => window.pywebview.api.run_reorder(order));
  saveBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('reorder', { activate: render, onDocumentChanged: render });
}
