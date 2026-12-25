import { forgetDocument, loadCurrentDocument, getLoadedDocument, pictureCounts, releasePagePictures } from './pdf-view.js';
import { fileToBase64 } from './tool-helpers.js';
import { setupSettings, proAllowed } from './settings.js';
import { closeModal, confirmDialog, modalIsOpen, passwordDialog, updateNotice } from './modal.js';
import { TOOLS, nextStepText, plural, toolIsAvailable } from './util.js';

const APP_NAME = 'Carmen PDF';

// Loads a tool's JS only when actually needed, not all of them up front.
const TOOL_LOADERS = {
  home: () => import('./tools/home.js'),
  merge: () => import('./tools/merge.js'),
  images: () => import('./tools/images.js'),
  split: () => import('./tools/split.js'),
  reorder: () => import('./tools/reorder.js'),
  delete: () => import('./tools/delete.js'),
  rotate: () => import('./tools/rotate.js'),
  crop: () => import('./tools/crop.js'),
  sign: () => import('./tools/sign.js'),
  numbers: () => import('./tools/numbers.js'),
  watermark: () => import('./tools/watermark.js'),
  flatten: () => import('./tools/flatten.js'),
  compress: () => import('./tools/compress.js'),
  edit: () => import('./tools/edit.js'),
  redact: () => import('./tools/edit.js'),
  export: () => import('./tools/export.js'),
  details: () => import('./tools/details.js'),
  addpw: () => import('./tools/password.js'),
  removepw: () => import('./tools/password.js'),
};

// Redact is the page editor opened straight on its Redact box, so the
// two share one panel and one set of unsaved changes.
const PANEL_OF = { redact: 'edit' };
const panelOf = (name) => PANEL_OF[name] || name;

// Each tool module registers itself here on first load. A module may
// provide:
//   activate(panelEl, toolName) -- called when the user switches to this tool
//   onDocumentChanged(panelEl)  -- called when the current document changed
//                                  while this tool is the one on screen
//   handleDrop(files) / acceptsFile(file) -- the tool takes dropped files itself
//   hasUnsavedChanges()
const toolModules = {};

export function registerTool(name, module) {
  toolModules[name] = module;
}

async function ensureToolLoaded(name) {
  if (toolModules[name]) return toolModules[name];
  const mod = await TOOL_LOADERS[name]();
  mod.init(registerTool, document);
  return toolModules[name];
}

let activeTool = 'home';
let documentLoaded = false;
// Goes up each time the open document changes. The page editor uses it
// to know whether what it has on screen is still the current document.
window.docVersion = 0;
window.docOpened = 0; // how many files were opened (see finishOpening)

function showToast(message, isError = false) {
  const toast = document.getElementById('toast');
  toast.textContent = message;
  toast.classList.remove('hidden', 'error');
  if (isError) toast.classList.add('error');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.add('hidden'), 5000);
}
window.showToast = showToast;

// --- the line under the top bar: what to do next, or the last result ------

let lastResult = null;

function renderNextLine() {
  const line = document.getElementById('next-line');
  const text = document.getElementById('next-text');
  const openFile = document.getElementById('result-open-file');
  const openFolder = document.getElementById('result-open-folder');
  line.classList.toggle('result', Boolean(lastResult));
  if (lastResult) {
    text.textContent = lastResult.message;
    openFile.classList.toggle('hidden', !lastResult.output_path);
    openFolder.classList.toggle('hidden', !lastResult.output_dir);
  } else {
    text.textContent = nextStepText(activeTool, documentLoaded);
    openFile.classList.add('hidden');
    openFolder.classList.add('hidden');
  }
}

function showResult(result) {
  lastResult = result;
  renderNextLine();
}

function clearResult() {
  lastResult = null;
  renderNextLine();
}
window.showResult = showResult;
window.clearResult = clearResult;

async function openResult(what) {
  if (!lastResult) return;
  const target = what === 'file' ? lastResult.output_path : (lastResult.output_path || lastResult.output_dir);
  const r = await window.pywebview.api.open_result(target, what);
  if (!r.ok) showToast(r.error, true);
}

// --- tools ---------------------------------------------------------------------

function refreshToolButtons() {
  document.querySelectorAll('.tool-btn').forEach((btn) => {
    const available = toolIsAvailable(btn.dataset.tool, documentLoaded);
    btn.disabled = !available;
    btn.title = available ? '' : 'Open a PDF first';
    btn.classList.toggle('active', btn.dataset.tool === activeTool);
  });
  document.getElementById('tool-nav').classList.toggle('no-document', !documentLoaded);
}

// The two tools where the user puts things on the page that are only
// in the file after Save: the page editor (Edit, Redact) and Sign.
const PAGE_WORK_TOOLS = ['edit', 'sign'];

function pageWorkModules() {
  return PAGE_WORK_TOOLS.map((tool) => toolModules[tool]).filter((m) => m && m.hasUnsavedChanges);
}

// Leaving the page editor or Sign (or opening a different file) with
// things on the page that are not saved would lose that work: ask first.
// The program's own box: the browser's box would show the local
// address as its title.
async function confirmDiscardUnsavedEdits() {
  if (pageWorkModules().some((m) => m.hasUnsavedChanges())) {
    return confirmDialog('Changes not saved',
      'You have changes on the page that are not saved. They will be lost. Continue?', 'Continue');
  }
  return true;
}

// Throws away what is on the pages and not saved, in both tools.
function discardPageWork() {
  pageWorkModules().forEach((m) => m.discard && m.discard());
}

// The user agreed to lose what is not saved (or there was nothing).
// Form fields, links and find and replace are already in the backend's
// working document, so the backend has to go back too. What Sign holds
// is only on the screen.
async function discardEditorChanges(leaving) {
  const module = toolModules[leaving];
  if (!module || !module.discard) return;
  const hadChanges = module.hasUnsavedChanges();
  module.discard();
  if (!hadChanges || leaving !== 'edit') return;
  try {
    await window.pywebview.api.discard_unsaved_changes();
    window.docVersion += 1;
    await loadCurrentDocument();
  } catch {
    // the next tool still works on what the backend holds
  }
}

async function switchTool(name) {
  if (!toolIsAvailable(name, documentLoaded)) name = 'home';
  const from = panelOf(activeTool);
  const leavingPageWork = PAGE_WORK_TOOLS.includes(from) && panelOf(name) !== from;
  if (leavingPageWork && !(await confirmDiscardUnsavedEdits())) return;
  if (leavingPageWork) await discardEditorChanges(from);

  activeTool = name;
  lastResult = null;
  refreshToolButtons();
  renderNextLine();
  const panelId = `panel-${panelOf(name)}`;
  document.querySelectorAll('.tool-panel').forEach((panel) => {
    panel.classList.toggle('active', panel.id === panelId);
    // A panel that is not shown gives its page pictures back. Every
    // tool builds its panel again when it is opened.
    if (panel.id !== panelId && panel.firstChild) {
      releasePagePictures(panel);
      panel.replaceChildren();
    }
  });
  const module = await ensureToolLoaded(name);
  if (module && module.activate) {
    try {
      await module.activate(document.getElementById(panelId), name);
    } catch (err) {
      // The user went on to another tool while this one was still
      // building: its panel was emptied under it. Nothing to show.
      if (activeTool === name) throw err;
    }
  }
}
window.switchTool = switchTool;
window.__pictureCounts = pictureCounts;

async function refreshCurrentFileIndicator() {
  const info = await window.pywebview.api.get_document_info();
  const label = document.getElementById('current-file-name');
  documentLoaded = Boolean(info.loaded);
  if (info.loaded) {
    label.textContent = `${info.name} (${plural(info.page_count, 'page')})${info.has_password ? ', password' : ''}`;
    label.title = info.name;
  } else {
    label.textContent = 'No file open';
    label.title = '';
  }
  document.getElementById('close-file-btn').classList.toggle('hidden', !info.loaded);
  refreshToolButtons();
  return info;
}

// Called after ANY action that changes what the current document is:
// opening a file, dropping a file, or a tool producing a new version.
// Loads the new bytes for the page pictures and lets the tool that is
// on screen redraw. Tools that are not on screen draw again when the
// user goes to them, so one change never redraws every panel.
export async function notifyDocumentChanged() {
  window.docVersion += 1;
  const info = await refreshCurrentFileIndicator();
  if (info.loaded) {
    try {
      await loadCurrentDocument();
    } catch (err) {
      showToast(err.message, true);
      return;
    }
  } else {
    forgetDocument();
  }
  if (!toolIsAvailable(activeTool, documentLoaded)) {
    await switchTool('home');
    return;
  }
  renderNextLine();
  const module = toolModules[activeTool];
  if (module && module.onDocumentChanged) {
    await module.onDocumentChanged(document.getElementById(`panel-${panelOf(activeTool)}`), activeTool);
  }
}

// After browse or drop: a protected file asks for its password first.
async function finishOpening(result) {
  if (result.cancelled) return;
  if (result.busy) {
    showToast(result.error, true);
    return;
  }
  if (result.needs_password) {
    const opened = await passwordDialog(result.name, (text) => window.pywebview.api.open_with_password(text));
    if (!opened) {
      await window.pywebview.api.cancel_password_open();
      return;
    }
  } else if (!result.ok) {
    showToast(result.error || 'Could not open that file.', true);
    return;
  }
  discardPageWork();
  lastResult = null;
  // a file that is opened (not a tool result) starts on its first page
  window.docOpened = (window.docOpened || 0) + 1;
  await notifyDocumentChanged();
}

async function loadDroppedFile(file) {
  if (!(await confirmDiscardUnsavedEdits())) return;
  const base64 = await fileToBase64(file);
  await finishOpening(await window.pywebview.api.load_pdf_bytes(file.name, base64));
}

function setupGlobalDragAndDrop() {
  const overlay = document.getElementById('drop-overlay');
  const message = overlay.querySelector('.drop-overlay-message');
  let dragCounter = 0;

  window.addEventListener('dragenter', (e) => {
    e.preventDefault();
    dragCounter += 1;
    const module = toolModules[activeTool];
    message.textContent = module && module.dropHint ? module.dropHint : 'Drop a PDF to open it';
    overlay.classList.add('active');
  });
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('dragleave', (e) => {
    e.preventDefault();
    dragCounter -= 1;
    if (dragCounter <= 0) {
      dragCounter = 0;
      overlay.classList.remove('active');
    }
  });
  window.addEventListener('drop', async (e) => {
    e.preventDefault();
    dragCounter = 0;
    overlay.classList.remove('active');
    if (modalIsOpen()) return;
    const dropped = Array.from(e.dataTransfer.files || []);

    // A tool can take drops for itself (Merge and Images to PDF need
    // several files, not "open this as the current document").
    const activeModule = toolModules[activeTool];
    if (activeModule && activeModule.handleDrop) {
      const own = dropped.filter((f) => activeModule.acceptsFile(f));
      if (own.length) {
        await activeModule.handleDrop(own);
        return;
      }
    }

    const pdfs = dropped.filter((f) => f.name.toLowerCase().endsWith('.pdf'));
    if (pdfs.length === 0) {
      showToast('Drop a PDF file.', true);
      return;
    }
    await loadDroppedFile(pdfs[0]);
  });
}

async function openFileViaBrowse() {
  if (!(await confirmDiscardUnsavedEdits())) return;
  await finishOpening(await window.pywebview.api.browse_pdf());
}
window.openFileViaBrowse = openFileViaBrowse;

async function closeFile() {
  if (!(await confirmDiscardUnsavedEdits())) return;
  discardPageWork();
  const r = await window.pywebview.api.close_document();
  if (!r.ok) {
    showToast(r.error, true);
    return;
  }
  lastResult = null;
  await notifyDocumentChanged();
}

function setupToolbar() {
  document.querySelectorAll('.tool-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTool(btn.dataset.tool));
  });
  document.getElementById('open-file-btn').addEventListener('click', openFileViaBrowse);
  document.getElementById('close-file-btn').addEventListener('click', closeFile);
  document.getElementById('result-open-file').addEventListener('click', () => openResult('file'));
  document.getElementById('result-open-folder').addEventListener('click', () => openResult('folder'));
}

// Runs both at startup (once, silently unless an update is found) and from
// Settings > Check for updates (always reports back, even if
// there's nothing new).
async function checkForUpdates(silentIfNoUpdate) {
  let result;
  try {
    result = await window.pywebview.api.check_for_updates();
  } catch {
    result = { status: 'error' };
  }

  if (result.status === 'update_available') {
    const openPage = await updateNotice(APP_NAME, String(result.latest_version || ''));
    if (openPage && result.url) {
      await window.pywebview.api.open_external_url(result.url);
    }
  } else if (result.status === 'up_to_date' && !silentIfNoUpdate) {
    showToast(`${APP_NAME} is up to date.`);
  } else if (result.status === 'error' && !silentIfNoUpdate) {
    showToast('Could not check for updates. Check your internet connection and try again.', true);
  }
}

function removeStartupOverlay() {
  const overlay = document.getElementById('startup-overlay');
  if (overlay) overlay.remove();
}

async function init() {
  // A hard fallback: if something in the setup below throws or hangs,
  // the overlay must not stay up forever and lock the user out of a
  // working app entirely. Whatever happens, give up waiting after 20s.
  const fallbackTimer = setTimeout(() => {
    console.error('App startup did not finish within 20s -- removing the startup overlay anyway.');
    removeStartupOverlay();
  }, 20000);

  try {
    setupToolbar();
    await setupSettings(checkForUpdates);
    setupGlobalDragAndDrop();
    await refreshCurrentFileIndicator();
    // Only the tool actually shown first needs to be loaded before the
    // app is usable -- the rest load the first time each is clicked.
    await switchTool('home');
  } finally {
    // Only now is it actually safe to click on anything -- see the
    // comment on #startup-overlay in index.html for why this exists.
    clearTimeout(fallbackTimer);
    removeStartupOverlay();
  }

  // Fire-and-forget: silent unless a newer version is actually found, and
  // never blocks the startup overlay from clearing above.
  checkForUpdates(true);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeModal();
});

if (window.pywebview) {
  init();
} else {
  window.addEventListener('pywebviewready', init);
}

export { showToast, getLoadedDocument, proAllowed, TOOLS };

// Exposed for the app's own use (a tool module asking for a refresh
// after a job) and for automated testing via evaluate_js, where ES
// module exports aren't reachable.
window.notifyDocumentChanged = notifyDocumentChanged;
