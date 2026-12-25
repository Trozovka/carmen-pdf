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
  // the line keeps one line of room; a longer message is shown whole here
  if (message) el.title = message; else el.removeAttribute('title');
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
    statusEl.title = `${label}...${extra ? ` ${extra}` : ''}`;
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

// A small "how it will look" picture for tools that write on pages.
// `call()` asks the backend for one page as PNG; a newer request makes
// an older answer that comes late be dropped.
export function createPreview(boxEl) {
  let latest = 0;
  let timer = null;
  const show = async (call) => {
    const mine = ++latest;
    let r;
    try {
      r = await call();
    } catch {
      r = { ok: false, error: 'The preview could not be made.' };
    }
    if (mine !== latest || !boxEl.isConnected) return;
    if (!r || !r.ok) {
      boxEl.innerHTML = `<div class="preview-note">${escapeHtml((r && r.error) || 'The preview could not be made.')}</div>`;
      return;
    }
    boxEl.innerHTML = `<div class="preview-caption">Preview of page ${r.page + 1}</div>`
      + `<img class="preview-page" alt="Preview of page ${r.page + 1}" src="data:image/png;base64,${r.data}">`;
  };
  return {
    // waits a moment, so typing does not ask for a picture at every key
    soon(call, delay = 350) {
      clearTimeout(timer);
      timer = setTimeout(() => show(call), delay);
    },
    clear(note = '') {
      clearTimeout(timer);
      latest += 1;
      boxEl.innerHTML = note ? `<div class="preview-note">${escapeHtml(note)}</div>` : '';
    },
  };
}

// The panel a Pro tool shows when the trial is over. `points` is a list
// of plain lines. Wires the two buttons itself.
export function showProPanel(panelEl, status, title, points, showLicence) {
  panelEl.innerHTML = `
    <div class="pro-panel">
      <h2>${escapeHtml(title)}</h2>
      <p>The ${Number(status.trial_days) || 30}-day free trial on this computer has ended. All the other tools stay free.</p>
      <ul>${points.map((p) => `<li>${escapeHtml(p)}</li>`).join('')}</ul>
      <p><strong>${escapeHtml(status.price || '')}.</strong> No subscription.</p>
      <div class="panel-controls">
        <button id="pro-buy-btn" class="primary-btn">Buy Pro</button>
        <button id="pro-key-btn">I have a licence key</button>
      </div>
    </div>`;
  panelEl.querySelector('#pro-buy-btn').addEventListener('click', async () => {
    const r = await window.pywebview.api.open_external_url(status.buy_url);
    if (!r.ok) window.showToast(r.error, true);
  });
  panelEl.querySelector('#pro-key-btn').addEventListener('click', showLicence);
}
