// One dialog at a time, in the app's own look. Used by Settings, the
// password question and "are you sure" questions.
import { escapeHtml } from './util.js';

let onClose = null;

export function closeModal() {
  document.getElementById('modal-root').innerHTML = '';
  const fn = onClose;
  onClose = null;
  if (fn) fn();
}

export function modalIsOpen() {
  return document.getElementById('modal-root').childElementCount > 0;
}

// html is the app's own text. Anything that comes from outside (file
// names, messages) must be escaped by the caller.
export function openModal(html, { wide = false, whenClosed = null } = {}) {
  if (modalIsOpen()) closeModal();
  const root = document.getElementById('modal-root');
  root.innerHTML = `<div class="modal-back"><div class="modal${wide ? ' wide' : ''}" role="dialog" aria-modal="true">${html}</div></div>`;
  onClose = whenClosed;
  const back = root.querySelector('.modal-back');
  back.addEventListener('mousedown', (e) => {
    if (e.target === back) closeModal();
  });
  root.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', closeModal));
  return root.querySelector('.modal');
}

// The "new version is ready" notice, with the program's icon. Resolves
// true (open the download page) or false (Later, Escape, click outside).
export function updateNotice(appName, version) {
  return new Promise((resolve) => {
    let answer = false;
    const m = openModal(`
      <div class="about-head">
        <img class="app-icon" src="img/app-icon.png" alt="" width="48" height="48">
        <h2>A new version is ready</h2>
      </div>
      <p>${escapeHtml(appName)} ${escapeHtml(version)} is ready. Open the download page?</p>
      <div class="modal-actions">
        <button data-close>Later</button>
        <button id="update-open" class="primary-btn">Open the download page</button>
      </div>
    `, { whenClosed: () => resolve(answer) });
    const ok = m.querySelector('#update-open');
    ok.addEventListener('click', () => {
      answer = true;
      closeModal();
    });
    ok.focus();
  });
}

// Resolves true (OK) or false (Cancel, Escape, click outside).
export function confirmDialog(title, text, okLabel = 'OK', cancelLabel = 'Cancel') {
  return new Promise((resolve) => {
    let answer = false;
    const m = openModal(`
      <h2>${escapeHtml(title)}</h2>
      <p>${escapeHtml(text)}</p>
      <div class="modal-actions">
        <button data-close>${escapeHtml(cancelLabel)}</button>
        <button id="confirm-ok" class="primary-btn">${escapeHtml(okLabel)}</button>
      </div>`, { whenClosed: () => resolve(answer) });
    const ok = m.querySelector('#confirm-ok');
    ok.addEventListener('click', () => {
      answer = true;
      closeModal();
    });
    ok.focus();
  });
}

// Asks for the password of a protected file. `tryPassword(text)` returns
// the backend answer; the dialog stays open and shows the message while
// the password is wrong. Resolves the good answer, or null on Cancel.
export function passwordDialog(fileName, tryPassword) {
  return new Promise((resolve) => {
    let good = null;
    const m = openModal(`
      <h2>This file has a password</h2>
      <p><strong>${escapeHtml(fileName)}</strong> can only be opened with its password.</p>
      <input type="password" id="open-password" placeholder="Password" autocomplete="off">
      <div id="open-password-status" class="status-message"></div>
      <div class="modal-actions">
        <button data-close>Cancel</button>
        <button id="open-password-ok" class="primary-btn">Open</button>
      </div>`, { whenClosed: () => resolve(good) });
    const input = m.querySelector('#open-password');
    const out = m.querySelector('#open-password-status');
    const ok = m.querySelector('#open-password-ok');
    const run = async () => {
      ok.disabled = true;
      out.classList.remove('error');
      out.textContent = 'Opening...';
      let r;
      try {
        r = await tryPassword(input.value);
      } catch {
        r = { ok: false, error: 'The file could not be opened.' };
      }
      ok.disabled = false;
      if (r.ok) {
        good = r;
        closeModal();
        return;
      }
      out.classList.add('error');
      out.textContent = r.error || 'The file could not be opened.';
      input.select();
    };
    ok.addEventListener('click', run);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') run();
    });
    input.focus();
  });
}
