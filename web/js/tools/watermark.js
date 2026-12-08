// Watermark (Pro): a text or a picture across the pages, see-through.
import {
  createPreview, emptyStateHtml, fileToBase64, finishJob, isDocumentLoaded, runJob, setStatus, showProPanel,
} from '../tool-helpers.js';
import { getLicenceStatus, onLicenceChanged, proAllowed, showLicence } from '../settings.js';
import { escapeHtml, firstPageOfSpec } from '../util.js';

let panelRef = null;
let preview = null;
let picture = null; // { name, base64 } once a picture is chosen

function template() {
  return `
    <div class="panel-heading">Watermark</div>
    <div class="panel-hint">Puts a text or a picture across the pages, see-through, on top of what is there.</div>
    <div class="two-col">
      <div class="two-col-form">
        <div class="panel-controls">
          <label><input type="radio" name="watermark-kind" value="text" checked> Text</label>
          <label><input type="radio" name="watermark-kind" value="picture"> Picture</label>
        </div>
        <div id="watermark-text-row">
          <input type="text" id="watermark-text" value="COPY" maxlength="80" class="wide-input" aria-label="Watermark text">
          <div class="quick-row">
            <button data-quick="COPY">COPY</button>
            <button data-quick="DRAFT">DRAFT</button>
            <button data-quick="For port clearance only">For port clearance only</button>
          </div>
        </div>
        <div id="watermark-picture-row" class="hidden">
          <div class="panel-controls">
            <button id="watermark-choose-btn">Choose picture</button>
            <span id="watermark-picture-name" class="quiet">No picture chosen. PNG or JPG.</span>
          </div>
          <input type="file" id="watermark-file" accept="image/png,image/jpeg" class="hidden">
        </div>
        <div class="form-grid tight">
          <label>Direction</label>
          <div class="inline-choices">
            <label><input type="radio" name="watermark-direction" value="diagonal" checked> Diagonal</label>
            <label><input type="radio" name="watermark-direction" value="straight"> Straight</label>
          </div>
          <label for="watermark-size">Size</label>
          <select id="watermark-size" class="medium-input">
            <option value="small">Small</option>
            <option value="medium" selected>Medium</option>
            <option value="large">Large</option>
          </select>
          <label for="watermark-opacity">Strength</label>
          <div class="inline-choices">
            <input type="range" id="watermark-opacity" min="5" max="100" step="5" value="30">
            <span id="watermark-opacity-value" class="quiet">30 %</span>
          </div>
          <label id="watermark-colour-label">Colour</label>
          <div class="inline-choices" id="watermark-colour-row">
            <label><input type="radio" name="watermark-colour" value="grey" checked> Grey</label>
            <label><input type="radio" name="watermark-colour" value="red"> Red</label>
          </div>
          <label for="watermark-pages">Pages</label>
          <input type="text" id="watermark-pages" placeholder="all pages, or 1,3,5-8" class="medium-input">
        </div>
        <div class="panel-controls">
          <button id="watermark-run-btn" class="primary-btn">Add watermark</button>
        </div>
        <div id="watermark-status" class="status-message"></div>
      </div>
      <div id="watermark-preview" class="preview-box"></div>
    </div>
  `;
}

function checked(name) {
  return panelRef.querySelector(`input[name="${name}"]:checked`).value;
}

function readOptions() {
  const isPicture = checked('watermark-kind') === 'picture';
  return {
    text: isPicture ? '' : panelRef.querySelector('#watermark-text').value.trim(),
    image: isPicture && picture ? picture.base64 : null,
    diagonal: checked('watermark-direction') === 'diagonal',
    size: panelRef.querySelector('#watermark-size').value,
    opacity: Number(panelRef.querySelector('#watermark-opacity').value),
    color: checked('watermark-colour'),
    pages: panelRef.querySelector('#watermark-pages').value.trim(),
  };
}

// '' when there is something to put on the page, else what is missing.
function missing(options) {
  if (checked('watermark-kind') === 'picture') return options.image ? '' : 'Choose a picture first.';
  return options.text ? '' : 'Type the watermark text first.';
}

function refresh() {
  if (!preview) return;
  const isPicture = checked('watermark-kind') === 'picture';
  panelRef.querySelector('#watermark-text-row').classList.toggle('hidden', isPicture);
  panelRef.querySelector('#watermark-picture-row').classList.toggle('hidden', !isPicture);
  // the colour is for text; a picture keeps its own colours
  panelRef.querySelector('#watermark-colour-label').classList.toggle('hidden', isPicture);
  panelRef.querySelector('#watermark-colour-row').classList.toggle('hidden', isPicture);
  panelRef.querySelector('#watermark-opacity-value').textContent = `${panelRef.querySelector('#watermark-opacity').value} %`;
  const options = readOptions();
  const problem = missing(options);
  if (problem) {
    preview.clear(problem);
    return;
  }
  preview.soon(() => window.pywebview.api.preview_watermark(options, firstPageOfSpec(options.pages)));
}

async function render(panelEl) {
  panelRef = panelEl;
  preview = null;
  if (!proAllowed()) {
    showProPanel(panelEl, getLicenceStatus(), 'Watermark is part of Pro', [
      'A text across the pages: COPY, DRAFT, For port clearance only, or your own words',
      'Or a picture, like a company logo',
      'Diagonal or straight, grey or red, as strong as you want',
    ], showLicence);
    return;
  }
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  panelEl.innerHTML = template();
  preview = createPreview(panelEl.querySelector('#watermark-preview'));
  if (picture) {
    panelEl.querySelector('#watermark-picture-name').textContent = picture.name;
  }

  panelEl.querySelectorAll('[data-quick]').forEach((btn) => btn.addEventListener('click', () => {
    panelEl.querySelector('#watermark-text').value = btn.dataset.quick;
    refresh();
  }));
  panelEl.querySelector('#watermark-choose-btn').addEventListener('click', () => panelEl.querySelector('#watermark-file').click());
  panelEl.querySelector('#watermark-file').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    picture = { name: file.name, base64: await fileToBase64(file) };
    panelEl.querySelector('#watermark-picture-name').innerHTML = escapeHtml(file.name);
    refresh();
  });
  panelEl.querySelectorAll('input:not([type="file"]), select').forEach((el) => {
    el.addEventListener('input', refresh);
    el.addEventListener('change', refresh);
  });
  panelEl.querySelector('#watermark-run-btn').addEventListener('click', run);
  refresh();
}

async function run() {
  const status = () => panelRef.querySelector('#watermark-status');
  const runBtn = panelRef.querySelector('#watermark-run-btn');
  const options = readOptions();
  const problem = missing(options);
  if (problem) {
    setStatus(status(), problem, true);
    return;
  }
  runBtn.disabled = true;
  const result = await runJob(status(), 'Adding the watermark', () => window.pywebview.api.run_watermark(options));
  if (runBtn.isConnected) runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('watermark', { activate: render, onDocumentChanged: render });
  // Unlocking Pro while the Pro panel is on screen: show the tool at once.
  onLicenceChanged(() => {
    if (panelRef && panelRef.classList.contains('active') && panelRef.querySelector('.pro-panel') && proAllowed()) render(panelRef);
  });
}
