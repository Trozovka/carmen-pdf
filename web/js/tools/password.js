// Add password / Remove password. Two tools, one file.
import { emptyStateHtml, finishJob, runJob, setStatus } from '../tool-helpers.js';
import { newPasswordProblem } from '../util.js';

const panels = { addpw: null, removepw: null };

function addTemplate(hasPassword) {
  return `
    <div class="panel-heading">Add password</div>
    <div class="panel-hint">The result can only be opened by someone who has the password.
      ${hasPassword ? 'This file already has a password. A new one replaces it.' : ''}</div>
    <div class="form-grid narrow">
      <label for="addpw-first">Password</label><input type="password" id="addpw-first" autocomplete="new-password">
      <label for="addpw-second">Same password again</label><input type="password" id="addpw-second" autocomplete="new-password">
    </div>
    <div class="panel-controls">
      <label><input type="checkbox" id="addpw-show"> Show the password</label>
      <button id="addpw-run-btn" class="primary-btn">Add password</button>
    </div>
    <div id="addpw-status" class="status-message"></div>
    <p class="panel-note">Write the password down in a safe place. Without it the file cannot be opened, and nobody can get it back for you.
      A short or easy password can be guessed.</p>
  `;
}

function removeTemplate(hasPassword) {
  if (!hasPassword) {
    return `
      <div class="panel-heading">Remove password</div>
      <div class="panel-hint">This file has no password. There is nothing to remove.</div>
    `;
  }
  return `
    <div class="panel-heading">Remove password</div>
    <div class="panel-hint">The result opens without a password. Type the password of this file once more to remove it.</div>
    <div class="form-grid narrow">
      <label for="removepw-password">Password</label><input type="password" id="removepw-password" autocomplete="off">
    </div>
    <div class="panel-controls">
      <button id="removepw-run-btn" class="primary-btn">Remove password</button>
    </div>
    <div id="removepw-status" class="status-message"></div>
  `;
}

async function render(panelEl, toolName) {
  const name = toolName || (panelEl.id === 'panel-addpw' ? 'addpw' : 'removepw');
  panels[name] = panelEl;
  const info = await window.pywebview.api.get_document_info();
  if (!info.loaded) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }

  if (name === 'addpw') {
    panelEl.innerHTML = addTemplate(info.has_password);
    const first = panelEl.querySelector('#addpw-first');
    const second = panelEl.querySelector('#addpw-second');
    panelEl.querySelector('#addpw-show').addEventListener('change', (e) => {
      first.type = second.type = e.target.checked ? 'text' : 'password';
    });
    const status = () => panels.addpw.querySelector('#addpw-status');
    const run = async () => {
      const problem = newPasswordProblem(first.value, second.value);
      if (problem) {
        setStatus(status(), problem, true);
        return;
      }
      const btn = panelEl.querySelector('#addpw-run-btn');
      btn.disabled = true;
      const result = await runJob(status(), 'Adding the password', () => window.pywebview.api.run_add_password(first.value));
      btn.disabled = false;
      await finishJob(result, status);
    };
    panelEl.querySelector('#addpw-run-btn').addEventListener('click', run);
    second.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
    return;
  }

  panelEl.innerHTML = removeTemplate(info.has_password);
  if (!info.has_password) return;
  const input = panelEl.querySelector('#removepw-password');
  const status = () => panels.removepw.querySelector('#removepw-status');
  const run = async () => {
    const btn = panelEl.querySelector('#removepw-run-btn');
    btn.disabled = true;
    const result = await runJob(status(), 'Removing the password', () => window.pywebview.api.run_remove_password(input.value));
    btn.disabled = false;
    await finishJob(result, status);
  };
  panelEl.querySelector('#removepw-run-btn').addEventListener('click', run);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
}

export function init(registerTool) {
  registerTool('addpw', { activate: render, onDocumentChanged: render });
  registerTool('removepw', { activate: render, onDocumentChanged: render });
}
