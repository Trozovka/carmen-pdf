// Settings (the gear, top right): Licence, Check for updates,
// Suggest an improvement, About. Also keeps the plan tag in the top bar
// and the PRO tag on the Edit tool up to date.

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
  if (status.plan === 'trial') {
    const d = status.trial_days_left;
    return `Free trial of Pro: ${d} day${d === 1 ? '' : 's'} left`;
  }
  return 'Free version';
}

export async function refreshLicence() {
  try {
    status = await api().get_licence_status();
  } catch {
    // keep the last known status
  }
  const tag = document.getElementById('plan-tag');
  tag.textContent = status.plan === 'pro' ? 'Pro' : status.plan === 'trial'
    ? `Pro trial: ${status.trial_days_left} day${status.trial_days_left === 1 ? '' : 's'} left` : 'Free version';
  tag.classList.remove('hidden');
  document.getElementById('edit-pro-tag').classList.toggle('hidden', status.plan === 'pro');
  document.getElementById('menu-licence-line').textContent = planLine();
  listeners.forEach((fn) => fn(status));
  return status;
}

function closeModal() {
  document.getElementById('modal-root').innerHTML = '';
}

function openModal(html) {
  const root = document.getElementById('modal-root');
  root.innerHTML = `<div class="modal-back"><div class="modal" role="dialog">${html}</div></div>`;
  const back = root.querySelector('.modal-back');
  back.addEventListener('mousedown', (e) => {
    if (e.target === back) closeModal();
  });
  root.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', closeModal));
  return root.querySelector('.modal');
}

export function showLicence() {
  const isPro = status.plan === 'pro';
  const m = openModal(`
    <h2>Licence</h2>
    <p><strong>${planLine()}.</strong></p>
    ${isPro ? '<p>Thank you for buying Pro. Nothing more to do.</p>' : `
    <p>Free for good: Merge, Split / Extract, Reorder, Delete Pages, Rotate and Compress.</p>
    <p>Pro adds the page editor (Edit): text, shapes, pictures, highlight, blackout, forms, links,
       find and replace. ${status.price}. No subscription.</p>
    <p>Already bought? Paste the licence key from your Gumroad email.</p>
    <input type="text" id="licence-key" placeholder="Licence key" spellcheck="false">
    <div id="licence-status" class="status-message"></div>
    <p class="small">The key is checked once over the internet. After that Pro works offline.</p>`}
    <div class="modal-actions">
      <button data-close>Close</button>
      ${isPro ? '' : '<button id="licence-buy">Buy Pro</button><button id="licence-activate" class="primary-btn">Unlock Pro</button>'}
    </div>
  `);
  if (isPro) return;
  const input = m.querySelector('#licence-key');
  const out = m.querySelector('#licence-status');
  const btn = m.querySelector('#licence-activate');
  m.querySelector('#licence-buy').addEventListener('click', async () => {
    const r = await api().open_external_url(status.buy_url);
    if (!r.ok) window.showToast(r.error, true);
  });
  const run = async () => {
    const key = input.value.trim();
    out.classList.toggle('error', !key);
    if (!key) { out.textContent = 'Please enter your licence key.'; return; }
    btn.disabled = true;
    out.classList.remove('error');
    out.textContent = 'Checking the key...';
    let r;
    try { r = await api().activate_licence(key); } catch { r = { ok: false, error: 'The key could not be checked. Please try again.' }; }
    btn.disabled = false;
    if (!r.ok) { out.classList.add('error'); out.textContent = r.error; return; }
    await refreshLicence();
    closeModal();
    window.showToast('Pro is unlocked on this computer.');
  };
  btn.addEventListener('click', run);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
  input.focus();
}

export function showSuggest() {
  const m = openModal(`
    <h2>Suggest an improvement</h2>
    <p>What should Simple PDF Editor do better? Something missing, something wrong, something hard to find.</p>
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
    out.classList.toggle('error', !r.ok);
    out.textContent = r.ok ? 'Your mail program was opened. Press Send there.' : r.error;
  });
  text.focus();
}

export async function showAbout() {
  const info = await api().get_app_info();
  const m = openModal(`
    <h2>Simple PDF Editor</h2>
    <p>Version ${info.version}</p>
    <p>Join, split, tidy and edit PDF files on your own computer. No account. Nothing is uploaded.</p>
    <p>Made by John Winsome Munar, Master Mariner.</p>
    <p>Website: <a href="#" data-url="https://captainmunar.com">captainmunar.com</a><br>
       GitHub: <a href="#" data-url="https://github.com/Trozovka">github.com/Trozovka</a></p>
    <p class="small">Keep your original file until you have checked the result. The program is provided as it is, without warranty.</p>
    <div class="modal-actions"><button data-close class="primary-btn">Close</button></div>
  `);
  m.querySelectorAll('a[data-url]').forEach((a) => a.addEventListener('click', async (e) => {
    e.preventDefault();
    const r = await api().open_external_url(a.dataset.url);
    if (!r.ok) window.showToast(r.error, true);
  }));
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
    if (e.key === 'Escape') { menu.classList.add('hidden'); closeModal(); }
  });
  const actions = {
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
