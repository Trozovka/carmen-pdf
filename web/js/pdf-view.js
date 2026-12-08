// Thin wrapper around pdf.js: load the current document's bytes and
// render individual pages onto <canvas> elements. Tool panels call
// these instead of touching pdfjsLib directly.
//
// pdf.js is loaded lazily (dynamic import, cached after the first
// call) rather than as a top-level static import -- app.js statically
// imports this module at startup, so a static pdf.js import here would
// force the ~850KB pdf.mjs (and indirectly the ~2.2MB pdf.worker.mjs)
// to load and parse before the app becomes interactive at all, even
// though no document is loaded yet at startup.
import { base64ToBytes, createRenderQueue } from './util.js';

let pdfjsLibPromise = null;

function getPdfjsLib() {
  if (!pdfjsLibPromise) {
    pdfjsLibPromise = import('../vendor/pdfjs/pdf.mjs').then((lib) => {
      lib.GlobalWorkerOptions.workerSrc = 'vendor/pdfjs/pdf.worker.mjs';
      return lib;
    });
  }
  return pdfjsLibPromise;
}

let currentPdfDoc = null; // pdf.js document proxy for whatever bytes were last loaded

// Fetches the current document's bytes from the backend and loads them
// into pdf.js. Call this after any operation that changes the current
// document (a batch tool ran, an edit was made) before re-rendering.
export async function loadCurrentDocument() {
  const result = await window.pywebview.api.get_document_bytes();
  if (!result.ok) {
    currentPdfDoc = null;
    throw new Error(result.error || 'No document loaded.');
  }
  const pdfjsLib = await getPdfjsLib();
  const previous = currentPdfDoc;
  currentPdfDoc = await pdfjsLib.getDocument({ data: base64ToBytes(result.data) }).promise;
  if (previous) previous.destroy().catch(() => {});
  return currentPdfDoc;
}

export function forgetDocument() {
  if (currentPdfDoc) currentPdfDoc.destroy().catch(() => {});
  currentPdfDoc = null;
  releasePagePictures(null);
}

export function getLoadedDocument() {
  return currentPdfDoc;
}

// Renders one page (1-indexed, matching pdf.js convention) onto the
// given canvas at the given target width in CSS pixels, scaled for
// device pixel ratio so it stays sharp on hi-DPI displays.
export async function renderPageToCanvas(pageNumber, canvas, targetWidth) {
  const doc = currentPdfDoc;
  const page = await doc.getPage(pageNumber);
  const baseViewport = page.getViewport({ scale: 1 });
  const scale = targetWidth / baseViewport.width;
  const dpr = window.devicePixelRatio || 1;
  const viewport = page.getViewport({ scale: scale * dpr });

  canvas.width = viewport.width;
  canvas.height = viewport.height;
  canvas.style.width = `${targetWidth}px`;
  canvas.style.height = `${viewport.height / dpr}px`;

  const ctx = canvas.getContext('2d');
  await page.render({ canvasContext: ctx, viewport }).promise;
  // The picture is on the canvas now. What pdf.js keeps of the page
  // (its drawing list, decoded pictures) is given back; in a long
  // document that is most of the memory.
  try {
    page.cleanup();
  } catch {
    // another drawing of the same page is still running: it cleans up later
  }
  return { cssWidth: targetWidth, cssHeight: viewport.height / dpr };
}

// --- giving memory back ---------------------------------------------------------
// A page picture is a <canvas>; its memory is held until the browser
// gets round to it, and a page watcher (see watchNearView) keeps every
// box it watches alive for as long as it is not stopped. Before 2.1.0
// was finished neither was released: each newly opened document left
// the page pictures of the one before in memory.

const liveWatchers = new Set(); // { observer, elements }

// Stops the page watchers that belong to `rootEl` (or to boxes that are
// no longer on the page) and frees the memory of every canvas in it.
export function releasePagePictures(rootEl) {
  for (const watcher of [...liveWatchers]) {
    const first = watcher.elements[0];
    if (!first || !first.isConnected || (rootEl && rootEl.contains(first))) {
      watcher.observer.disconnect();
      liveWatchers.delete(watcher);
    }
  }
  if (!rootEl) return;
  rootEl.querySelectorAll('canvas').forEach((canvas) => {
    canvas.width = 0;
    canvas.height = 0;
  });
}

// For checks: how many page watchers and canvases with a picture are alive.
export function pictureCounts() {
  let pixels = 0;
  document.querySelectorAll('canvas').forEach((c) => { pixels += c.width * c.height; });
  return { watchers: liveWatchers.size, canvases: document.querySelectorAll('canvas').length, megapixels: pixels / 1e6 };
}

export async function getPageCount() {
  return currentPdfDoc ? currentPdfDoc.numPages : 0;
}

// Calls onNear(element) once for each element when it comes close to
// the visible part of its scrolling panel. This is what keeps a long
// document fast: a page is only drawn when the user can see it.
export function watchNearView(elements, onNear, margin = 400) {
  const root = elements.length ? elements[0].closest('.tool-panel') : null;
  if (typeof IntersectionObserver === 'undefined') {
    elements.forEach(onNear);
    return { disconnect() {} };
  }
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        observer.unobserve(entry.target);
        onNear(entry.target);
      }
    }
  }, { root, rootMargin: `${margin}px` });
  elements.forEach((el) => observer.observe(el));
  const watcher = { observer, elements };
  liveWatchers.add(watcher);
  return {
    disconnect() {
      observer.disconnect();
      liveWatchers.delete(watcher);
    },
  };
}

// Fills `listEl` with one captioned box per page. Each page picture is
// drawn only when its box comes into view. `decorate(wrap, pageIndex)`
// lets a tool add its own behaviour (Reorder makes the boxes draggable).
export async function buildPageGrid(listEl, { thumbWidth = 150, decorate = null } = {}) {
  if (listEl._pageObserver) listEl._pageObserver.disconnect();
  releasePagePictures(listEl);
  listEl.innerHTML = '';
  const doc = currentPdfDoc;
  if (!doc) return;

  // The first page gives the box size for all pages until each one is
  // drawn, so the list does not jump while scrolling.
  let ratio = 1.414;
  try {
    const first = (await doc.getPage(1)).getViewport({ scale: 1 });
    ratio = first.height / first.width;
  } catch {
    // keep the A4 guess
  }

  const wraps = [];
  for (let i = 1; i <= doc.numPages; i++) {
    const wrap = document.createElement('div');
    wrap.className = 'page-thumb-wrap';
    wrap.dataset.pageNumber = String(i);

    const canvas = document.createElement('canvas');
    canvas.style.width = `${thumbWidth}px`;
    canvas.style.height = `${Math.round(thumbWidth * ratio)}px`;
    wrap.appendChild(canvas);

    const caption = document.createElement('div');
    caption.className = 'page-caption';
    caption.textContent = `Page ${i}`;
    wrap.appendChild(caption);

    if (decorate) decorate(wrap, i - 1);
    listEl.appendChild(wrap);
    wraps.push(wrap);
  }

  const queue = createRenderQueue(async (wrap) => {
    if (currentPdfDoc !== doc || !wrap.isConnected) return;
    await renderPageToCanvas(Number(wrap.dataset.pageNumber), wrap.querySelector('canvas'), thumbWidth);
    wrap.classList.add('drawn');
  });
  listEl._pageObserver = watchNearView(wraps, (wrap) => queue.request(wrap));
}

// The shared "here is your document" preview used by several tools.
export async function renderPageThumbnails(container, thumbWidth = 150) {
  releasePagePictures(container);
  container.innerHTML = '';
  if (!currentPdfDoc) return;
  const list = document.createElement('div');
  list.className = 'page-list';
  container.appendChild(list);
  await buildPageGrid(list, { thumbWidth });
}
