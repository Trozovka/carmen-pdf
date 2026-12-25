import { emptyStateHtml, fileToBase64, finishJob, isDocumentLoaded, runJob, setStatus } from '../tool-helpers.js';
import { getLicenceStatus, onLicenceChanged, proAllowed, showLicence } from '../settings.js';
import { confirmDialog } from '../modal.js';
import { releasePagePictures } from '../pdf-view.js';
import { collectOps, createRenderQueue, newTextBoxPlace, plural, TEXT_FIRST_BASELINE, textIsOverEdge, textSizePt } from '../util.js';

let panelRef = null;
let activeMode = 'select'; // 'select' | 'text' | 'rectangle' | 'ellipse' | 'image' | 'redact' | 'eraser' | 'edit-text' | 'form-field' | 'link'
// Only the pages the user has scrolled to are in this list (see
// buildPages): { pageIndex, fabricCanvas, scale, spans, fieldsOverlay, linksOverlay }
let pageEntries = [];
let dirty = false;
let editingLink = null; // { pageIndex, rect } while updating an existing link via the property panel
let entryTool = 'edit'; // 'edit' or 'redact': which item of the tool list opened this panel
let builtVersion = -1; // window.docVersion the pages on screen were built for
let pageObserver = null;

function template() {
  return `
    <div class="panel-heading" id="edit-heading">Edit</div>
    <div class="panel-hint" id="edit-hint"></div>
    <div class="edit-toolbar">
      <div class="edit-tool-group edit-tool-buttons">
        <button class="edit-tool-btn active" data-mode="select" title="Select and move">Select</button>
        <button class="edit-tool-btn" data-mode="text" title="Add text">Text</button>
        <button class="edit-tool-btn" data-mode="edit-text" title="Click existing text to edit it">Edit Text</button>
        <button class="edit-tool-btn" data-mode="rectangle" title="Add rectangle">Rectangle</button>
        <button class="edit-tool-btn" data-mode="ellipse" title="Add ellipse">Ellipse</button>
        <button class="edit-tool-btn" data-mode="image" title="Add image">Image</button>
        <button class="edit-tool-btn" data-mode="redact" title="Draw a box. Save removes the text under it.">Redact</button>
        <button class="edit-tool-btn" data-mode="eraser" title="Drag over the page. Save removes the text under the stroke.">Eraser</button>
        <button class="edit-tool-btn" data-mode="highlight" title="Highlight an area">Highlight</button>
        <button class="edit-tool-btn" data-mode="strikeout" title="Strike through an area">Strikethrough</button>
        <button class="edit-tool-btn" data-mode="freehand" title="Freehand draw">Draw</button>
        <button class="edit-tool-btn" data-mode="form-field" title="Add a fillable form field">Form Field</button>
        <button class="edit-tool-btn" data-mode="link" title="Add or edit a link">Link</button>
        <button id="edit-delete-selected-btn" title="Delete selected object">Delete Selected</button>
      </div>
      <div class="edit-tool-group" id="edit-text-props">
        <label>Font
          <select id="edit-font-family">
            <option value="Helvetica">Helvetica</option>
            <option value="Times">Times</option>
            <option value="Courier">Courier</option>
          </select>
        </label>
        <label title="Letter size in points, as in the saved PDF">Size <input type="number" id="edit-font-size" value="12" min="4" max="144" step="0.5" style="width:56px"></label>
        <label>Colour <input type="color" id="edit-text-color" value="#000000"></label>
        <label><input type="checkbox" id="edit-font-bold"> Bold</label>
        <label><input type="checkbox" id="edit-font-italic"> Italic</label>
      </div>
      <div class="edit-tool-group hidden" id="edit-shape-props">
        <label>Stroke <input type="color" id="edit-stroke-color" value="#1f2937"></label>
        <label><input type="checkbox" id="edit-fill-enabled"> Fill <input type="color" id="edit-fill-color" value="#38bdf8"></label>
        <label>Width <input type="number" id="edit-stroke-width" value="2" min="0" max="20" style="width:48px"></label>
      </div>
      <div class="edit-tool-group hidden" id="edit-eraser-props">
        <label>Brush size <input type="number" id="edit-eraser-size" value="16" min="4" max="80" style="width:56px"></label>
        <label>Cover colour <input type="color" id="edit-eraser-color" value="#ffffff"></label>
        <span class="panel-hint" style="margin:0">Save removes the text under the stroke.</span>
      </div>
      <div class="edit-tool-group hidden" id="edit-redact-props">
        <label>Box colour <input type="color" id="edit-redact-color" value="#000000"></label>
        <span class="panel-hint redact-inline-hint" style="margin:0">Draw a box over the text. Save removes the text under the box.</span>
      </div>
      <div class="edit-tool-group hidden" id="edit-highlight-props">
        <label>Colour <input type="color" id="edit-highlight-color" value="#eab308"></label>
      </div>
      <div class="edit-tool-group hidden" id="edit-strikeout-props">
        <label>Colour <input type="color" id="edit-strikeout-color" value="#dc2626"></label>
      </div>
      <div class="edit-tool-group hidden" id="edit-form-field-props">
        <label>Type
          <select id="edit-form-field-type">
            <option value="text">Text</option>
            <option value="checkbox">Checkbox</option>
            <option value="radio">Radio button</option>
            <option value="dropdown">Dropdown</option>
          </select>
        </label>
        <label>Name <input type="text" id="edit-form-field-name" placeholder="field_name" style="width:120px"></label>
        <label id="edit-form-field-choices-label">Choices (comma-separated)
          <input type="text" id="edit-form-field-choices" placeholder="Option 1, Option 2" style="width:160px">
        </label>
        <span class="panel-hint" style="margin:0">Drag on the page to place it. Same name on two radio buttons groups them.</span>
      </div>
      <div class="edit-tool-group hidden" id="edit-link-props">
        <label>Type
          <select id="edit-link-type">
            <option value="url">Web address</option>
            <option value="goto">Jump to page</option>
          </select>
        </label>
        <label id="edit-link-url-label">URL <input type="text" id="edit-link-url" placeholder="https://..." style="width:180px"></label>
        <label id="edit-link-page-label" class="hidden">Page <input type="number" id="edit-link-page" min="1" value="1" style="width:56px"></label>
        <button id="edit-link-update-btn" class="hidden">Update Link</button>
        <button id="edit-link-delete-btn" class="hidden">Delete Link</button>
        <span class="panel-hint" style="margin:0" id="edit-link-hint">Drag on the page to place a new link, or click a link to change it.</span>
      </div>
      <div class="edit-tool-group">
        <button id="edit-save-btn" class="primary-btn">Save</button>
      </div>
      <div id="edit-status" class="status-message"></div>
    </div>
    <div class="edit-subtoolbar" id="edit-find-replace-bar">
      <div class="edit-tool-group">
        <label>Find <input type="text" id="edit-find-term" placeholder="word or phrase" style="width:160px"></label>
        <label>Replace with <input type="text" id="edit-replace-term" placeholder="" style="width:160px"></label>
        <button id="edit-replace-all-btn">Replace All</button>
        <span class="status-message" id="edit-replace-status" style="margin:0"></span>
      </div>
    </div>
    <input type="file" id="edit-image-input" accept="image/*" class="hidden">
    <div id="edit-pages"></div>
  `;
}

// What is on the screen must be what is saved. Two things in the
// drawing library work against that, and both are switched off here:
// 1. Fabric 7 places an object by its CENTRE unless told otherwise,
//    while every position this file reads or sets (and sends to the
//    backend) is the top-left corner. Up to 1.1.0 this was not set, so
//    a box was saved half its own size away from where it was shown.
// 2. An object can be turned or flipped with the mouse, but the PDF
//    side only knows upright boxes. Turning is locked (see lockObject).
let fabricPrepared = false;

function prepareFabric() {
  if (fabricPrepared) return;
  fabric.FabricObject.ownDefaults.originX = 'left';
  fabric.FabricObject.ownDefaults.originY = 'top';
  fabricPrepared = true;
}

function lockObject(obj) {
  obj.set({ lockRotation: true, lockScalingFlip: true, lockSkewingX: true, lockSkewingY: true });
  obj.setControlsVisibility({ mtr: false });
  // A pen or eraser stroke is saved from its recorded points, so it
  // must stay where it was drawn. It can still be selected and deleted.
  if (obj.type === 'polyline') {
    obj.set({ lockMovementX: true, lockMovementY: true, lockScalingX: true, lockScalingY: true, hasControls: false });
  }
}

const HEADINGS = {
  edit: ['Edit', 'Add text, shapes and pictures, highlight, fill forms. Nothing is in the file until you press Save.'],
  redact: ['Redact', 'Draw a box over what must go. Save removes the text under the box. Open the result and check it before you send it.'],
};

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
  const pages = panelRef && panelRef.querySelector('#edit-pages');
  if (pages) {
    releasePagePictures(pages);
    pages.replaceChildren();
  }
}

// Throws away what is drawn and not saved (the user has agreed, or the
// document was saved or replaced).
function discard() {
  disposePages();
  dirty = false;
  builtVersion = -1;
}

function applyEntryTool() {
  const [heading, hint] = HEADINGS[entryTool] || HEADINGS.edit;
  panelRef.querySelector('#edit-heading').textContent = heading;
  panelRef.querySelector('#edit-hint').textContent = hint;
  panelRef.classList.toggle('redact-only', entryTool === 'redact');
  setMode(entryTool === 'redact' ? 'redact' : 'select');
}

// Called when the user picks Edit or Redact in the tool list. Going
// between the two keeps what is drawn; only a changed document builds
// the pages again.
async function activate(panelEl, toolName) {
  entryTool = toolName === 'redact' ? 'redact' : 'edit';
  const stillValid = panelRef === panelEl && builtVersion === window.docVersion
    && panelEl.querySelector('#edit-pages') && proAllowed();
  if (stillValid) {
    applyEntryTool();
    return;
  }
  await render(panelEl);
}

async function render(panelEl) {
  panelRef = panelEl;
  disposePages();
  dirty = false;
  builtVersion = -1;
  panelEl.classList.remove('redact-only');

  if (!proAllowed()) {
    const st = getLicenceStatus();
    panelEl.innerHTML = `
      <div class="pro-panel">
        <h2>The page editor is part of Pro</h2>
        <p>The ${st.trial_days}-day free trial on this computer has ended. All the other tools stay free.</p>
        <p>Pro lets you change the page itself:</p>
        <ul>
          <li>Type text, draw shapes, place pictures and signatures</li>
          <li>Highlight, strike out, redact</li>
          <li>Fill and add form fields, add links</li>
          <li>Find and replace words</li>
        </ul>
        <p><strong>${st.price}.</strong> No subscription.</p>
        <div class="panel-controls">
          <button id="pro-buy-btn" class="primary-btn">Buy Pro</button>
          <button id="pro-key-btn">I have a licence key</button>
        </div>
      </div>`;
    panelEl.querySelector('#pro-buy-btn').addEventListener('click', async () => {
      const r = await window.pywebview.api.open_external_url(st.buy_url);
      if (!r.ok) window.showToast(r.error, true);
    });
    panelEl.querySelector('#pro-key-btn').addEventListener('click', showLicence);
    return;
  }

  if (!(await isDocumentLoaded())) {
    panelEl.innerHTML = emptyStateHtml();
    return;
  }

  prepareFabric();
  panelEl.innerHTML = template();
  const version = window.docVersion;
  setupToolbar();
  await buildPages();
  builtVersion = version;
  applyEntryTool();
}

// Lays out an empty box for every page (one backend call for all the
// sizes), then sets a page up -- its picture, its drawing layer, its
// form fields and links -- only when it comes into view. A long
// document opens at once and a page nobody scrolls to costs nothing.
async function buildPages() {
  const { renderPageToCanvas, watchNearView } = await import('../pdf-view.js');
  const container = panelRef.querySelector('#edit-pages');
  const targetWidth = Math.max(320, Math.min(760, (container.clientWidth || 760) - 4));

  const sizes = await window.pywebview.api.get_page_sizes();
  if (!sizes.ok) {
    setStatus(panelRef.querySelector('#edit-status'), sizes.error, true);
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
  fabricCanvasEl.className = 'edit-page-fabric';
  wrap.appendChild(fabricCanvasEl);

  const fieldsOverlay = document.createElement('div');
  fieldsOverlay.className = 'edit-page-fields';
  wrap.appendChild(fieldsOverlay);

  const linksOverlay = document.createElement('div');
  linksOverlay.className = 'edit-page-links';
  wrap.appendChild(linksOverlay);

  const { cssWidth, cssHeight } = await renderPageToCanvas(i + 1, renderCanvas, targetWidth);
  if (!wrap.isConnected) return;
  wrap.style.width = `${cssWidth}px`;
  wrap.style.height = `${cssHeight}px`;

  const fabricCanvas = new fabric.Canvas(fabricCanvasEl, {
    width: cssWidth,
    height: cssHeight,
    selection: true,
  });

  const scale = Number(wrap.dataset.widthPt) / cssWidth; // canvas px -> PDF points
  const entry = { pageIndex: i, fabricCanvas, scale, spans: [], fieldsOverlay, linksOverlay };
  pageEntries.push(entry);
  pageEntries.sort((a, b) => a.pageIndex - b.pageIndex);

  wireCanvasInteractions(fabricCanvas, i, entry);
  fabricCanvas.on('object:added', (e) => {
    dirty = true;
    if (e && e.target) lockObject(e.target);
  });
  fabricCanvas.on('selection:created', (e) => showSizeOfSelection(e.selected && e.selected[0], entry));
  fabricCanvas.on('selection:updated', (e) => showSizeOfSelection(e.selected && e.selected[0], entry));
  fabricCanvas.on('object:modified', (e) => {
    dirty = true;
    showSizeOfSelection(e.target, entry);
    warnIfOverEdge(e.target, entry);
  });
  fabricCanvas.on('text:changed', (e) => warnIfOverEdge(e.target, entry));
  applyModeToCanvas(fabricCanvas);
  wrap.classList.add('ready');

  const spansResult = await window.pywebview.api.get_text_spans(i);
  entry.spans = spansResult.ok ? spansResult.spans : [];
  await refreshFormFields(entry);
  await refreshLinks(entry);
}

async function refreshLinks(entry) {
  const result = await window.pywebview.api.get_links(entry.pageIndex);
  const links = result.ok ? result.links : [];
  entry.linksOverlay.innerHTML = '';

  for (const link of links) {
    const [x0, y0, x1, y1] = link.rect;
    const marker = document.createElement('div');
    marker.className = 'edit-link-marker';
    marker.title = link.kind === 'url' ? link.target : `Jumps to page ${link.target + 1}`;
    marker.style.left = `${x0 / entry.scale}px`;
    marker.style.top = `${y0 / entry.scale}px`;
    marker.style.width = `${(x1 - x0) / entry.scale}px`;
    marker.style.height = `${(y1 - y0) / entry.scale}px`;
    marker.addEventListener('click', () => selectLinkForEditing(entry, link));
    entry.linksOverlay.appendChild(marker);
  }
}

function selectLinkForEditing(entry, link) {
  editingLink = { pageIndex: entry.pageIndex, rect: link.rect };
  panelRef.querySelector('#edit-link-type').value = link.kind;
  panelRef.querySelector('#edit-link-url').value = link.kind === 'url' ? link.target : '';
  panelRef.querySelector('#edit-link-page').value = link.kind === 'goto' ? link.target + 1 : 1;
  syncLinkTypeVisibility();
  panelRef.querySelector('#edit-link-update-btn').classList.remove('hidden');
  panelRef.querySelector('#edit-link-delete-btn').classList.remove('hidden');
  panelRef.querySelector('#edit-link-hint').textContent = 'This link is selected. Change the fields and press Update Link, or press Delete Link.';
  setMode('link', { preserveLinkEdit: true });
}

function syncLinkTypeVisibility() {
  const type = panelRef.querySelector('#edit-link-type').value;
  panelRef.querySelector('#edit-link-url-label').classList.toggle('hidden', type !== 'url');
  panelRef.querySelector('#edit-link-page-label').classList.toggle('hidden', type !== 'goto');
}

async function updateOrDeleteLink(action) {
  if (!editingLink) return;
  const { pageIndex, rect } = editingLink;
  const entry = pageEntries.find((e) => e.pageIndex === pageIndex);

  const deleteResult = await window.pywebview.api.edit_delete_link(pageIndex, ...rect);
  if (!deleteResult.ok) {
    window.showToast(deleteResult.error, true);
    return;
  }

  if (action === 'update') {
    const type = panelRef.querySelector('#edit-link-type').value;
    const target =
      type === 'url'
        ? panelRef.querySelector('#edit-link-url').value
        : Number(panelRef.querySelector('#edit-link-page').value) - 1;
    const addResult = await window.pywebview.api.edit_add_link(pageIndex, ...rect, type, target);
    if (!addResult.ok) {
      window.showToast(addResult.error, true);
    }
  }

  dirty = true;
  clearLinkEditingState();
  if (entry) await refreshLinks(entry);
}

function clearLinkEditingState() {
  editingLink = null;
  panelRef.querySelector('#edit-link-update-btn').classList.add('hidden');
  panelRef.querySelector('#edit-link-delete-btn').classList.add('hidden');
  panelRef.querySelector('#edit-link-hint').textContent =
    'Drag on the page to place a new link, or click a link to change it.';
}

async function refreshFormFields(entry) {
  const result = await window.pywebview.api.get_form_fields(entry.pageIndex);
  const fields = result.ok ? result.fields : [];
  entry.fieldsOverlay.innerHTML = '';

  for (const field of fields) {
    const [x0, y0, x1, y1] = field.rect;
    const el = buildFieldInput(field, entry);
    el.style.position = 'absolute';
    el.style.left = `${x0 / entry.scale}px`;
    el.style.top = `${y0 / entry.scale}px`;
    el.style.width = `${(x1 - x0) / entry.scale}px`;
    el.style.height = `${(y1 - y0) / entry.scale}px`;
    entry.fieldsOverlay.appendChild(el);
  }
}

function buildFieldInput(field, entry) {
  const commit = async (value) => {
    const result = await window.pywebview.api.edit_fill_form_field(entry.pageIndex, field.name, value, field.xref || 0);
    if (!result.ok) window.showToast(result.error, true);
    dirty = true;
  };

  if (field.type === 'CheckBox') {
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = field.value && field.value !== 'Off';
    input.addEventListener('change', () => commit(input.checked));
    return input;
  }

  if (field.type === 'RadioButton') {
    const input = document.createElement('input');
    input.type = 'radio';
    input.name = `field-${field.name}`;
    input.checked = field.value && field.value !== 'Off';
    input.addEventListener('change', () => commit(true));
    return input;
  }

  if (field.type === 'ComboBox' || field.type === 'ListBox') {
    const select = document.createElement('select');
    select.style.width = '100%';
    for (const choice of field.choices) {
      const opt = document.createElement('option');
      opt.value = choice;
      opt.textContent = choice;
      if (choice === field.value) opt.selected = true;
      select.appendChild(opt);
    }
    select.addEventListener('change', () => commit(select.value));
    return select;
  }

  const input = document.createElement('input');
  input.type = 'text';
  input.value = field.value || '';
  input.style.width = '100%';
  input.style.height = '100%';
  input.addEventListener('change', () => commit(input.value));
  return input;
}

const CSS_FONT_FAMILIES = {
  Helvetica: 'Helvetica, Arial, sans-serif',
  Times: '"Times New Roman", Times, serif',
  Courier: '"Courier New", Courier, monospace',
};

function currentColors() {
  return {
    fontFamily: panelRef.querySelector('#edit-font-family').value,
    // PDF points. On the page one point is 1 / entry.scale pixels.
    fontSize: Math.min(144, Math.max(4, Number(panelRef.querySelector('#edit-font-size').value) || 12)),
    textColor: panelRef.querySelector('#edit-text-color').value,
    bold: panelRef.querySelector('#edit-font-bold').checked,
    italic: panelRef.querySelector('#edit-font-italic').checked,
    strokeColor: panelRef.querySelector('#edit-stroke-color').value,
    fillEnabled: panelRef.querySelector('#edit-fill-enabled').checked,
    fillColor: panelRef.querySelector('#edit-fill-color').value,
    strokeWidth: Number(panelRef.querySelector('#edit-stroke-width').value) || 1,
  };
}

// Preview opacity only -- the saved PDF annotation (add_highlight_annot/
// add_strikeout_annot) renders with the PDF spec's own multiply blend
// for Highlight, which already produces the translucent "highlighter
// pen" look (verified: black text stays visible/legible underneath,
// only the surrounding whitespace picks up the color) regardless of
// this preview opacity -- this is purely so the Fabric.js overlay
// looks similar to the eventual result while placing it.
const HIGHLIGHT_PREVIEW_OPACITY = 0.4;
const STRIKEOUT_PREVIEW_OPACITY = 0.7;

function wireCanvasInteractions(fabricCanvas, pageIndex, entry) {
  let drawing = null; // { shape, startX, startY } while dragging a new rectangle/ellipse/highlight/strikeout
  let freehand = null; // { points: [[x,y],...] } while drawing a freehand stroke
  let erasing = null; // { points: [[x,y],...] } while dragging the eraser

  fabricCanvas.on('mouse:down', (opt) => {
    const pointer = fabricCanvas.getScenePoint(opt.e);

    if (activeMode === 'edit-text') {
      startEditingExistingSpan(fabricCanvas, entry, pointer);
      return;
    }

    if (activeMode === 'form-field') {
      const shape = new fabric.Rect({
        left: pointer.x,
        top: pointer.y,
        width: 1,
        height: 1,
        fill: 'rgba(56, 189, 248, 0.25)',
        stroke: '#38bdf8',
        strokeDashArray: [4, 3],
        selectable: false,
        evented: false,
      });
      fabricCanvas.add(shape);
      drawing = { shape, startX: pointer.x, startY: pointer.y, isFormField: true, entry };
      return;
    }

    if (activeMode === 'link' && !editingLink) {
      const shape = new fabric.Rect({
        left: pointer.x,
        top: pointer.y,
        width: 1,
        height: 1,
        fill: 'rgba(74, 222, 128, 0.25)',
        stroke: '#4ade80',
        strokeDashArray: [4, 3],
        selectable: false,
        evented: false,
      });
      fabricCanvas.add(shape);
      drawing = { shape, startX: pointer.x, startY: pointer.y, isLink: true, entry };
      return;
    }

    if (activeMode === 'redact') {
      const color = panelRef.querySelector('#edit-redact-color').value;
      const shape = new fabric.Rect({
        left: pointer.x,
        top: pointer.y,
        width: 1,
        height: 1,
        fill: color,
        opacity: 0.75,
        stroke: '#e8590c',
        strokeWidth: 1.5,
        strokeDashArray: [5, 3],
        selectable: true,
      });
      // The same record click-to-edit-text uses: at Save the backend
      // removes the text under the box and fills the box.
      shape.customIsRedaction = true;
      shape.customRedactColor = color;
      fabricCanvas.add(shape);
      drawing = { shape, startX: pointer.x, startY: pointer.y, isRedaction: true };
      return;
    }

    if (activeMode === 'highlight' || activeMode === 'strikeout') {
      const isHighlight = activeMode === 'highlight';
      const color = panelRef.querySelector(isHighlight ? '#edit-highlight-color' : '#edit-strikeout-color').value;
      const shape = new fabric.Rect({
        left: pointer.x,
        top: pointer.y,
        width: 1,
        height: 1,
        fill: color,
        opacity: isHighlight ? HIGHLIGHT_PREVIEW_OPACITY : STRIKEOUT_PREVIEW_OPACITY,
        selectable: true,
      });
      shape.customAnnotType = isHighlight ? 'highlight' : 'strikeout';
      shape.customAnnotColor = color;
      fabricCanvas.add(shape);
      drawing = { shape, startX: pointer.x, startY: pointer.y };
      return;
    }

    if (activeMode === 'freehand') {
      const colors = currentColors();
      freehand = { points: [[pointer.x, pointer.y]], color: colors.strokeColor, width: colors.strokeWidth, polyline: null };
      return;
    }

    if (activeMode === 'text') {
      const colors = currentColors();
      // The Size is in PDF points, so the letters are the same part of
      // the page at any window width. The box ends at the right edge
      // of the page: a long line breaks there, and the file is written
      // with the same line breaks (see objectToOp).
      const sizePx = colors.fontSize / entry.scale;
      const box = newTextBoxPlace(pointer.x, fabricCanvas.getWidth(), sizePx);
      const textbox = new fabric.Textbox('Type here', {
        left: box.left,
        top: pointer.y,
        width: box.width,
        fontSize: sizePx,
        fill: colors.textColor,
        fontFamily: CSS_FONT_FAMILIES[colors.fontFamily] || CSS_FONT_FAMILIES.Helvetica,
        fontWeight: colors.bold ? 'bold' : 'normal',
        fontStyle: colors.italic ? 'italic' : 'normal',
      });
      textbox.customFontFamily = colors.fontFamily;
      fabricCanvas.add(textbox);
      fabricCanvas.setActiveObject(textbox);
      textbox.enterEditing();
      textbox.selectAll();
      setMode('select');
      return;
    }

    if (activeMode === 'rectangle' || activeMode === 'ellipse') {
      const colors = currentColors();
      const common = {
        left: pointer.x,
        top: pointer.y,
        stroke: colors.strokeColor,
        fill: colors.fillEnabled ? colors.fillColor : '',
        strokeWidth: colors.strokeWidth,
        selectable: true,
      };
      const shape =
        activeMode === 'ellipse'
          ? new fabric.Ellipse({ ...common, rx: 1, ry: 1 })
          : new fabric.Rect({ ...common, width: 1, height: 1 });
      fabricCanvas.add(shape);
      drawing = { shape, startX: pointer.x, startY: pointer.y };
      return;
    }

    if (activeMode === 'eraser') {
      const eraserColor = panelRef.querySelector('#edit-eraser-color').value;
      const eraserSize = Number(panelRef.querySelector('#edit-eraser-size').value) || 16;
      erasing = { points: [[pointer.x, pointer.y]], color: eraserColor, width: eraserSize, polyline: null };
      return;
    }

    if (activeMode === 'image') {
      pendingImageTarget = { fabricCanvas, x: pointer.x, y: pointer.y };
      panelRef.querySelector('#edit-image-input').click();
    }
  });

  fabricCanvas.on('mouse:move', (opt) => {
    const pointer = fabricCanvas.getScenePoint(opt.e);

    if (drawing) {
      const { shape, startX, startY } = drawing;
      const w = Math.abs(pointer.x - startX);
      const h = Math.abs(pointer.y - startY);
      shape.set({
        left: Math.min(pointer.x, startX),
        top: Math.min(pointer.y, startY),
      });
      if (shape.type === 'ellipse') {
        shape.set({ rx: w / 2, ry: h / 2 });
      } else {
        shape.set({ width: w, height: h });
      }
      fabricCanvas.requestRenderAll();
      return;
    }

    if (freehand) {
      freehand.points.push([pointer.x, pointer.y]);
      if (freehand.polyline) fabricCanvas.remove(freehand.polyline);
      freehand.polyline = new fabric.Polyline(
        freehand.points.map(([x, y]) => ({ x, y })),
        { stroke: freehand.color, strokeWidth: freehand.width, fill: '', selectable: false, evented: false },
      );
      fabricCanvas.add(freehand.polyline);
      fabricCanvas.requestRenderAll();
      return;
    }

    if (erasing) {
      erasing.points.push([pointer.x, pointer.y]);
      if (erasing.polyline) fabricCanvas.remove(erasing.polyline);
      // Thick, semi-transparent, dashed-edge stroke -- visually reads
      // as "this path will be erased" (matching the old redact box's
      // styling) rather than a normal drawing tool's ink.
      erasing.polyline = new fabric.Polyline(
        erasing.points.map(([x, y]) => ({ x, y })),
        {
          stroke: erasing.color,
          strokeWidth: erasing.width,
          strokeLineCap: 'round',
          strokeLineJoin: 'round',
          opacity: 0.65,
          fill: '',
          selectable: false,
          evented: false,
        },
      );
      fabricCanvas.add(erasing.polyline);
      fabricCanvas.requestRenderAll();
    }
  });

  fabricCanvas.on('mouse:up', async () => {
    if (drawing && drawing.isFormField) {
      const { shape, entry: drawEntry } = drawing;
      fabricCanvas.remove(shape);
      drawing = null;
      await placeFormField(drawEntry, shape);
      setMode('select');
      return;
    }
    if (drawing && drawing.isLink) {
      const { shape, entry: drawEntry } = drawing;
      fabricCanvas.remove(shape);
      drawing = null;
      await placeNewLink(drawEntry, shape);
      setMode('select');
      return;
    }
    if (drawing && drawing.isRedaction) {
      const { shape } = drawing;
      drawing = null;
      if (shape.width < 3 || shape.height < 3) {
        fabricCanvas.remove(shape); // a click, not a box
      } else {
        shape.set({ selectable: false, evented: false });
        shape.setCoords();
      }
      // Stay on Redact: there is often more than one thing to cover.
      fabricCanvas.requestRenderAll();
      return;
    }
    if (drawing) {
      drawing.shape.setCoords();
      drawing = null;
      setMode('select');
    }
    if (freehand) {
      if (freehand.polyline && freehand.points.length > 1) {
        freehand.polyline.set({ selectable: true, evented: true });
        freehand.polyline.customIsFreehand = true;
        freehand.polyline.customStrokePoints = freehand.points;
        freehand.polyline.customStrokeColor = freehand.color;
        freehand.polyline.customStrokeWidthPt = freehand.width;
      } else if (freehand.polyline) {
        fabricCanvas.remove(freehand.polyline);
      }
      freehand = null;
      setMode('select');
    }
    if (erasing) {
      if (erasing.polyline && erasing.points.length > 1) {
        erasing.polyline.set({ selectable: true, evented: true });
        erasing.polyline.customIsEraseStroke = true;
        erasing.polyline.customStrokePoints = erasing.points;
        erasing.polyline.customEraseColor = erasing.color;
        erasing.polyline.customEraseWidthPt = erasing.width;
      } else if (erasing.polyline) {
        fabricCanvas.remove(erasing.polyline);
      }
      erasing = null;
      setMode('select');
    }
  });
}

let formFieldCounter = 0;

async function placeFormField(entry, shape) {
  const w = shape.width * (shape.scaleX || 1);
  const h = shape.height * (shape.scaleY || 1);
  if (w < 3 || h < 3) return; // treat as an accidental click, not a real drag

  const type = panelRef.querySelector('#edit-form-field-type').value;
  let name = panelRef.querySelector('#edit-form-field-name').value.trim();
  if (!name) {
    formFieldCounter += 1;
    name = `field_${formFieldCounter}`;
  }
  const choicesRaw = panelRef.querySelector('#edit-form-field-choices').value;
  const choices = choicesRaw
    .split(',')
    .map((c) => c.trim())
    .filter(Boolean);

  const result = await window.pywebview.api.edit_add_form_field(
    entry.pageIndex,
    type,
    shape.left * entry.scale,
    shape.top * entry.scale,
    (shape.left + w) * entry.scale,
    (shape.top + h) * entry.scale,
    name,
    choices.length ? choices : null,
  );
  if (!result.ok) {
    window.showToast(result.error, true);
    return;
  }
  dirty = true;
  await refreshFormFields(entry);
}

async function placeNewLink(entry, shape) {
  const w = shape.width * (shape.scaleX || 1);
  const h = shape.height * (shape.scaleY || 1);
  if (w < 3 || h < 3) return; // treat as an accidental click, not a real drag

  const type = panelRef.querySelector('#edit-link-type').value;
  const target =
    type === 'url'
      ? panelRef.querySelector('#edit-link-url').value
      : Number(panelRef.querySelector('#edit-link-page').value) - 1;

  const result = await window.pywebview.api.edit_add_link(
    entry.pageIndex,
    shape.left * entry.scale,
    shape.top * entry.scale,
    (shape.left + w) * entry.scale,
    (shape.top + h) * entry.scale,
    type,
    target,
  );
  if (!result.ok) {
    window.showToast(result.error, true);
    return;
  }
  dirty = true;
  await refreshLinks(entry);
}

// Click-to-edit-existing-text: there's no true in-place PDF text
// editing, so this whites out the clicked span's exact original box
// (a customIsRedaction rect -- precise single-box redaction, not the
// Eraser tool's freehand stroke -- removes the old glyphs at Save
// time) and places a new, immediately-editable text object pre-filled
// with the original text at roughly the same position/size/color.
// Best-effort visual match, not the exact original font -- see
// edit_ops.get_text_spans().
function startEditingExistingSpan(fabricCanvas, entry, pointer) {
  const pdfX = pointer.x * entry.scale;
  const pdfY = pointer.y * entry.scale;
  const span = entry.spans.find(
    (s) => pdfX >= s.bbox[0] && pdfX <= s.bbox[2] && pdfY >= s.bbox[1] && pdfY <= s.bbox[3],
  );
  if (!span) {
    window.showToast('No text found there.', true);
    return;
  }

  const [bx0, by0, bx1, by1] = span.bbox;
  const whiteout = new fabric.Rect({
    left: bx0 / entry.scale,
    top: by0 / entry.scale,
    width: (bx1 - bx0) / entry.scale,
    height: (by1 - by0) / entry.scale,
    fill: '#ffffff',
    opacity: 0.65,
    stroke: '#dc2626',
    strokeDashArray: [4, 3],
    selectable: true,
  });
  whiteout.customIsRedaction = true;
  whiteout.customRedactColor = '#ffffff';
  fabricCanvas.add(whiteout);

  // On a turned page the old text may run down or up the page as
  // shown: the new text runs the same way. The first baseline of a
  // text box is this far under its top, across the line.
  const angle = span.angle || 0;
  const rad = (angle * Math.PI) / 180;
  const lift = span.font_size * TEXT_FIRST_BASELINE;
  const textbox = new fabric.IText(span.text, {
    left: (span.origin[0] + lift * Math.sin(rad)) / entry.scale,
    top: (span.origin[1] - lift * Math.cos(rad)) / entry.scale,
    angle,
    fontSize: span.font_size / entry.scale,
    fill: span.color,
    fontFamily: 'Helvetica, Arial, sans-serif',
  });
  fabricCanvas.add(textbox);
  fabricCanvas.setActiveObject(textbox);
  textbox.enterEditing();
  textbox.selectAll();
  setMode('select');
}

let pendingImageTarget = null;

async function handleImageFileChosen(file) {
  if (!pendingImageTarget || !file) return;
  const { fabricCanvas, x, y } = pendingImageTarget;
  pendingImageTarget = null;

  const base64 = await fileToBase64(file);
  const dataUrl = `data:${file.type || 'image/png'};base64,${base64}`;
  const imgObj = await fabric.FabricImage.fromURL(dataUrl);
  const maxDim = 200;
  const scale = Math.min(1, maxDim / Math.max(imgObj.width, imgObj.height));
  imgObj.set({ left: x, top: y, scaleX: scale, scaleY: scale });
  imgObj.customBase64 = base64;
  imgObj.customMime = file.type || 'image/png';
  fabricCanvas.add(imgObj);
  fabricCanvas.setActiveObject(imgObj);
  setMode('select');
}

function setMode(mode, { preserveLinkEdit = false } = {}) {
  if (!preserveLinkEdit && editingLink) {
    clearLinkEditingState();
  }
  activeMode = mode;
  panelRef.querySelectorAll('.edit-tool-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });
  panelRef.querySelector('#edit-text-props').classList.toggle('hidden', mode !== 'text' && mode !== 'select');
  panelRef
    .querySelector('#edit-shape-props')
    .classList.toggle('hidden', mode !== 'rectangle' && mode !== 'ellipse' && mode !== 'freehand');
  panelRef.querySelector('#edit-eraser-props').classList.toggle('hidden', mode !== 'eraser');
  panelRef.querySelector('#edit-redact-props').classList.toggle('hidden', mode !== 'redact');
  panelRef.querySelector('#edit-highlight-props').classList.toggle('hidden', mode !== 'highlight');
  panelRef.querySelector('#edit-strikeout-props').classList.toggle('hidden', mode !== 'strikeout');
  panelRef.querySelector('#edit-form-field-props').classList.toggle('hidden', mode !== 'form-field');
  panelRef.querySelector('#edit-link-props').classList.toggle('hidden', mode !== 'link');

  pageEntries.forEach(({ fabricCanvas }) => applyModeToCanvas(fabricCanvas));
}

function applyModeToCanvas(fabricCanvas) {
  const selecting = activeMode === 'select';
  fabricCanvas.defaultCursor = selecting ? 'default' : 'crosshair';
  fabricCanvas.selection = selecting;
  if (!selecting) fabricCanvas.discardActiveObject();
  fabricCanvas.forEachObject((obj) => {
    obj.selectable = selecting;
    obj.evented = selecting;
  });
  fabricCanvas.requestRenderAll();
}

function deleteSelected() {
  pageEntries.forEach(({ fabricCanvas }) => {
    const active = fabricCanvas.getActiveObject();
    if (active) {
      fabricCanvas.remove(active);
      dirty = true;
    }
  });
}

function setupToolbar() {
  panelRef.querySelectorAll('.edit-tool-btn').forEach((btn) => {
    btn.addEventListener('click', () => setMode(btn.dataset.mode));
  });
  panelRef.querySelector('#edit-delete-selected-btn').addEventListener('click', deleteSelected);
  panelRef.querySelector('#edit-image-input').addEventListener('change', (e) => {
    const file = e.target.files[0];
    handleImageFileChosen(file);
    e.target.value = '';
  });
  panelRef.querySelector('#edit-save-btn').addEventListener('click', runSave);

  const typeSelect = panelRef.querySelector('#edit-form-field-type');
  const choicesLabel = panelRef.querySelector('#edit-form-field-choices-label');
  const syncChoicesVisibility = () => choicesLabel.classList.toggle('hidden', typeSelect.value !== 'dropdown');
  typeSelect.addEventListener('change', syncChoicesVisibility);
  syncChoicesVisibility();

  panelRef.querySelector('#edit-link-type').addEventListener('change', syncLinkTypeVisibility);
  syncLinkTypeVisibility();
  panelRef.querySelector('#edit-link-update-btn').addEventListener('click', () => updateOrDeleteLink('update'));
  panelRef.querySelector('#edit-link-delete-btn').addEventListener('click', () => updateOrDeleteLink('delete'));
  panelRef.querySelector('#edit-replace-all-btn').addEventListener('click', runFindAndReplace);

  // Selecting an existing text object and changing these controls
  // restyles it live, same as any normal text editor -- not just the
  // defaults used for newly created text.
  ['edit-font-family', 'edit-font-size', 'edit-text-color', 'edit-font-bold', 'edit-font-italic'].forEach((id) => {
    panelRef.querySelector(`#${id}`).addEventListener('change', applyTextPropsToSelection);
  });

}

function isTextObject(obj) {
  return Boolean(obj) && (obj.type === 'i-text' || obj.type === 'textbox');
}

function activeText() {
  for (const entry of pageEntries) {
    const obj = entry.fabricCanvas.getActiveObject();
    if (isTextObject(obj)) return { obj, entry };
  }
  return null;
}

function applyTextPropsToSelection() {
  const found = activeText();
  if (!found) return;
  const { obj: active, entry } = found;

  const colors = currentColors();
  active.set({
    fontFamily: CSS_FONT_FAMILIES[colors.fontFamily] || CSS_FONT_FAMILIES.Helvetica,
    // A box that was made bigger by a corner keeps its width; the
    // letters get exactly the typed size.
    width: active.width * (active.scaleX || 1),
    scaleX: 1,
    scaleY: 1,
    fontSize: colors.fontSize / entry.scale,
    fill: colors.textColor,
    fontWeight: colors.bold ? 'bold' : 'normal',
    fontStyle: colors.italic ? 'italic' : 'normal',
  });
  active.customFontFamily = colors.fontFamily;
  active.setCoords();
  active.canvas.requestRenderAll();
  dirty = true;
  warnIfOverEdge(active, entry);
}

// The Size field shows the size of the text that is selected, in
// points, also after the box was made bigger or smaller by a corner.
function showSizeOfSelection(obj, entry) {
  if (!isTextObject(obj) || !panelRef) return;
  const field = panelRef.querySelector('#edit-font-size');
  if (field) field.value = String(textSizePt(obj, entry.scale));
}

// Text over an edge of the page is not written by Save. Say so while
// the user can still see why, not only when Save refuses.
function warnIfOverEdge(obj, entry) {
  if (!isTextObject(obj) || !panelRef) return;
  const status = panelRef.querySelector('#edit-status');
  if (!status) return;
  const canvas = entry.fabricCanvas;
  if (textIsOverEdge(obj, canvas.getWidth(), canvas.getHeight())) {
    obj.customOverEdge = true;
    setStatus(status, OVER_EDGE_TEXT, true);
  } else if (obj.customOverEdge) {
    obj.customOverEdge = false;
    if (status.textContent === OVER_EDGE_TEXT) setStatus(status, '');
  }
}

const OVER_EDGE_TEXT = 'Move this text or make its box narrower: it goes over the edge of the page. Save does not write text outside the page.';

async function runFindAndReplace() {
  const status = () => panelRef.querySelector('#edit-replace-status');
  const term = panelRef.querySelector('#edit-find-term').value;
  const replacement = panelRef.querySelector('#edit-replace-term').value;
  const api = window.pywebview.api;

  // Step 1: count, and let the backend refuse a replace that would
  // damage text. Nothing is changed yet.
  setStatus(status(), 'Searching...');
  const found = await api.edit_find_count(term, replacement);
  if (!found.ok) {
    setStatus(status(), found.error, true);
    return;
  }
  if (found.matches === 0) {
    setStatus(status(), 'No matches found.');
    return;
  }

  // Step 2: the user confirms the number.
  const unsavedNote = dirty
    ? ' What you have drawn and not saved will be lost: press Cancel and Save first to keep it.' : '';
  const go = await confirmDialog(
    'Replace all?',
    `"${term}" was found ${plural(found.matches, 'time')} on ${plural(found.pages, 'page')}. `
      + `Replace with "${replacement}"? The changed lines are written again in the Helvetica font.${unsavedNote}`,
    'Replace all',
  );
  if (!go) {
    setStatus(status(), '');
    return;
  }

  const result = await runJob(status(), 'Replacing', () => api.edit_find_and_replace(term, replacement));
  if (!result.ok) {
    setStatus(status(), result.error, true);
    return;
  }

  // The page pictures must show the new text.
  await window.notifyDocumentChanged();
  dirty = true; // the replace is in the document but not in a saved file yet
  panelRef.querySelector('#edit-find-term').value = term;
  panelRef.querySelector('#edit-replace-term').value = replacement;
  setStatus(status(), `Replaced in ${plural(result.changed, 'place')}. Press Save to write the file.`);
}

function readObjects() {
  return pageEntries.map(({ pageIndex, fabricCanvas, scale }) => ({
    pageIndex,
    scale,
    objects: fabricCanvas.getObjects(),
  }));
}

// Save: every drawn object goes to the backend in ONE call, which
// applies them all and writes the file, or changes nothing. Up to 1.1.0
// the objects were sent one by one; a failure half way left the first
// ones burned into the document AND still on the page, so the next Save
// wrote them a second time.
async function runSave() {
  const status = () => panelRef.querySelector('#edit-status');
  const saveBtn = panelRef.querySelector('#edit-save-btn');
  pageEntries.forEach(({ fabricCanvas }) => {
    const active = fabricCanvas.getActiveObject();
    if (active && active.isEditing) active.exitEditing();
  });
  const ops = collectOps(readObjects());

  saveBtn.disabled = true;
  const result = await runJob(status(), 'Saving', () => window.pywebview.api.edit_apply_batch(ops));
  saveBtn.disabled = false;

  if (!result.ok && !result.cancelled) {
    const where = Number.isInteger(result.failed_page) ? `Page ${result.failed_page + 1}: ` : '';
    setStatus(status(), `${where}${result.error} Nothing was saved. Your changes are still on the page.`, true);
    return;
  }
  if (result.ok) {
    // Applied: the drawn objects are part of the file now and must
    // leave the drawing layer, or they would be written again.
    discard();
  }
  await finishJob(result, status);
}

function hasUnsavedChanges() {
  return dirty;
}

// Only re-renders if this panel is the one actually visible right now
// -- if the document changes because of something the user did on a
// DIFFERENT tab while Edit has unsaved work sitting in the background,
// that work is left alone rather than silently wiped (switching away
// from Edit already asks for confirmation if it's dirty, via
// confirmDiscardUnsavedEdits() in app.js's switchTool()). But if Edit
// IS the visible tab -- e.g. the user just dropped a new file while
// looking at it -- there's no reason to wait for a tab switch to
// reflect that, and opening a new file already went through that same
// confirm gate before this ever fires.
async function handleDocumentChanged(panelEl) {
  if (panelEl.classList.contains('active')) {
    await render(panelEl);
  }
}

export function init(registerTool) {
  const module = { activate, onDocumentChanged: handleDocumentChanged, hasUnsavedChanges, discard };
  registerTool('edit', module);
  registerTool('redact', module);
  // Unlocking Pro while the Pro panel is on screen: show the editor at once.
  onLicenceChanged(() => {
    if (panelRef && panelRef.classList.contains('active') && panelRef.querySelector('.pro-panel') && proAllowed()) render(panelRef);
  });
}

// Exposed for automated testing via evaluate_js -- Fabric canvas state
// isn't reachable from plain DOM queries.
window.__editDebug = {
  // Puts a redaction box on a page that is already set up (screen pictures, tests).
  addRedactBox: (pageIndex, left, top, width, height) => {
    const entry = pageEntries.find((e) => e.pageIndex === pageIndex);
    if (!entry) return false;
    const shape = new fabric.Rect({ left, top, width, height, fill: '#000000', opacity: 0.75,
      stroke: '#e8590c', strokeWidth: 1.5, strokeDashArray: [5, 3], selectable: false, evented: false });
    shape.customIsRedaction = true;
    shape.customRedactColor = '#000000';
    entry.fabricCanvas.add(shape);
    return true;
  },
  // Ends typing and takes the selection frame away (for pictures of the page).
  deselect: () => {
    pageEntries.forEach(({ fabricCanvas }) => {
      const active = fabricCanvas.getActiveObject();
      if (active && active.isEditing) active.exitEditing();
      fabricCanvas.discardActiveObject();
      fabricCanvas.requestRenderAll();
    });
    return true;
  },
  objectCounts: () => pageEntries.map(({ fabricCanvas }) => fabricCanvas.getObjects().length),
  objectTypes: () => pageEntries.flatMap(({ fabricCanvas }) => fabricCanvas.getObjects().map((o) => o.type)),
  // Every text on the pages: where it is, its size in points, its lines as shown.
  texts: () => pageEntries.flatMap(({ pageIndex, fabricCanvas, scale }) => fabricCanvas.getObjects()
    .filter(isTextObject).map((o) => ({
      page: pageIndex, type: o.type, scale, left: o.left, top: o.top,
      width: o.width * (o.scaleX || 1), height: o.height * (o.scaleY || 1),
      sizePt: textSizePt(o, scale), sizePx: o.fontSize * (o.scaleY || 1),
      lines: (o.textLines || []).slice(), pageWidth: fabricCanvas.getWidth(), pageHeight: fabricCanvas.getHeight(),
      overEdge: textIsOverEdge(o, fabricCanvas.getWidth(), fabricCanvas.getHeight()),
    }))),
  setActiveObjectText: (newText) => {
    for (const { fabricCanvas } of pageEntries) {
      const active = fabricCanvas.getActiveObject();
      if (isTextObject(active)) {
        active.exitEditing();
        active.set('text', newText);
        fabricCanvas.requestRenderAll();
        return true;
      }
    }
    return false;
  },
};
