// Crop: draw the box on a page picture, or let the white edge be found.
import { emptyStateHtml, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { cropBoxFromDrag, cropPageSpec } from '../util.js';

let panelRef = null;
let pageNumber = 1; // the page shown, 1-based
let openedSeen = 0; // window.docOpened when pageNumber was last set for a file
let pageCount = 0;
let box = null; // [x0, y0, x1, y1] as parts of the page, or null
let shown = { width: 0, height: 0 };

function template() {
  return `
    <div class="panel-heading">Crop</div>
    <div class="panel-hint">Cuts the edges off pages. What is outside the box is hidden, not deleted:
      to remove something for good, use Redact.</div>
    <div class="panel-controls">
      <label><input type="radio" name="crop-mode" value="box" checked> Draw the box on the page</label>
      <label><input type="radio" name="crop-mode" value="auto"> Trim white margins automatically</label>
    </div>
    <div class="panel-controls">
      <span class="quiet">Do it on</span>
      <label><input type="radio" name="crop-apply" value="this" checked> This page</label>
      <label><input type="radio" name="crop-apply" value="all"> All pages</label>
      <label><input type="radio" name="crop-apply" value="range"> Pages</label>
      <input type="text" id="crop-pages" placeholder="1,3,5-8" disabled>
      <button id="crop-run-btn" class="primary-btn">Crop</button>
    </div>
    <div id="crop-status" class="status-message"></div>
    <div class="crop-pager">
      <button id="crop-prev-btn" title="Page before">&#8249;</button>
      <span id="crop-page-label"></span>
      <button id="crop-next-btn" title="Next page">&#8250;</button>
      <button id="crop-clear-btn" class="hidden">Clear the box</button>
    </div>
    <div id="crop-stage" class="crop-stage">
      <canvas id="crop-canvas"></canvas>
      <div id="crop-box" class="crop-box hidden"></div>
    </div>
  `;
}

function mode() {
  return panelRef.querySelector('input[name="crop-mode"]:checked').value;
}

function applyTo() {
  return panelRef.querySelector('input[name="crop-apply"]:checked').value;
}

function drawBox() {
  const el = panelRef.querySelector('#crop-box');
  const visible = Boolean(box) && mode() === 'box';
  el.classList.toggle('hidden', !visible);
  panelRef.querySelector('#crop-clear-btn').classList.toggle('hidden', !visible);
  panelRef.querySelector('#crop-stage').classList.toggle('drawing', mode() === 'box');
  if (!visible) return;
  el.style.left = `${box[0] * shown.width}px`;
  el.style.top = `${box[1] * shown.height}px`;
  el.style.width = `${(box[2] - box[0]) * shown.width}px`;
  el.style.height = `${(box[3] - box[1]) * shown.height}px`;
}

async function showPage() {
  const { getLoadedDocument, renderPageToCanvas } = await import('../pdf-view.js');
  const doc = getLoadedDocument();
  if (!doc || !panelRef.querySelector('#crop-canvas')) return;
  pageCount = doc.numPages;
  pageNumber = Math.min(Math.max(1, pageNumber), pageCount);
  panelRef.querySelector('#crop-page-label').textContent = `Page ${pageNumber} of ${pageCount}`;
  panelRef.querySelector('#crop-prev-btn').disabled = pageNumber <= 1;
  panelRef.querySelector('#crop-next-btn').disabled = pageNumber >= pageCount;

  // As large as fits under the controls without scrolling: not wider
  // than the panel, not higher than what is left of it.
  const page = await doc.getPage(pageNumber);
  const view = page.getViewport({ scale: 1 });
  const room = Math.max(280, (panelRef.clientWidth || 800) - 60);
  const stageTop = panelRef.querySelector('#crop-stage').offsetTop || 260;
  const maxHeight = Math.max(300, Math.min(900, (panelRef.clientHeight || 700) - stageTop - 24));
  const width = Math.min(room, maxHeight * (view.width / view.height), 760);
  const canvas = panelRef.querySelector('#crop-canvas');
  const { cssWidth, cssHeight } = await renderPageToCanvas(pageNumber, canvas, Math.round(width));
  shown = { width: cssWidth, height: cssHeight };
  const stage = panelRef.querySelector('#crop-stage');
  stage.style.width = `${cssWidth}px`;
  stage.style.height = `${cssHeight}px`;
  drawBox();
}

function wireDrawing() {
  const stage = panelRef.querySelector('#crop-stage');
  let start = null;
  const point = (e) => {
    const r = stage.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  stage.addEventListener('pointerdown', (e) => {
    if (mode() !== 'box' || e.button !== 0) return;
    start = point(e);
    stage.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  stage.addEventListener('pointermove', (e) => {
    if (!start) return;
    const now = point(e);
    box = cropBoxFromDrag(start.x, start.y, now.x, now.y, shown.width, shown.height);
    drawBox();
  });
  const end = (e) => {
    if (!start) return;
    const now = point(e);
    box = cropBoxFromDrag(start.x, start.y, now.x, now.y, shown.width, shown.height);
    start = null;
    drawBox();
    if (box) setStatus(panelRef.querySelector('#crop-status'), '');
  };
  stage.addEventListener('pointerup', end);
  stage.addEventListener('pointercancel', () => { start = null; });
}

async function render(panelEl) {
  const samePanel = panelRef === panelEl;
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  // The same page again after Crop's own result; page 1 for a file
  // that was opened since.
  if (!samePanel || openedSeen !== window.docOpened) pageNumber = 1;
  openedSeen = window.docOpened;
  box = null; // the page under an old box is not the same page any more
  panelEl.innerHTML = template();
  wireDrawing();
  panelEl.querySelectorAll('input[name="crop-mode"]').forEach((el) => el.addEventListener('change', drawBox));
  panelEl.querySelectorAll('input[name="crop-apply"]').forEach((el) => el.addEventListener('change', () => {
    const pages = panelEl.querySelector('#crop-pages');
    pages.disabled = applyTo() !== 'range';
    if (!pages.disabled) pages.focus();
  }));
  panelEl.querySelector('#crop-prev-btn').addEventListener('click', () => { pageNumber -= 1; showPage(); });
  panelEl.querySelector('#crop-next-btn').addEventListener('click', () => { pageNumber += 1; showPage(); });
  panelEl.querySelector('#crop-clear-btn').addEventListener('click', () => { box = null; drawBox(); });
  panelEl.querySelector('#crop-run-btn').addEventListener('click', run);
  await showPage();
}

async function run() {
  const status = () => panelRef.querySelector('#crop-status');
  const runBtn = panelRef.querySelector('#crop-run-btn');
  const how = mode();
  if (how === 'box' && !box) {
    setStatus(status(), 'Draw the crop box on the page first: press the mouse button on the page and drag.', true);
    return;
  }
  const spec = cropPageSpec(applyTo(), pageNumber, panelRef.querySelector('#crop-pages').value);
  if (applyTo() === 'range' && !spec) {
    setStatus(status(), 'Type the page numbers first, like 1,3,5-8.', true);
    return;
  }
  runBtn.disabled = true;
  const result = await runJob(status(), 'Cropping', () => window.pywebview.api.run_crop(how, how === 'box' ? box : null, spec));
  if (runBtn.isConnected) runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('crop', { activate: render, onDocumentChanged: render });
}

// For automated checks of the real window: what box is drawn now.
window.__cropDebug = { box: () => box, page: () => pageNumber, shown: () => shown };
