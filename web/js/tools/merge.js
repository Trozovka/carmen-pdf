import { fileToBase64, finishJob, runJob, setStatus } from '../tool-helpers.js';
import { escapeHtml } from '../util.js';

// { path, name } -- path is always real (either from the native file
// dialog, or a temp upload path from a drop -- see save_temp_upload).
let files = [];
let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Merge PDFs</div>
    <div class="panel-hint">This tool takes <strong>several PDF files</strong> and joins them into one, top to bottom.
      It does not use the PDF that is open. Drag the rows to change the order.</div>
    <div class="panel-controls">
      <button id="merge-choose-btn">Add PDFs</button>
      <button id="merge-run-btn" class="primary-btn" disabled>Merge</button>
      <button id="merge-clear-btn">Clear list</button>
    </div>
    <div id="merge-status" class="status-message"></div>
    <div id="merge-file-list" class="merge-file-list"></div>
  `;
}

function renderList() {
  const listEl = panelRef.querySelector('#merge-file-list');
  listEl.innerHTML = '';

  if (files.length === 0) {
    listEl.innerHTML = '<div class="list-empty">No files yet. Press "Add PDFs" or drag PDF files in here.</div>';
  } else if (files.length === 1) {
    listEl.insertAdjacentHTML('beforeend', '<div class="list-note">Add at least one more PDF.</div>');
  }

  files.forEach((f, index) => {
    const row = document.createElement('div');
    row.className = 'merge-file-row';
    row.draggable = true;
    row.dataset.index = String(index);
    // The file name comes from outside the app: escaped, never put in as HTML.
    row.innerHTML = `
      <span class="drag-handle" title="Drag to reorder">&#8942;&#8942;</span>
      <span class="merge-file-number">${index + 1}.</span>
      <span class="merge-file-name">${escapeHtml(f.name)}</span>
      <button class="remove-btn" data-index="${index}">Remove</button>
    `;
    listEl.appendChild(row);
  });

  panelRef.querySelector('#merge-run-btn').disabled = files.length < 2;

  listEl.querySelectorAll('.remove-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      files.splice(Number(btn.dataset.index), 1);
      renderList();
    });
  });

  setupDragReorder(listEl);
}

function setupDragReorder(listEl) {
  let dragIndex = null;

  listEl.querySelectorAll('.merge-file-row').forEach((row) => {
    row.addEventListener('dragstart', (e) => {
      dragIndex = Number(row.dataset.index);
      e.dataTransfer.effectAllowed = 'move';
    });
    row.addEventListener('dragover', (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
    });
    row.addEventListener('drop', (e) => {
      e.preventDefault();
      e.stopPropagation(); // don't let this bubble to the global open-file drop handler
      const targetIndex = Number(row.dataset.index);
      if (dragIndex === null || targetIndex === dragIndex) return;
      const [moved] = files.splice(dragIndex, 1);
      files.splice(targetIndex, 0, moved);
      dragIndex = null;
      renderList();
    });
  });
}

async function addFilesFromPaths(paths) {
  for (const path of paths) {
    files.push({ path, name: path.split(/[\\/]/).pop() });
  }
  renderList();
}

async function addFilesFromDrop(fileList) {
  const statusEl = panelRef.querySelector('#merge-status');
  const problems = [];
  for (const file of fileList) {
    setStatus(statusEl, `Reading ${file.name}...`);
    const base64 = await fileToBase64(file);
    const result = await window.pywebview.api.save_temp_upload(file.name, base64);
    if (!result.ok) {
      problems.push(`${file.name}: ${result.error}`);
      continue;
    }
    files.push({ path: result.path, name: file.name });
  }
  setStatus(statusEl, problems.join('\n'), problems.length > 0);
  renderList();
}

async function runMerge() {
  const status = () => panelRef.querySelector('#merge-status');
  const runBtn = panelRef.querySelector('#merge-run-btn');
  runBtn.disabled = true;
  const result = await runJob(status(), 'Merging', () => window.pywebview.api.run_merge(files.map((f) => f.path)));
  await finishJob(result, status);
  runBtn.disabled = files.length < 2;
}

function clearFiles() {
  files = [];
  renderList();
  setStatus(panelRef.querySelector('#merge-status'), '');
}

function activate(panelEl) {
  panelRef = panelEl;
  panelEl.innerHTML = template();
  renderList();

  panelEl.querySelector('#merge-choose-btn').addEventListener('click', async () => {
    const result = await window.pywebview.api.browse_files_for_merge();
    if (result.cancelled || !result.ok) return;
    await addFilesFromPaths(result.paths);
  });
  panelEl.querySelector('#merge-run-btn').addEventListener('click', runMerge);
  panelEl.querySelector('#merge-clear-btn').addEventListener('click', clearFiles);
}

async function handleDrop(fileList) {
  if (!panelRef) return;
  await addFilesFromDrop(fileList);
}

export function init(registerTool) {
  registerTool('merge', {
    activate,
    handleDrop,
    acceptsFile: (f) => f.name.toLowerCase().endsWith('.pdf'),
    dropHint: 'Drop PDFs to add them to the list',
  });
}
