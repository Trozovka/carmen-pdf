// Images to PDF: several pictures in, one PDF out (one page per picture).
import { fileToBase64, finishJob, runJob, setStatus } from '../tool-helpers.js';
import { escapeHtml } from '../util.js';

const EXTENSIONS = ['.png', '.jpg', '.jpeg', '.bmp', '.gif', '.tif', '.tiff', '.webp'];
let files = []; // { path, name }
let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Images to PDF</div>
    <div class="panel-hint">This tool takes <strong>several pictures</strong> (PNG, JPG and others) and makes one PDF,
      one page for each picture. It does not use the PDF that is open. Drag the rows to change the order.</div>
    <div class="panel-controls">
      <button id="images-choose-btn">Add pictures</button>
      <label>Page size
        <select id="images-page-size">
          <option value="a4">A4, picture fitted on the page</option>
          <option value="image">Same size as each picture</option>
        </select>
      </label>
      <button id="images-run-btn" class="primary-btn" disabled>Make PDF</button>
      <button id="images-clear-btn">Clear list</button>
    </div>
    <div id="images-status" class="status-message"></div>
    <div id="images-file-list" class="merge-file-list"></div>
  `;
}

function renderList() {
  const listEl = panelRef.querySelector('#images-file-list');
  listEl.innerHTML = '';
  if (files.length === 0) {
    listEl.innerHTML = '<div class="list-empty">No pictures yet. Press "Add pictures" or drag picture files in here.</div>';
  }
  files.forEach((f, index) => {
    const row = document.createElement('div');
    row.className = 'merge-file-row';
    row.draggable = true;
    row.dataset.index = String(index);
    row.innerHTML = `
      <span class="drag-handle" title="Drag to reorder">&#8942;&#8942;</span>
      <span class="merge-file-number">${index + 1}.</span>
      <span class="merge-file-name">${escapeHtml(f.name)}</span>
      <button class="remove-btn">Remove</button>
    `;
    row.querySelector('.remove-btn').addEventListener('click', () => {
      files.splice(index, 1);
      renderList();
    });
    listEl.appendChild(row);
  });
  panelRef.querySelector('#images-run-btn').disabled = files.length < 1;

  let dragIndex = null;
  listEl.querySelectorAll('.merge-file-row').forEach((row) => {
    row.addEventListener('dragstart', (e) => {
      dragIndex = Number(row.dataset.index);
      e.dataTransfer.effectAllowed = 'move';
    });
    row.addEventListener('dragover', (e) => e.preventDefault());
    row.addEventListener('drop', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const target = Number(row.dataset.index);
      if (dragIndex === null || target === dragIndex) return;
      const [moved] = files.splice(dragIndex, 1);
      files.splice(target, 0, moved);
      dragIndex = null;
      renderList();
    });
  });
}

async function handleDrop(fileList) {
  if (!panelRef) return;
  const statusEl = panelRef.querySelector('#images-status');
  const problems = [];
  for (const file of fileList) {
    setStatus(statusEl, `Reading ${file.name}...`);
    const result = await window.pywebview.api.save_temp_image(file.name, await fileToBase64(file));
    if (!result.ok) {
      problems.push(`${file.name}: ${result.error}`);
      continue;
    }
    files.push({ path: result.path, name: file.name });
  }
  setStatus(statusEl, problems.join('\n'), problems.length > 0);
  renderList();
}

async function run() {
  const status = () => panelRef.querySelector('#images-status');
  const runBtn = panelRef.querySelector('#images-run-btn');
  const pageSize = panelRef.querySelector('#images-page-size').value;
  runBtn.disabled = true;
  const result = await runJob(status(), 'Making the PDF',
    () => window.pywebview.api.run_images_to_pdf(files.map((f) => f.path), pageSize));
  await finishJob(result, status);
  runBtn.disabled = files.length < 1;
}

function activate(panelEl) {
  panelRef = panelEl;
  panelEl.innerHTML = template();
  renderList();
  panelEl.querySelector('#images-choose-btn').addEventListener('click', async () => {
    const result = await window.pywebview.api.browse_images();
    if (result.cancelled || !result.ok) return;
    for (const path of result.paths) files.push({ path, name: path.split(/[\\/]/).pop() });
    renderList();
  });
  panelEl.querySelector('#images-run-btn').addEventListener('click', run);
  panelEl.querySelector('#images-clear-btn').addEventListener('click', () => {
    files = [];
    renderList();
    setStatus(panelRef.querySelector('#images-status'), '');
  });
}

export function init(registerTool) {
  registerTool('images', {
    activate,
    handleDrop,
    acceptsFile: (f) => EXTENSIONS.some((ext) => f.name.toLowerCase().endsWith(ext)),
    dropHint: 'Drop pictures to add them to the list',
  });
}
