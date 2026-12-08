// Page numbers, header and footer: one tool, written on the pages.
import { createPreview, emptyStateHtml, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { dateText, firstPageOfSpec, headerFooterHasContent, headerFooterOptions } from '../util.js';

let panelRef = null;
let preview = null;
let fileName = '';

function alignSelect(id) {
  return `
    <select id="${id}" aria-label="Place">
      <option value="left">Left</option>
      <option value="center" selected>Centre</option>
      <option value="right">Right</option>
    </select>`;
}

function template() {
  return `
    <div class="panel-heading">Page numbers, header and footer</div>
    <div class="panel-hint">Writes page numbers and a line of text at the top or the bottom of the pages.</div>
    <div class="two-col">
      <div class="two-col-form">
        <div class="form-grid tight">
          <label for="numbers-position">Page number</label>
          <select id="numbers-position">
            <option value="bottom-center" selected>Bottom, centre</option>
            <option value="bottom-right">Bottom, right</option>
            <option value="bottom-left">Bottom, left</option>
            <option value="top-center">Top, centre</option>
            <option value="top-right">Top, right</option>
            <option value="top-left">Top, left</option>
            <option value="none">No page number</option>
          </select>
          <label for="numbers-style">Written as</label>
          <select id="numbers-style">
            <option value="n">1</option>
            <option value="page_n">Page 1</option>
            <option value="n_of_total">1 of N</option>
            <option value="page_n_of_total" selected>Page 1 of N</option>
            <option value="n_slash_total">1 / N</option>
          </select>
          <label for="numbers-start">Start at</label>
          <input type="number" id="numbers-start" value="1" min="0" max="999999" class="short-input">
          <label for="numbers-header">Header text</label>
          <div class="field-with-buttons">
            <input type="text" id="numbers-header" maxlength="200">
            ${alignSelect('numbers-header-align')}
            <button data-insert="name" data-target="numbers-header">File name</button>
            <button data-insert="date" data-target="numbers-header">Date</button>
          </div>
          <label for="numbers-footer">Footer text</label>
          <div class="field-with-buttons">
            <input type="text" id="numbers-footer" maxlength="200">
            ${alignSelect('numbers-footer-align')}
            <button data-insert="name" data-target="numbers-footer">File name</button>
            <button data-insert="date" data-target="numbers-footer">Date</button>
          </div>
          <label for="numbers-size">Letter size</label>
          <input type="number" id="numbers-size" value="10" min="6" max="36" class="short-input">
          <label for="numbers-pages">Pages</label>
          <input type="text" id="numbers-pages" placeholder="all pages, or 1,3,5-8" class="medium-input">
        </div>
        <div class="panel-controls">
          <button id="numbers-run-btn" class="primary-btn">Add to pages</button>
        </div>
        <div id="numbers-status" class="status-message"></div>
      </div>
      <div id="numbers-preview" class="preview-box"></div>
    </div>
  `;
}

function readOptions() {
  const value = (id) => panelRef.querySelector(`#${id}`).value;
  return headerFooterOptions({
    numberPosition: value('numbers-position'),
    numberStyle: value('numbers-style'),
    start: value('numbers-start'),
    headerText: value('numbers-header'),
    headerAlign: value('numbers-header-align'),
    footerText: value('numbers-footer'),
    footerAlign: value('numbers-footer-align'),
    fontSize: value('numbers-size'),
    pages: value('numbers-pages'),
  });
}

function refreshPreview() {
  if (!preview) return;
  const options = readOptions();
  const numbered = Boolean(options.number_position);
  panelRef.querySelector('#numbers-style').disabled = !numbered;
  panelRef.querySelector('#numbers-start').disabled = !numbered;
  if (!headerFooterHasContent(options)) {
    preview.clear('Choose a place for the page number or type a text.');
    return;
  }
  preview.soon(() => window.pywebview.api.preview_header_footer(options, firstPageOfSpec(options.pages)));
}

async function render(panelEl) {
  panelRef = panelEl;
  preview = null;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  const info = await window.pywebview.api.get_document_info();
  fileName = info.name || '';
  panelEl.innerHTML = template();
  preview = createPreview(panelEl.querySelector('#numbers-preview'));

  panelEl.querySelectorAll('[data-insert]').forEach((btn) => btn.addEventListener('click', () => {
    const input = panelEl.querySelector(`#${btn.dataset.target}`);
    const piece = btn.dataset.insert === 'date' ? dateText(new Date()) : fileName;
    input.value = input.value.trim() ? `${input.value.trim()} ${piece}` : piece;
    refreshPreview();
  }));
  panelEl.querySelectorAll('input, select').forEach((el) => {
    el.addEventListener('input', refreshPreview);
    el.addEventListener('change', refreshPreview);
  });
  panelEl.querySelector('#numbers-run-btn').addEventListener('click', run);
  refreshPreview();
}

async function run() {
  const status = () => panelRef.querySelector('#numbers-status');
  const runBtn = panelRef.querySelector('#numbers-run-btn');
  const options = readOptions();
  if (!headerFooterHasContent(options)) {
    setStatus(status(), 'Choose a place for the page number or type a header or footer text first.', true);
    return;
  }
  runBtn.disabled = true;
  const result = await runJob(status(), 'Writing', () => window.pywebview.api.run_header_footer(options));
  if (runBtn.isConnected) runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('numbers', { activate: render, onDocumentChanged: render });
}
