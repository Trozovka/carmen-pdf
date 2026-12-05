import { loadCurrentDocument, getLoadedDocument } from './pdf-view.js';
import { fileToBase64 } from './tool-helpers.js';
import { setupSettings, proAllowed } from './settings.js';

const TOOLS = ['merge', 'split', 'reorder', 'delete', 'rotate', 'compress', 'edit'];

// Loads a tool's JS only when actually needed, not all 8 up front --
// each is small on its own, but fetching+parsing all of them
// concurrently at startup (most of which the user may never even
// click into this session) was real, avoidable work sitting in the
// critical path before the app became usable.
const TOOL_LOADERS = {
  merge: () => import('./tools/merge.js'),
  split: () => import('./tools/split.js'),
  reorder: () => import('./tools/reorder.js'),
  delete: () => import('./tools/delete.js'),
  rotate: () => import('./tools/rotate.js'),
  compress: () => import('./tools/compress.js'),
  edit: () => import('./tools/edit.js'),
};

// Each tool module registers itself here on first load. A module may
// provide:
//   activate(panelEl)         -- called when the user switches to this tool
//   onDocumentChanged(panelEl) -- called whenever the current document
//                                 loads or changes (new file, or a batch
//                                 tool/edit produced a new version)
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

let activeTool = 'edit';

function showToast(message, isError = false) {
  const toast = document.getElementById('toast');
  toast.textContent = message;
  toast.classList.remove('hidden', 'error');
  if (isError) toast.classList.add('error');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.add('hidden'), 4000);
}
window.showToast = showToast;

// Leaving Edit mode (or opening/dropping a different file, see below)
// with pending, un-Saved changes would silently lose that work -- ask
// first. Only Edit mode tracks "pending" state; the batch tools have
// none, since each of their actions is already committed once it runs.
function confirmDiscardUnsavedEdits() {
  const editModule = toolModules.edit;
  if (editModule && editModule.hasUnsavedChanges && editModule.hasUnsavedChanges()) {
    return window.confirm('You have unsaved changes in Edit mode that will be lost. Continue?');
  }
  return true;
}

async function switchTool(name) {
  if (activeTool === 'edit' && name !== 'edit' && !confirmDiscardUnsavedEdits()) {
    return;
  }
  activeTool = name;
  document.querySelectorAll('.tool-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tool === name);
  });
  document.querySelectorAll('.tool-panel').forEach((panel) => {
    panel.classList.toggle('active', panel.id === `panel-${name}`);
  });
  const panelEl = document.getElementById(`panel-${name}`);
  const module = await ensureToolLoaded(name);
  if (module && module.activate) {
    module.activate(panelEl);
  }
}

async function refreshCurrentFileIndicator() {
  const info = await window.pywebview.api.get_document_info();
  const label = document.getElementById('current-file-name');
  if (info.loaded) {
    label.textContent = `${info.name} (${info.page_count} page${info.page_count === 1 ? '' : 's'})`;
  } else {
    label.textContent = 'No file open';
  }
  return info;
}

// Called after ANY action that changes what the current document is:
// opening a file, dropping a file, or a batch tool / edit producing a
// new version. Refreshes the pdf.js view and lets every tool panel
// know so whichever one is visible (or will be next) can redraw.
export async function notifyDocumentChanged() {
  const info = await refreshCurrentFileIndicator();
  if (info.loaded) {
    try {
      await loadCurrentDocument();
    } catch (err) {
      showToast(err.message, true);
      return;
    }
  }
  // Awaited so that by the time notifyDocumentChanged() itself resolves,
  // every panel (including whichever one triggered this, mid-way through
  // its own run/save handler) has FULLY finished rebuilding -- callers
  // that touch their panel's DOM right after awaiting this would
  // otherwise race their own panel's async re-render.
  await Promise.all(
    TOOLS.map((name) => {
      const module = toolModules[name];
      if (module && module.onDocumentChanged) {
        return module.onDocumentChanged(document.getElementById(`panel-${name}`));
      }
      return null;
    }),
  );
}

async function loadDroppedFile(file) {
  if (!confirmDiscardUnsavedEdits()) return;
  const base64 = await fileToBase64(file);
  const result = await window.pywebview.api.load_pdf_bytes(file.name, base64);
  if (!result.ok) {
    showToast(result.error || 'Could not open that file.', true);
    return;
  }
  await notifyDocumentChanged();
}

function setupGlobalDragAndDrop() {
  const overlay = document.getElementById('drop-overlay');
  let dragCounter = 0;

  window.addEventListener('dragenter', (e) => {
    e.preventDefault();
    dragCounter += 1;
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
    const files = Array.from(e.dataTransfer.files || []).filter((f) =>
      f.name.toLowerCase().endsWith('.pdf'),
    );
    if (files.length === 0) {
      showToast('Drop a PDF file.', true);
      return;
    }

    // A tool can claim drops for itself (Merge needs several files at
    // once, not "open this as the current document") by exporting
    // handleDrop() -- otherwise dropping anywhere loads a single file
    // as the current document, regardless of which tool is showing.
    const activeModule = toolModules[activeTool];
    if (activeModule && activeModule.handleDrop) {
      await activeModule.handleDrop(files);
      return;
    }

    await loadDroppedFile(files[0]);
  });
}

async function openFileViaBrowse() {
  if (!confirmDiscardUnsavedEdits()) return;
  const result = await window.pywebview.api.browse_pdf();
  if (result.cancelled) return;
  if (!result.ok) {
    showToast(result.error || 'Could not open that file.', true);
    return;
  }
  await notifyDocumentChanged();
}
// Drag-and-drop is the primary way to open a file (see the empty-state
// drop zone in tool-helpers.js); this stays reachable as a fallback
// "or click to browse" link there, but there's no standalone toolbar
// button for it anymore.
window.openFileViaBrowse = openFileViaBrowse;

function setupToolbar() {
  document.querySelectorAll('.tool-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      switchTool(btn.dataset.tool);
    });
  });
}

const APP_NAME = 'Simple PDF Editor';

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
    const openPage = window.confirm(
      `New Update Available\n\nA new version of ${APP_NAME} is available: v${result.latest_version}.\n\nOpen the download page?`,
    );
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
  // working app entirely -- that would be worse than the bug it's
  // fixing. Whatever happens, give up waiting after 20s.
  const fallbackTimer = setTimeout(() => {
    console.error('App startup did not finish within 20s -- removing the startup overlay anyway.');
    removeStartupOverlay();
  }, 20000);

  try {
    setupToolbar();
    await setupSettings(checkForUpdates);
    // Free version: open on a free tool, not on the Pro editor.
    if (!proAllowed()) activeTool = 'compress';
    setupGlobalDragAndDrop();
    await refreshCurrentFileIndicator();
    // Only the tool actually shown first needs to be loaded before the
    // app is usable -- the rest load on demand the first time each is
    // clicked (see ensureToolLoaded()).
    await switchTool(activeTool);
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

if (window.pywebview) {
  init();
} else {
  window.addEventListener('pywebviewready', init);
}

export { showToast, getLoadedDocument };

// Exposed for the app's own use in edge cases (e.g. a tool module
// triggering a refresh after an async operation) and for automated
// testing via evaluate_js, where ES module exports aren't reachable.
window.notifyDocumentChanged = notifyDocumentChanged;
