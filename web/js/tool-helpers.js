import { bytesToBase64, escapeHtml } from './util.js';

// Shown by a tool that needs a document when there is none. The tools
// are greyed out in that state, so this is only a safety net.
export function emptyStateHtml() {
  return `
    <div class="drop-zone-empty-state">
      <p class="drop-zone-title">No PDF is open</p>
      <p class="drop-zone-fallback">Drag a PDF into the window, or
        <a href="#" onclick="window.openFileViaBrowse(); return false;">choose a file</a>.</p>
    </div>
  `;
}

export function setStatus(el, message, isError = false) {
  if (!el) return;
  el.textContent = message;
  el.classList.remove('working');
  el.classList.toggle('error', isError);
}

export async function isDocumentLoaded() {
  const info = await window.pywebview.api.get_document_info();
  return info.loaded;
}

export async function fileToBase64(file) {
  return bytesToBase64(new Uint8Array(await file.arrayBuffer()));
}

// Runs one backend job with a progress line: "Compressing... Page 3 of
// 40". The text after the dots comes from the backend while it works.
// Returns the backend answer; an exception becomes a plain error answer.
export async function runJob(statusEl, label, call) {
  const show = (extra) => {
    if (!statusEl || !statusEl.isConnected) return;
    statusEl.classList.remove('error');
    statusEl.classList.add('working');
    statusEl.innerHTML = `<span class="progress-bar"></span><span>${escapeHtml(label)}...${extra ? ` ${escapeHtml(extra)}` : ''}</span>`;
  };
  show('');
  window.clearResult();
  const timer = setInterval(async () => {
    try {
      const p = await window.pywebview.api.get_progress();
      if (p && p.text) show(p.text);
    } catch {
      // the job answer will tell
    }
  }, 300);
  let result;
  try {
    result = await call();
  } catch (err) {
    result = { ok: false, error: `This could not be done: ${err && err.message ? err.message : err}` };
  } finally {
    clearInterval(timer);
  }
  return result || { ok: false, error: 'No answer from the program.' };
}

// What every tool does with the answer of a job. Returns true when the
// job worked. `changedDocument`: the result is now the open document,
// so the page view is loaded again (this rebuilds the active panel).
export async function finishJob(result, getStatusEl, { changedDocument = true } = {}) {
  if (result.cancelled) {
    setStatus(getStatusEl(), '');
    return false;
  }
  if (!result.ok) {
    setStatus(getStatusEl(), result.error || 'This could not be done.', true);
    return false;
  }
  if (changedDocument) await window.notifyDocumentChanged();
  setStatus(getStatusEl(), '');
  window.showResult(result);
  return true;
}
