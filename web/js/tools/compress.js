import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

function template(preset) {
  const checked = (value) => (preset === value ? 'checked' : '');
  return `
    <div class="panel-heading">Compress</div>
    <div class="panel-hint">Makes the file smaller. Pictures inside the PDF are stored again at lower quality. Text stays sharp.</div>
    <div class="panel-controls">
      <label><input type="radio" name="compress-preset" value="standard" ${checked('standard')}> Standard</label>
      <label><input type="radio" name="compress-preset" value="strong" ${checked('strong')}> Strong (smaller file, lower picture quality)</label>
    </div>
    <div class="panel-controls">
      <label><input type="checkbox" id="compress-grey"> Black and white (grey)</label>
      <span class="quiet">Pictures and scans turn grey: a colour scan gets much smaller. Typed text keeps its colour.</span>
    </div>
    <div class="panel-controls">
      <button id="compress-run-btn" class="primary-btn">Compress</button>
    </div>
    <div id="compress-status" class="status-message"></div>
    <div id="compress-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  let preset = 'standard';
  try {
    const prefs = await window.pywebview.api.get_preferences();
    if (prefs.ok && prefs.compress_preset === 'strong') preset = 'strong';
  } catch {
    // Standard
  }
  panelEl.innerHTML = template(preset);
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#compress-preview'));
  panelEl.querySelector('#compress-run-btn').addEventListener('click', runCompress);
}

async function runCompress() {
  const status = () => panelRef.querySelector('#compress-status');
  const runBtn = panelRef.querySelector('#compress-run-btn');
  const preset = panelRef.querySelector('input[name="compress-preset"]:checked').value;
  const grey = panelRef.querySelector('#compress-grey').checked;
  runBtn.disabled = true;
  const result = await runJob(status(), 'Compressing', () => window.pywebview.api.run_compress(preset, grey));
  runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('compress', { activate: render, onDocumentChanged: render });
}
