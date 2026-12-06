import { emptyStateHtml, finishJob, isDocumentLoaded, runJob } from '../tool-helpers.js';

let panelRef = null;

function template() {
  return `
    <div class="panel-heading">Rotate</div>
    <div class="panel-hint">Turns pages clockwise. All pages, or only the ones you type.</div>
    <div class="panel-controls">
      <label><input type="radio" name="rotate-degrees" value="90" checked> 90° right</label>
      <label><input type="radio" name="rotate-degrees" value="180"> 180°</label>
      <label><input type="radio" name="rotate-degrees" value="270"> 90° left</label>
    </div>
    <div class="panel-controls">
      <label><input type="checkbox" id="rotate-all-pages" checked> All pages</label>
      <label for="rotate-pages">or only pages</label>
      <input type="text" id="rotate-pages" placeholder="1,3,5-8" disabled>
      <button id="rotate-run-btn" class="primary-btn">Rotate</button>
    </div>
    <div id="rotate-status" class="status-message"></div>
    <div id="rotate-preview"></div>
  `;
}

async function render(panelEl) {
  panelRef = panelEl;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  panelEl.innerHTML = template();
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#rotate-preview'));

  const allPagesCheckbox = panelEl.querySelector('#rotate-all-pages');
  const pagesInput = panelEl.querySelector('#rotate-pages');
  allPagesCheckbox.addEventListener('change', () => {
    pagesInput.disabled = allPagesCheckbox.checked;
    if (!pagesInput.disabled) pagesInput.focus();
  });

  panelEl.querySelector('#rotate-run-btn').addEventListener('click', runRotate);
}

async function runRotate() {
  const status = () => panelRef.querySelector('#rotate-status');
  const runBtn = panelRef.querySelector('#rotate-run-btn');
  const degrees = Number(panelRef.querySelector('input[name="rotate-degrees"]:checked').value);
  const allPages = panelRef.querySelector('#rotate-all-pages').checked;
  const pageSpec = allPages ? '' : panelRef.querySelector('#rotate-pages').value;
  if (!allPages && !pageSpec.trim()) {
    const el = status();
    el.textContent = 'Type the pages to rotate, or tick "All pages".';
    el.classList.add('error');
    return;
  }
  runBtn.disabled = true;
  const result = await runJob(status(), 'Rotating', () => window.pywebview.api.run_rotate(pageSpec, degrees));
  runBtn.disabled = false;
  await finishJob(result, status);
}

export function init(registerTool) {
  registerTool('rotate', { activate: render, onDocumentChanged: render });
}
