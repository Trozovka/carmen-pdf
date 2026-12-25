import { emptyStateHtml, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { parseSizeMb } from '../util.js';

let panelRef = null;

const BUTTON_LABEL = { extract: 'Extract Pages', split: 'Split into Files', size: 'Split by Size', half: 'Cut in Half' };

function template() {
  return `
    <div class="panel-heading">Split / Extract</div>
    <div class="panel-hint">Takes pages out of the PDF into new files. Your own file keeps all its pages.</div>
    <div class="choice-list">
      <label><input type="radio" name="split-mode" value="extract" checked> One new PDF with these pages</label>
      <label><input type="radio" name="split-mode" value="split"> Several PDFs, one for each part between commas</label>
      <label><input type="radio" name="split-mode" value="size"> Several PDFs, each not bigger than
        <input type="text" id="split-size" value="10" inputmode="decimal" class="tiny-input" aria-label="Largest size in MB"> MB (for an email limit)</label>
      <label><input type="radio" name="split-mode" value="half"> Cut each page in half (two pages on one sheet)
        <select id="split-half-direction" aria-label="Where to cut">
          <option value="left_right">left and right</option>
          <option value="top_bottom">top and bottom</option>
        </select></label>
    </div>
    <div class="panel-controls">
      <label for="split-pages" id="split-pages-label">Pages</label>
      <input type="text" id="split-pages" placeholder="1,3,5-8">
      <button id="split-run-btn" class="primary-btn">Extract Pages</button>
    </div>
    <div id="split-status" class="status-message"></div>
    <div id="split-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }

  panelEl.innerHTML = template();
  // Compress could not reach a size: Split by size starts with that size
  if (window.splitSizeMb) {
    panelEl.querySelector('#split-size').value = window.splitSizeMb;
    panelEl.querySelector('input[name="split-mode"][value="size"]').checked = true;
    window.splitSizeMb = '';
  }
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#split-preview'));

  panelEl.querySelectorAll('input[name="split-mode"]').forEach((radio) => {
    radio.addEventListener('change', updateForMode);
  });
  // typing a size or picking a direction chooses that way of splitting
  panelEl.querySelector('#split-size').addEventListener('focus', () => pick('size'));
  panelEl.querySelector('#split-half-direction').addEventListener('focus', () => pick('half'));
  updateForMode();
  panelEl.querySelector('#split-run-btn').addEventListener('click', runSplit);
}

function currentMode() {
  return panelRef.querySelector('input[name="split-mode"]:checked').value;
}

function pick(mode) {
  panelRef.querySelector(`input[name="split-mode"][value="${mode}"]`).checked = true;
  updateForMode();
}

function updateForMode() {
  const mode = currentMode();
  panelRef.querySelector('#split-run-btn').textContent = BUTTON_LABEL[mode];
  const pages = panelRef.querySelector('#split-pages');
  // By size works on the whole PDF; in half takes all pages when the field is empty.
  pages.disabled = mode === 'size';
  pages.placeholder = mode === 'half' ? 'all pages, or 1,3,5-8' : mode === 'size' ? 'all pages' : '1,3,5-8';
}

async function runSplit() {
  const status = () => panelRef.querySelector('#split-status');
  const runBtn = panelRef.querySelector('#split-run-btn');
  const mode = currentMode();
  const pageSpec = panelRef.querySelector('#split-pages').value;
  const api = window.pywebview.api;

  let call;
  if (mode === 'size') {
    const mb = parseSizeMb(panelRef.querySelector('#split-size').value);
    if (mb === null) {
      setStatus(status(), 'Type the largest size of one part in MB, like 10.', true);
      return;
    }
    call = () => api.run_split_by_size(mb);
  } else if (mode === 'half') {
    const direction = panelRef.querySelector('#split-half-direction').value;
    call = () => api.run_split_in_half(direction, pageSpec);
  } else {
    call = () => api.run_split(mode, pageSpec);
  }

  runBtn.disabled = true;
  const result = await runJob(status(), 'Working', call);
  if (runBtn.isConnected) runBtn.disabled = false;
  // Cut in half makes its result the open PDF; Extract and the two
  // "several PDFs" ways leave the open PDF as it is.
  await finishJob(result, status, { changedDocument: mode === 'half' });
}

export function init(registerTool) {
  registerTool('split', { activate: render, onDocumentChanged: render });
}
