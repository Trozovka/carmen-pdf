// Overview: with no file, the place to open one; with a file, its pages.
import { isDocumentLoaded } from '../tool-helpers.js';

function startHtml() {
  return `
    <div class="drop-zone-empty-state">
      <p class="drop-zone-what">Join, split, tidy and edit PDF files on your own computer.
        Nothing is uploaded.</p>
      <svg class="drop-zone-icon" viewBox="0 0 48 48" width="56" height="56" aria-hidden="true">
        <path d="M12 4h17l9 9v29a2 2 0 0 1-2 2H12a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>
        <path d="M29 4v9h9" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>
        <path d="M24 34V21m0 0l-5 5m5-5l5 5" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <p class="drop-zone-title">Drag a PDF here</p>
      <p class="drop-zone-fallback">or</p>
      <button id="home-open-btn" class="primary-btn big-btn">Open PDF</button>
      <ol class="start-steps">
        <li>1. Open a PDF.</li>
        <li>2. Pick a tool on the left.</li>
        <li>3. The result is saved as a new file. Your own file is not changed.</li>
      </ol>
    </div>
  `;
}

async function render(panelEl) {
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = startHtml();
    panelEl.querySelector('#home-open-btn').addEventListener('click', () => window.openFileViaBrowse());
    return;
  }
  panelEl.innerHTML = `
    <div class="panel-heading">Pages</div>
    <div class="panel-hint">This is the PDF that is open. Every tool on the left works on it.</div>
    <div id="home-preview"></div>
  `;
  const { renderPageThumbnails } = await import('../pdf-view.js');
  await renderPageThumbnails(panelEl.querySelector('#home-preview'));
}

export function init(registerTool) {
  registerTool('home', { activate: render, onDocumentChanged: render });
}
