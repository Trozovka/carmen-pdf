// Sign: put a saved signature (Pro: also initials and stamps), a date
// and typed text on the pages. Nothing is in the file until Save.
import { emptyStateHtml, fileToBase64, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { getLicenceStatus, onLicenceChanged, proAllowed, showLicence } from '../settings.js';
import { closeModal, openModal } from '../modal.js';
import { releasePagePictures } from '../pdf-view.js';
import { collectSignOps, createRenderQueue, dateText, placedSize } from '../util.js';

let panelRef = null;
let pageEntries = []; // { pageIndex, fabricCanvas, scale } for the pages scrolled to
let pageObserver = null;
let builtVersion = -1;
let marks = []; // saved pictures: { id, kind, locked, data, width, height }
let canUndoRemove = false;
// What the next click on a page puts there: { type: 'mark', id } | { type: 'date' } | { type: 'text' } | null
let armed = null;

const KIND_LABEL = { signature: 'Signature', initials: 'Initials', stamp: 'Stamp' };
const NEW_TITLE = { signature: 'New signature', initials: 'New initials', stamp: 'New stamp' };

function template() {
  return `
    <div class="panel-heading">Sign</div>
    <div class="panel-hint">Put your signature, the date and your name on the page. Nothing is in the file until you press Save.</div>
    <div class="edit-toolbar sign-toolbar">
      <div class="edit-tool-group" id="sign-marks"></div>
      <div class="edit-tool-group">
        <button id="sign-new-signature">New signature</button>
        <button id="sign-new-initials">New initials<span class="pro-tag">Pro</span></button>
        <button id="sign-new-stamp">New stamp<span class="pro-tag">Pro</span></button>
        <button id="sign-undo-remove" class="hidden">Undo remove</button>
      </div>
      <div class="edit-tool-group">
        <button id="sign-date-btn" class="edit-tool-btn" title="Click, then click on the page">Date</button>
        <button id="sign-text-btn" class="edit-tool-btn" title="Click, then click on the page. For your name and rank.">Text</button>
        <label>Size <input type="number" id="sign-font-size" value="12" min="6" max="48" style="width:56px"></label>
        <button id="sign-delete-btn" title="Take the selected thing off the page">Delete selected</button>
        <button id="sign-save-btn" class="primary-btn">Save</button>
      </div>
      <div id="sign-status" class="status-message"></div>
    </div>
    <div id="sign-pages" class="edit-pages"></div>
  `;
}

// --- the saved pictures ---------------------------------------------------------

async function loadMarks() {
  let r;
  try {
    r = await window.pywebview.api.sign_list();
  } catch {
    r = { ok: false };
  }
  marks = r.ok ? r.marks : [];
  canUndoRemove = Boolean(r.ok && r.can_undo);
}

function renderMarks() {
  const holder = panelRef.querySelector('#sign-marks');
  holder.innerHTML = '';
  if (marks.length === 0) {
    const note = document.createElement('span');
    note.className = 'sign-empty';
    note.textContent = 'No signature saved yet. Press "New signature".';
    holder.appendChild(note);
  }
  for (const mark of marks) {
    const tile = document.createElement('div');
    tile.className = 'sign-tile';
    tile.dataset.id = mark.id;
    if (mark.locked) tile.classList.add('locked');
    if (armed && armed.type === 'mark' && armed.id === mark.id) tile.classList.add('armed');

    const pick = document.createElement('button');
    pick.className = 'sign-tile-pick';
    pick.title = mark.locked ? `${KIND_LABEL[mark.kind]}: part of Pro` : `${KIND_LABEL[mark.kind]}: click, then click on the page`;
    const img = document.createElement('img');
    img.alt = KIND_LABEL[mark.kind];
    img.src = `data:image/png;base64,${mark.data}`;
    pick.appendChild(img);
    const label = document.createElement('span');
    label.className = 'sign-tile-label';
    label.textContent = KIND_LABEL[mark.kind];
    pick.appendChild(label);
    if (mark.locked) {
      const tag = document.createElement('span');
      tag.className = 'pro-tag';
      tag.textContent = 'Pro';
      pick.appendChild(tag);
    }
    pick.addEventListener('click', () => {
      if (mark.locked) {
        showLicence();
        return;
      }
      arm(armed && armed.type === 'mark' && armed.id === mark.id ? null : { type: 'mark', id: mark.id });
    });
    tile.appendChild(pick);

    const remove = document.createElement('button');
    remove.className = 'sign-tile-remove';
    remove.title = `Remove this saved ${KIND_LABEL[mark.kind].toLowerCase()}`;
    remove.setAttribute('aria-label', remove.title);
    remove.textContent = '×';
    remove.addEventListener('click', () => removeMark(mark));
    tile.appendChild(remove);

    holder.appendChild(tile);
  }
  panelRef.querySelector('#sign-undo-remove').classList.toggle('hidden', !canUndoRemove);
  // "Pro" on the buttons only while Pro is not bought (the same rule as the tool list)
  panelRef.querySelectorAll('#sign-new-initials .pro-tag, #sign-new-stamp .pro-tag')
    .forEach((el) => el.classList.toggle('hidden', getLicenceStatus().plan === 'pro'));
}

async function refreshMarks() {
  await loadMarks();
  if (armed && armed.type === 'mark' && !marks.some((m) => m.id === armed.id && !m.locked)) armed = null;
  renderMarks();
  showArmed();
}

async function removeMark(mark) {
  // Still on a page and not saved: it would be refused at Save. Take it off first.
  pageEntries.forEach(({ fabricCanvas }) => {
    fabricCanvas.getObjects().filter((o) => o.customMarkId === mark.id).forEach((o) => fabricCanvas.remove(o));
    fabricCanvas.requestRenderAll();
  });
  const r = await window.pywebview.api.sign_delete(mark.id);
  if (!r.ok) {
    window.showToast(r.error, true);
    return;
  }
  await refreshMarks();
  setStatus(panelRef.querySelector('#sign-status'), `The saved ${KIND_LABEL[mark.kind].toLowerCase()} was removed. Press "Undo remove" to get it back.`);
}

async function undoRemove() {
  const r = await window.pywebview.api.sign_undo_delete();
  if (!r.ok) {
    window.showToast(r.error, true);
    return;
  }
  await refreshMarks();
  setStatus(panelRef.querySelector('#sign-status'), '');
}

// --- the drawing pad and "load a picture" -------------------------------------------

function openNewMark(kind) {
  if (kind !== 'signature' && !proAllowed()) {
    showLicence();
    return;
  }
  if (kind === 'signature' && !proAllowed() && marks.some((m) => m.kind === 'signature')) {
    window.showToast('The free version keeps one signature. Remove the saved one first, or get Pro for more.', true);
    return;
  }
  const hint = kind === 'stamp'
    ? 'Load a picture of the stamp (PNG or JPG). A photo of the stamp on white paper works.'
    : 'Draw with the mouse, or load a picture of it (PNG or JPG).';
  const m = openModal(`
    <h2>${NEW_TITLE[kind]}</h2>
    <p>${hint}</p>
    <div class="sign-pad-wrap">
      <canvas id="sign-pad" class="sign-pad" width="1040" height="360"></canvas>
      <img id="sign-pad-picture" class="sign-pad-picture hidden" alt="The loaded picture">
    </div>
    <div class="sign-pad-tools">
      <button id="sign-pad-load">Load picture</button>
      <button id="sign-pad-clear">Clear</button>
      <span id="sign-pad-pen" class="inline-choices">
        <label><input type="radio" name="sign-pen" value="#111111" checked> Black</label>
        <label><input type="radio" name="sign-pen" value="#0b2a8a"> Blue</label>
      </span>
      <label id="sign-pad-white" class="hidden"><input type="checkbox" id="sign-clear-white" checked> Make white paper see-through</label>
    </div>
    <input type="file" id="sign-pad-file" accept="image/png,image/jpeg" class="hidden">
    <div id="sign-pad-status" class="status-message"></div>
    <p class="small">It is saved on this computer for next time, in the settings folder of this Windows user.</p>
    <div class="modal-actions">
      <button data-close>Cancel</button>
      <button id="sign-pad-keep" class="primary-btn">Keep</button>
    </div>
  `, { wide: true });

  const pad = m.querySelector('#sign-pad');
  const ctx = pad.getContext('2d');
  const picture = m.querySelector('#sign-pad-picture');
  const out = m.querySelector('#sign-pad-status');
  let hasInk = false;
  let loaded = null; // base64 of a loaded picture file
  let last = null;

  const penColor = () => m.querySelector('input[name="sign-pen"]:checked').value;
  const point = (e) => {
    const r = pad.getBoundingClientRect();
    return { x: (e.clientX - r.left) * (pad.width / r.width), y: (e.clientY - r.top) * (pad.height / r.height) };
  };
  const showMode = () => {
    pad.classList.toggle('hidden', Boolean(loaded));
    picture.classList.toggle('hidden', !loaded);
    m.querySelector('#sign-pad-pen').classList.toggle('hidden', Boolean(loaded));
    m.querySelector('#sign-pad-white').classList.toggle('hidden', !loaded);
  };

  pad.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    pad.setPointerCapture(e.pointerId);
    last = point(e);
    ctx.fillStyle = penColor();
    ctx.beginPath();
    ctx.arc(last.x, last.y, 3.5, 0, Math.PI * 2);
    ctx.fill();
    hasInk = true;
    e.preventDefault();
  });
  pad.addEventListener('pointermove', (e) => {
    if (!last) return;
    const now = point(e);
    ctx.strokeStyle = penColor();
    ctx.lineWidth = 7;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    ctx.moveTo(last.x, last.y);
    ctx.lineTo(now.x, now.y);
    ctx.stroke();
    last = now;
  });
  const stop = () => { last = null; };
  pad.addEventListener('pointerup', stop);
  pad.addEventListener('pointercancel', stop);

  m.querySelector('#sign-pad-clear').addEventListener('click', () => {
    ctx.clearRect(0, 0, pad.width, pad.height);
    hasInk = false;
    loaded = null;
    out.textContent = '';
    showMode();
  });
  m.querySelector('#sign-pad-load').addEventListener('click', () => m.querySelector('#sign-pad-file').click());
  m.querySelector('#sign-pad-file').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    loaded = await fileToBase64(file);
    picture.src = `data:${file.type || 'image/png'};base64,${loaded}`;
    out.textContent = '';
    showMode();
  });

  const keepBtn = m.querySelector('#sign-pad-keep');
  keepBtn.addEventListener('click', async () => {
    out.classList.remove('error');
    let base64;
    let clearWhite = false;
    if (loaded) {
      base64 = loaded;
      clearWhite = m.querySelector('#sign-clear-white').checked;
    } else if (hasInk) {
      base64 = pad.toDataURL('image/png').split(',')[1];
    } else {
      out.classList.add('error');
      out.textContent = kind === 'stamp' ? 'Load a picture first.' : 'Draw it or load a picture first.';
      return;
    }
    keepBtn.disabled = true;
    let r;
    try {
      r = await window.pywebview.api.sign_add(kind, base64, clearWhite);
    } catch {
      r = { ok: false, error: 'It could not be saved.' };
    }
    keepBtn.disabled = false;
    if (!r.ok) {
      out.classList.add('error');
      out.textContent = r.error;
      return;
    }
    closeModal();
    await refreshMarks();
    arm({ type: 'mark', id: r.id });
  });
  showMode();
}

// --- putting things on the page ------------------------------------------------------

function showArmed() {
  if (!panelRef || !panelRef.querySelector('#sign-marks')) return;
  panelRef.querySelectorAll('.sign-tile').forEach((tile) => {
    tile.classList.toggle('armed', Boolean(armed && armed.type === 'mark' && armed.id === tile.dataset.id));
  });
  panelRef.querySelector('#sign-date-btn').classList.toggle('active', Boolean(armed && armed.type === 'date'));
  panelRef.querySelector('#sign-text-btn').classList.toggle('active', Boolean(armed && armed.type === 'text'));
  pageEntries.forEach(({ fabricCanvas }) => applyArmedToCanvas(fabricCanvas));
  const status = panelRef.querySelector('#sign-status');
  if (armed) setStatus(status, 'Now click on the page where it goes.');
  else if (status.textContent === 'Now click on the page where it goes.') setStatus(status, '');
}

function arm(what) {
  armed = what;
  showArmed();
}

function applyArmedToCanvas(fabricCanvas) {
  const placing = Boolean(armed);
  fabricCanvas.defaultCursor = placing ? 'crosshair' : 'default';
  fabricCanvas.selection = !placing;
  if (placing) fabricCanvas.discardActiveObject();
  fabricCanvas.forEachObject((obj) => {
    obj.selectable = !placing;
    obj.evented = !placing;
  });
  fabricCanvas.requestRenderAll();
}

function lockObject(obj) {
  obj.set({ lockRotation: true, lockScalingFlip: true, lockSkewingX: true, lockSkewingY: true });
  // corners only: a signature or stamp keeps its shape when it is made larger or smaller
  obj.setControlsVisibility({ mtr: false, ml: false, mr: false, mt: false, mb: false });
}

function fontSize() {
  const typed = Number(panelRef.querySelector('#sign-font-size').value);
  return Math.min(48, Math.max(6, Number.isFinite(typed) && typed > 0 ? typed : 12));
}

async function placeAt(entry, pointer) {
  const { fabricCanvas } = entry;
  const what = armed;
  arm(null);
  if (!what) return;

  if (what.type === 'mark') {
    const mark = marks.find((mk) => mk.id === what.id);
    if (!mark) return;
    const img = await fabric.FabricImage.fromURL(`data:image/png;base64,${mark.data}`);
    const wanted = mark.kind === 'stamp' ? 130 : mark.kind === 'initials' ? 70 : 170;
    const size = placedSize(img.width, img.height, fabricCanvas.getWidth(), fabricCanvas.getHeight(), wanted);
    // the click is the middle of the picture, kept inside the page
    const left = Math.min(Math.max(0, pointer.x - size.width / 2), Math.max(0, fabricCanvas.getWidth() - size.width));
    const top = Math.min(Math.max(0, pointer.y - size.height / 2), Math.max(0, fabricCanvas.getHeight() - size.height));
    img.set({ left, top, scaleX: size.scale, scaleY: size.scale });
    img.customMarkId = mark.id;
    fabricCanvas.add(img);
    fabricCanvas.setActiveObject(img);
    fabricCanvas.requestRenderAll();
    return;
  }

  // The letter size is typed in PDF points; on screen a point is 1/scale pixels.
  const text = new fabric.IText(what.type === 'date' ? dateText(new Date()) : 'Type here', {
    left: pointer.x,
    top: pointer.y - (fontSize() / entry.scale) / 2,
    fontSize: fontSize() / entry.scale,
    fill: '#000000',
    fontFamily: 'Helvetica, Arial, sans-serif',
  });
  text.customFontFamily = 'Helvetica';
  fabricCanvas.add(text);
  fabricCanvas.setActiveObject(text);
  if (what.type === 'text') {
    text.enterEditing();
    text.selectAll();
  }
  fabricCanvas.requestRenderAll();
}

function deleteSelected() {
  pageEntries.forEach(({ fabricCanvas }) => {
    const active = fabricCanvas.getActiveObjects();
    active.forEach((obj) => fabricCanvas.remove(obj));
    if (active.length) fabricCanvas.discardActiveObject();
    fabricCanvas.requestRenderAll();
  });
}

function applyFontSizeToSelection() {
  pageEntries.forEach(({ fabricCanvas, scale }) => {
    const active = fabricCanvas.getActiveObject();
    if (active && active.type === 'i-text') {
      active.set({ fontSize: fontSize() / scale, scaleX: 1, scaleY: 1 });
      fabricCanvas.requestRenderAll();
    }
  });
}

// --- pages ---------------------------------------------------------------------------

let fabricPrepared = false;

function prepareFabric() {
  if (fabricPrepared) return;
  // positions are top-left corners everywhere (see the page editor)
  fabric.FabricObject.ownDefaults.originX = 'left';
  fabric.FabricObject.ownDefaults.originY = 'top';
  fabricPrepared = true;
}

function disposePages() {
  if (pageObserver) pageObserver.disconnect();
  pageObserver = null;
  pageEntries.forEach(({ fabricCanvas }) => {
    try {
      fabricCanvas.dispose();
    } catch {
      // already gone
    }
  });
  pageEntries = [];
  // the page pictures give their memory back now, not some time later
  const pages = panelRef && panelRef.querySelector('#sign-pages');
  if (pages) {
    releasePagePictures(pages);
    pages.replaceChildren();
  }
}

function discard() {
  disposePages();
  builtVersion = -1;
  armed = null;
}

async function buildPages() {
  const { renderPageToCanvas, watchNearView } = await import('../pdf-view.js');
  const container = panelRef.querySelector('#sign-pages');
  const targetWidth = Math.max(320, Math.min(760, (container.clientWidth || 760) - 4));
  const sizes = await window.pywebview.api.get_page_sizes();
  if (!sizes.ok) {
    setStatus(panelRef.querySelector('#sign-status'), sizes.error, true);
    return;
  }
  const wraps = sizes.sizes.map(([widthPt, heightPt], i) => {
    const wrap = document.createElement('div');
    wrap.className = 'edit-page';
    wrap.dataset.pageIndex = String(i);
    wrap.dataset.widthPt = String(widthPt);
    wrap.style.width = `${targetWidth}px`;
    wrap.style.height = `${targetWidth * (heightPt / widthPt)}px`;
    const label = document.createElement('div');
    label.className = 'edit-page-number';
    label.textContent = `Page ${i + 1}`;
    wrap.appendChild(label);
    container.appendChild(wrap);
    return wrap;
  });
  const myPanel = panelRef;
  const queue = createRenderQueue(async (wrap) => {
    if (!wrap.isConnected || myPanel !== panelRef) return;
    await setUpPage(wrap, targetWidth, renderPageToCanvas);
  });
  pageObserver = watchNearView(wraps, (wrap) => queue.request(wrap), 600);
}

async function setUpPage(wrap, targetWidth, renderPageToCanvas) {
  const i = Number(wrap.dataset.pageIndex);
  const renderCanvas = document.createElement('canvas');
  renderCanvas.className = 'edit-page-render';
  wrap.appendChild(renderCanvas);
  const fabricCanvasEl = document.createElement('canvas');
  wrap.appendChild(fabricCanvasEl);

  const { cssWidth, cssHeight } = await renderPageToCanvas(i + 1, renderCanvas, targetWidth);
  if (!wrap.isConnected) return;
  wrap.style.width = `${cssWidth}px`;
  wrap.style.height = `${cssHeight}px`;

  const fabricCanvas = new fabric.Canvas(fabricCanvasEl, { width: cssWidth, height: cssHeight, selection: true });
  const entry = { pageIndex: i, fabricCanvas, scale: Number(wrap.dataset.widthPt) / cssWidth };
  pageEntries.push(entry);
  pageEntries.sort((a, b) => a.pageIndex - b.pageIndex);

  fabricCanvas.on('object:added', (e) => {
    if (e && e.target) lockObject(e.target);
  });
  fabricCanvas.on('mouse:down', (opt) => {
    if (!armed) return;
    placeAt(entry, fabricCanvas.getScenePoint(opt.e));
  });
  applyArmedToCanvas(fabricCanvas);
  wrap.classList.add('ready');
}

// --- save -----------------------------------------------------------------------------

function readObjects() {
  return pageEntries.map(({ pageIndex, fabricCanvas, scale }) => ({
    pageIndex,
    scale,
    objects: fabricCanvas.getObjects(),
  }));
}

function hasUnsavedChanges() {
  return pageEntries.some(({ fabricCanvas }) => fabricCanvas.getObjects().length > 0);
}

async function runSave() {
  const status = () => panelRef.querySelector('#sign-status');
  const saveBtn = panelRef.querySelector('#sign-save-btn');
  arm(null);
  pageEntries.forEach(({ fabricCanvas }) => {
    const active = fabricCanvas.getActiveObject();
    if (active && active.isEditing) active.exitEditing();
  });
  const ops = collectSignOps(readObjects());
  if (ops.length === 0) {
    setStatus(status(), 'Put a signature, a date or a text on the page first.', true);
    return;
  }
  saveBtn.disabled = true;
  const result = await runJob(status(), 'Saving', () => window.pywebview.api.sign_apply(ops));
  if (saveBtn.isConnected) saveBtn.disabled = false;
  if (!result.ok && !result.cancelled) {
    setStatus(status(), `${result.error} Nothing was saved. What you placed is still on the page.`, true);
    return;
  }
  if (result.ok) discard(); // it is part of the file now and must not be written twice
  await finishJob(result, status);
}

// --- panel ----------------------------------------------------------------------------

async function render(panelEl) {
  panelRef = panelEl;
  disposePages();
  builtVersion = -1;
  armed = null;
  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }
  prepareFabric();
  panelEl.innerHTML = template();
  const version = window.docVersion;

  panelEl.querySelector('#sign-new-signature').addEventListener('click', () => openNewMark('signature'));
  panelEl.querySelector('#sign-new-initials').addEventListener('click', () => openNewMark('initials'));
  panelEl.querySelector('#sign-new-stamp').addEventListener('click', () => openNewMark('stamp'));
  panelEl.querySelector('#sign-undo-remove').addEventListener('click', undoRemove);
  panelEl.querySelector('#sign-date-btn').addEventListener('click', () => arm(armed && armed.type === 'date' ? null : { type: 'date' }));
  panelEl.querySelector('#sign-text-btn').addEventListener('click', () => arm(armed && armed.type === 'text' ? null : { type: 'text' }));
  panelEl.querySelector('#sign-font-size').addEventListener('change', applyFontSizeToSelection);
  panelEl.querySelector('#sign-delete-btn').addEventListener('click', deleteSelected);
  panelEl.querySelector('#sign-save-btn').addEventListener('click', runSave);

  await loadMarks();
  renderMarks();
  await buildPages();
  builtVersion = version;
}

// Coming back to Sign keeps what is placed; only a changed document
// builds the pages again.
async function activate(panelEl) {
  const stillValid = panelRef === panelEl && builtVersion === window.docVersion && panelEl.querySelector('#sign-pages');
  if (stillValid) {
    await refreshMarks();
    return;
  }
  await render(panelEl);
}

async function handleDocumentChanged(panelEl) {
  if (panelEl.classList.contains('active')) await render(panelEl);
}

export function init(registerTool) {
  registerTool('sign', { activate, onDocumentChanged: handleDocumentChanged, hasUnsavedChanges, discard });
  // Pro bought or the key typed while Sign is open: the locks go at once.
  onLicenceChanged(() => {
    if (panelRef && panelRef.classList.contains('active') && panelRef.querySelector('#sign-marks')) refreshMarks();
  });
  document.addEventListener('keydown', (e) => {
    if (!panelRef || !panelRef.classList.contains('active')) return;
    if (e.key === 'Escape' && armed) arm(null);
    if (e.key === 'Delete' && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
      const editing = pageEntries.some(({ fabricCanvas }) => {
        const active = fabricCanvas.getActiveObject();
        return active && active.isEditing;
      });
      if (!editing) deleteSelected();
    }
  });
}

// For automated checks of the real window: the drawing layer is not in the DOM.
window.__signDebug = {
  objects: () => pageEntries.flatMap(({ pageIndex, fabricCanvas, scale }) => fabricCanvas.getObjects().map((o) => ({
    page: pageIndex, type: o.type, mark: o.customMarkId || null, text: o.text || null,
    left: o.left, top: o.top, width: o.width * (o.scaleX || 1), height: o.height * (o.scaleY || 1), scale,
  }))),
  armed: () => armed,
  marks: () => marks.map(({ id, kind, locked }) => ({ id, kind, locked })),
};
