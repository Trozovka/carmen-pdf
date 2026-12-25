import { emptyStateHtml, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { getLicenceStatus, proAllowed, showLicence } from '../settings.js';
import { escapeHtml, parseSizeMb } from '../util.js';

let panelRef = null;
// The last choice made in this panel. A result becomes the open PDF and
// the panel is built again: the choice and the size stay.
let lastChoice = null;

function template(preset, sizeMb) {
  const checked = (value) => (preset === value ? 'checked' : '');
  const proTag = getLicenceStatus().plan === 'pro' ? '' : '<span class="pro-tag">Pro</span>';
  return `
    <div class="panel-heading">Compress</div>
    <div class="panel-hint">Makes the file smaller. Pictures inside the PDF are stored again at lower quality. Text stays sharp.</div>
    <div class="panel-controls">
      <label><input type="radio" name="compress-preset" value="standard" ${checked('standard')}> Standard</label>
      <label><input type="radio" name="compress-preset" value="strong" ${checked('strong')}> Strong (smaller file, lower picture quality)</label>
      <label><input type="radio" name="compress-preset" value="size" ${checked('size')}> Not bigger than
        <input type="text" id="compress-size" value="${escapeHtml(sizeMb)}" inputmode="decimal" class="tiny-input" aria-label="Largest size in MB"> MB
        (for an email limit)${proTag}</label>
    </div>
    <div class="panel-controls">
      <label><input type="checkbox" id="compress-grey"> Black and white (grey)</label>
      <span class="quiet">Pictures and scans turn grey: a colour scan gets much smaller. Typed text keeps its colour.</span>
    </div>
    <div class="panel-controls">
      <button id="compress-run-btn" class="primary-btn">Compress</button>
      <button id="compress-stop-btn" class="hidden">Stop</button>
      <button id="compress-split-btn" class="hidden">Split by size</button>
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
  const choice = lastChoice || { preset, sizeMb: '5', grey: false };
  panelEl.innerHTML = template(choice.preset, choice.sizeMb);
  panelEl.querySelector('#compress-grey').checked = choice.grey;
  // typing a size chooses that way
  panelEl.querySelector('#compress-size').addEventListener('focus', () => {
    panelEl.querySelector('input[name="compress-preset"][value="size"]').checked = true;
  });
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#compress-preview'));
  panelEl.querySelector('#compress-run-btn').addEventListener('click', runCompress);
  panelEl.querySelector('#compress-stop-btn').addEventListener('click', () => window.pywebview.api.stop_job());
  panelEl.querySelector('#compress-split-btn').addEventListener('click', () => {
    window.splitSizeMb = lastChoice ? lastChoice.sizeMb : '';
    window.switchTool('split');
  });
}

async function runCompress() {
  const status = () => panelRef.querySelector('#compress-status');
  const runBtn = panelRef.querySelector('#compress-run-btn');
  const preset = panelRef.querySelector('input[name="compress-preset"]:checked').value;
  const grey = panelRef.querySelector('#compress-grey').checked;
  const sizeText = panelRef.querySelector('#compress-size').value;
  let call = () => window.pywebview.api.run_compress(preset, grey);
  if (preset === 'size') {
    if (!proAllowed()) {
      showLicence();
      return;
    }
    const mb = parseSizeMb(sizeText);
    if (mb === null) {
      setStatus(status(), 'Type the largest size in MB, like 5.', true);
      return;
    }
    call = () => window.pywebview.api.run_compress_to_size(mb, grey);
  }
  lastChoice = { preset, sizeMb: sizeText, grey };
  runBtn.disabled = true;
  const stopBtn = panelRef.querySelector('#compress-stop-btn');
  stopBtn.classList.toggle('hidden', preset !== 'size');
  const result = await runJob(status(), 'Compressing', call);
  if (runBtn.isConnected) runBtn.disabled = false;
  if (stopBtn.isConnected) stopBtn.classList.add('hidden');
  await finishJob(result, status, { changedDocument: !result.unchanged });
  // The size could not be reached: the way on is Split by size.
  if (result.ok && result.offer_split && panelRef.querySelector('#compress-split-btn')) {
    panelRef.querySelector('#compress-split-btn').classList.remove('hidden');
  }
}

export function init(registerTool) {
  registerTool('compress', { activate: render, onDocumentChanged: render });
}
