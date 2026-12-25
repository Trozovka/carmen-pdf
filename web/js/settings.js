// Settings (the gear, top right): How to use, Preferences, Licence,
// Check for updates, Suggest an improvement, About. Also keeps the plan
// tag in the top bar and the PRO tags in the tool list up to date.
import { closeModal, confirmDialog, openModal } from './modal.js';
import { setStatus } from './tool-helpers.js';
import { escapeHtml, plural } from './util.js';

const api = () => window.pywebview.api;
let status = { plan: 'free', trial_days_left: 0, price: '', buy_url: '', trial_days: 30 };
const listeners = [];

export function getLicenceStatus() {
  return status;
}

export function proAllowed() {
  return status.plan === 'pro' || status.plan === 'trial';
}

export function onLicenceChanged(fn) {
  listeners.push(fn);
}

function planLine() {
  if (status.plan === 'pro') return 'Pro is active on this computer';
  if (status.plan === 'trial') return `Free trial of Pro: ${plural(status.trial_days_left, 'day')} left`;
  return 'Free version';
}

export async function refreshLicence() {
  try {
    status = await api().get_licence_status();
  } catch {
    // keep the last known status
  }
  // Pro ended at this start (refunded, or now on another computer): one line, once.
  if (status.start_notice) window.showToast(status.start_notice);
  const tag = document.getElementById('plan-tag');
  tag.textContent = status.plan === 'pro' ? 'Pro' : status.plan === 'trial'
    ? `Pro trial: ${plural(status.trial_days_left, 'day')} left` : 'Free version';
  tag.classList.remove('hidden');
  document.querySelectorAll('.pro-tag').forEach((el) => el.classList.toggle('hidden', status.plan === 'pro'));
  document.getElementById('menu-licence-line').textContent = planLine();
  listeners.forEach((fn) => fn(status));
  return status;
}

function wireLinks(modal) {
  modal.querySelectorAll('a[data-url]').forEach((a) => a.addEventListener('click', async (e) => {
    e.preventDefault();
    const r = await api().open_external_url(a.dataset.url);
    if (!r.ok) window.showToast(r.error, true);
  }));
}

export function showHowTo() {
  openModal(`
    <h2>How to use</h2>
    <ol class="howto-steps">
      <li><strong>Open a PDF.</strong> Press "Open PDF", or drag the file into the window.</li>
      <li><strong>Pick a tool on the left.</strong> The line under the top bar tells you what to do next.</li>
      <li><strong>Press the button of the tool.</strong> The result is a new file. Your own file is not changed.</li>
      <li><strong>Find the result.</strong> Press "Open file" or "Open folder" on the result line.</li>
    </ol>
    <h3>The tools</h3>
    <ul class="howto-list">
      <li><strong>Merge PDFs</strong> and <strong>Images to PDF</strong> take several files of their own. Add them, put them in order, press the button.
        Merge can also mix two files page by page: the fronts in one file, the backs in the other.</li>
      <li><strong>Split / Extract, Reorder, Delete Pages, Rotate</strong> work on the pages of the open PDF. Pages are typed like 1,3,5-8.
        Split can also make parts not bigger than a size you type (for email), or cut each page in half.</li>
      <li><strong>Crop</strong>: draw a box on the page, or let the white margins be trimmed. The rest is hidden, not deleted.</li>
      <li><strong>Sign</strong>: draw your signature once or load a picture of it. It is kept for next time.
        Click it, click on the page, move it, press Save. Date and Text add the date, your name and rank.</li>
      <li><strong>Edit</strong>: add text, shapes, pictures, highlight, fill forms, add links. Nothing is in the file until you press Save.
        The Size of text is in points, the same as in the saved PDF. A long line breaks at the edge of the page; pull the side of the text box to make it narrower.</li>
      <li><strong>Redact</strong>: draw a box and press Save. It removes the text under the box. Open the result and check it before you send it.</li>
      <li><strong>Page numbers</strong> writes page numbers and a header or footer line on the pages.</li>
      <li><strong>Watermark</strong> puts a text like COPY or DRAFT, or a picture, across the pages.</li>
      <li><strong>Compress</strong> makes the file smaller. Pictures in the file lose some quality. "Black and white (grey)" makes a colour scan much smaller. "Not bigger than 5 MB" (Pro) makes the file fit a mail limit with the best picture quality that fits; when it cannot fit, use Split by size.</li>
      <li><strong>Flatten</strong> makes filled form fields and notes part of the page, so they can not be changed.</li>
      <li><strong>Export</strong> saves each page as a picture (PNG, JPG or TIFF), the text as a text file, or the pictures inside the PDF.</li>
      <li><strong>Document details</strong> changes title, author, subject and keywords.</li>
      <li><strong>Add password</strong> and <strong>Remove password</strong>: the file asks for the password when it is opened. To remove it you must type it.</li>
    </ul>
    <h3>Where the results go</h3>
    <p>Settings &gt; Preferences: the Carmen PDF folder in Documents, beside your own file, or ask each time.
       A file that is already there is never replaced without asking. The new one gets a number, like "report (1).pdf".</p>
    <div class="modal-actions"><button data-close class="primary-btn">Close</button></div>
  `, { wide: true });
}

export async function showPreferences() {
  let prefs;
  try {
    prefs = await api().get_preferences();
  } catch {
    prefs = { ok: false };
  }
  if (!prefs.ok) {
    window.showToast('The preferences could not be read.', true);
    return;
  }
  const radio = (value, title, note) => `
    <label class="choice">
      <input type="radio" name="pref-output" value="${value}" ${prefs.output_mode === value ? 'checked' : ''}>
      <span><strong>${title}</strong><small>${note}</small></span>
    </label>`;
  const m = openModal(`
    <h2>Preferences</h2>
    <h3>Where results are saved</h3>
    ${radio('app_folder', 'In the Carmen PDF folder', escapeHtml(prefs.output_folder || 'Documents'))}
    ${radio('beside_source', 'Beside the file I opened', 'Same folder as your own file. Your file is not replaced.')}
    ${radio('ask', 'Ask each time', 'A Save As window opens for every result.')}
    <h3>Compress</h3>
    <label class="field-row">Strength to start with
      <select id="pref-compress">
        <option value="standard" ${prefs.compress_preset === 'standard' ? 'selected' : ''}>Standard</option>
        <option value="strong" ${prefs.compress_preset === 'strong' ? 'selected' : ''}>Strong (smaller file, lower picture quality)</option>
      </select>
    </label>
    <div id="pref-status" class="status-message"></div>
    <div class="modal-actions"><button data-close class="primary-btn">Close</button></div>
  `);
  const out = m.querySelector('#pref-status');
  const save = async (changes) => {
    let r;
    try {
      r = await api().set_preferences(changes);
    } catch {
      r = { ok: false, error: 'The preferences could not be saved.' };
    }
    setStatus(out, r.ok ? 'Saved.' : r.error, !r.ok);
    return r;
  };
  m.querySelectorAll('input[name="pref-output"]').forEach((el) => el.addEventListener('change', () => {
    if (el.checked) save({ output_mode: el.value });
  }));
  m.querySelector('#pref-compress').addEventListener('change', (e) => save({ compress_preset: e.target.value }));
}

// The quiet lines of the licence screen (clock set back, owner code, offline allowance, renew, Pro ended).
function licenceLines() {
  const lines = [status.clock_line, status.owner_line, status.offline_line, status.renew_line, status.notice].filter(Boolean);
  return lines.map((t) => `<p>${escapeHtml(t)}</p>`).join('');
}

function lostKeyLine() {
  return `<p class="small">Lost your key? On <a href="#" data-url="${escapeHtml(status.lost_key_url || '')}">captainmunar.com</a>
    press "${escapeHtml(status.lost_key_button || '')}".</p>`;
}

async function moveAway() {
  const yes = await confirmDialog(status.release_title, status.release_text, 'Move', 'Cancel');
  if (!yes) { showLicence(); return; }
  let r;
  try { r = await api().move_licence_away(); } catch { r = { ok: false, error: 'The key could not be checked. Please try again.' }; }
  await refreshLicence();
  if (r.ok) { window.showToast(r.message); showLicence(); return; }
  showLicence({ error: r.error });
}

const CHECK_FAILED = 'The key could not be checked. Please try again.';

// The box for the 6-digit code emailed to the buyer when the licence
// moves to this computer. Cancel goes back to the key box; nothing
// changes on the other computer before the right code is sent.
function showCodeBox(key, first) {
  const m = openModal(`
    <h2>${escapeHtml(first.title)}</h2>
    <p id="code-text">${escapeHtml(first.text)}</p>
    <input type="text" id="move-code" class="code-input" inputmode="numeric" autocomplete="off"
           spellcheck="false" maxlength="20" placeholder="${escapeHtml(first.hint)}">
    <div id="code-status" class="status-message"></div>
    <div class="modal-actions">
      <button id="code-cancel">Cancel</button>
      <button id="code-again">${escapeHtml(first.again)}</button>
      <button id="code-move" class="primary-btn">${escapeHtml(first.move)}</button>
    </div>
  `);
  const input = m.querySelector('#move-code');
  const out = m.querySelector('#code-status');
  const cancel = m.querySelector('#code-cancel');
  const again = m.querySelector('#code-again');
  const move = m.querySelector('#code-move');
  let stopped = false;
  const busy = (on) => {
    cancel.disabled = on;
    again.disabled = on || stopped;
    move.disabled = on || stopped;
    input.disabled = on || stopped;
  };
  const say = (text, isError) => {
    setStatus(out, text, !!isError);
  };
  const fail = (r) => {
    if (r.stops) stopped = true;
    if (r.clear) input.value = '';
    say(r.error || CHECK_FAILED, true);
  };
  const done = async () => {
    await refreshLicence();
    closeModal();
    window.showToast('Pro is unlocked on this computer.');
  };
  const call = async (fn) => {
    try { return await fn(); } catch { return { ok: false, error: CHECK_FAILED }; }
  };
  const run = async () => {
    if (move.disabled) return;
    busy(true);
    say('Moving the licence...');
    const r = await call(() => api().activate_licence(key, true, input.value));
    if (r.ok) { await done(); return; }
    fail(r);
    busy(false);
    if (!stopped) input.focus();
  };
  move.addEventListener('click', run);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
  again.addEventListener('click', async () => {
    busy(true);
    say('Sending the code...');
    const r = await call(() => api().send_move_code(key));
    if (r.ok) { await done(); return; }
    if (r.ask_code) {
      m.querySelector('#code-text').textContent = r.text;
      input.value = '';
      say(r.sent_again);
    } else {
      fail(r);
    }
    busy(false);
    if (!stopped) input.focus();
  });
  cancel.addEventListener('click', () => showLicence({ key }));
  input.focus();
}

async function activateKey(key, out, btn) {
  btn.disabled = true;
  setStatus(out, 'Checking the key...');
  let r;
  try { r = await api().activate_licence(key, false); } catch { r = { ok: false, error: 'The key could not be checked. Please try again.' }; }
  if (r.ask_move) {
    // Active on another computer: ask before moving it here.
    const yes = await confirmDialog('Licence', r.question, r.yes, r.no);
    if (!yes) { showLicence({ key }); return; }
    try { r = await api().activate_licence(key, true); } catch { r = { ok: false, error: 'The key could not be checked. Please try again.' }; }
    // The server emailed a 6-digit code to the buyer: ask for it.
    if (r.ask_code) { showCodeBox(key, r); return; }
    if (!r.ok) { showLicence({ key, error: r.error }); return; }
  }
  btn.disabled = false;
  if (!r.ok) { setStatus(out, r.error, true); return; }
  await refreshLicence();
  closeModal();
  window.showToast('Pro is unlocked on this computer.');
}

export function showLicence(opts) {
  // Also called straight from click handlers (opts is then the event).
  const { key = '', error = '' } = opts && !(opts instanceof Event) ? opts : {};
  const isPro = status.plan === 'pro';
  const m = openModal(`
    <h2>Licence</h2>
    <p><strong>${planLine()}.</strong></p>
    ${licenceLines()}
    ${isPro ? `<p>Thank you for buying Pro. Nothing more to do.</p>
    <div id="licence-status" class="status-message${error ? ' error' : ''}" title="${escapeHtml(error)}">${escapeHtml(error)}</div>
    <p class="small">${escapeHtml(status.privacy_line || '')}</p>` : `
    <p>Free for good: Merge PDFs, Images to PDF, Split / Extract, Reorder, Delete Pages, Rotate, Crop,
       Sign with one saved signature, Page numbers, Compress, Flatten, Export, Document details and the password tools.</p>
    <p>Pro adds the page editor (Edit and Redact), Watermark, Compress to a size in MB, and in Sign more saved signatures, initials and
       stamps (ship stamp, company stamp). ${escapeHtml(status.price)}. No subscription.</p>
    <p>Already bought? Paste the licence key from your purchase email.</p>
    <input type="text" id="licence-key" placeholder="Licence key" spellcheck="false">
    ${lostKeyLine()}
    <div id="licence-status" class="status-message${error ? ' error' : ''}" title="${escapeHtml(error)}">${escapeHtml(error)}</div>
    <p class="small">The key is checked once over the internet. After that Pro works offline.
       ${escapeHtml(status.privacy_line || '')}</p>`}
    <div class="modal-actions">
      <button data-close>Close</button>
      ${isPro && status.can_move_away ? '<button id="licence-move">Move to another computer</button>' : ''}
      ${isPro ? '' : '<button id="licence-buy">Buy Pro</button><button id="licence-activate" class="primary-btn">Unlock Pro</button>'}
    </div>
  `);
  wireLinks(m);
  if (isPro) {
    const move = m.querySelector('#licence-move');
    if (move) move.addEventListener('click', moveAway);
    return;
  }
  const input = m.querySelector('#licence-key');
  input.value = key;
  const out = m.querySelector('#licence-status');
  const btn = m.querySelector('#licence-activate');
  m.querySelector('#licence-buy').addEventListener('click', async () => {
    const r = await api().open_external_url(status.buy_url);
    if (!r.ok) window.showToast(r.error, true);
  });
  const run = () => {
    const k = input.value.trim();
    if (!k) { setStatus(out, 'Please enter your licence key.', true); return; }
    out.classList.remove('error');
    activateKey(k, out, btn);
  };
  btn.addEventListener('click', run);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
  input.focus();
}

export function showSuggest() {
  const m = openModal(`
    <h2>Suggest an improvement</h2>
    <p>What should Carmen PDF do better? Something missing, something wrong, something hard to find.</p>
    <textarea id="suggest-text" maxlength="4000" placeholder="Your suggestion"></textarea>
    <div id="suggest-status" class="status-message"></div>
    <p class="small">"Send by email" opens your own mail program with this text. It goes to the author,
       hello@captainmunar.com. The app itself sends nothing.</p>
    <div class="modal-actions">
      <button data-close>Cancel</button>
      <button id="suggest-send" class="primary-btn">Send by email</button>
    </div>
  `);
  const text = m.querySelector('#suggest-text');
  const out = m.querySelector('#suggest-status');
  m.querySelector('#suggest-send').addEventListener('click', async () => {
    const r = await api().open_suggestion_mail(text.value);
    setStatus(out, r.ok ? 'Your mail program was opened. Press Send there.' : r.error, !r.ok);
  });
  text.focus();
}

export async function showAbout() {
  const info = await api().get_app_info();
  const m = openModal(`
    <div class="about-head">
      <img class="app-icon" src="img/app-icon.png" alt="" width="48" height="48">
      <img class="about-logo" src="img/carmen-pdf-header-on-light.svg" alt="Carmen PDF" width="202" height="32">
    </div>
    <p>Version ${escapeHtml(info.version)}</p>
    <p>Join, split, tidy and edit PDF files on your own computer. No account. Nothing is uploaded.</p>
    <p>Made by John Winsome Munar, Master Mariner.</p>
    <p>Website: <a href="#" data-url="https://captainmunar.com">https://captainmunar.com</a><br>
       Email: <a href="#" data-url="mailto:hello@captainmunar.com">hello@captainmunar.com</a></p>
    <p>Open source, AGPL-3.0.<br>
       Source code: <a href="#" data-url="https://github.com/Trozovka/carmen-pdf">github.com/Trozovka/carmen-pdf</a></p>
    <p class="small">Keep your original file until you have checked the result. The program is provided as it is, without warranty.</p>
    <div class="modal-actions"><button data-close class="primary-btn">Close</button></div>
  `);
  wireLinks(m);
}

export async function setupSettings(checkForUpdates) {
  const menu = document.getElementById('settings-menu');
  const gear = document.getElementById('settings-btn');
  gear.addEventListener('click', (e) => {
    e.stopPropagation();
    menu.classList.toggle('hidden');
  });
  document.addEventListener('click', () => menu.classList.add('hidden'));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') menu.classList.add('hidden');
  });
  const actions = {
    howto: showHowTo,
    preferences: showPreferences,
    licence: showLicence,
    updates: () => checkForUpdates(false),
    suggest: showSuggest,
    about: showAbout,
  };
  menu.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => actions[b.dataset.item]()));
  document.getElementById('plan-tag').addEventListener('click', showLicence);
  try {
    const info = await api().get_app_info();
    document.getElementById('menu-version-line').textContent = `This is version ${info.version}`;
  } catch {
    // the line just stays empty
  }
  await refreshLicence();
}
