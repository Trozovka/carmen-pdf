// Thin wrapper around pdf.js: load the current document's bytes and
// render individual pages onto <canvas> elements. Tool panels call
// these instead of touching pdfjsLib directly.
//
// pdf.js is loaded lazily (dynamic import, cached after the first
// call) rather than as a top-level static import -- app.js statically
// imports this module at startup, so a static pdf.js import here would
// force the ~850KB pdf.mjs (and indirectly the ~2.2MB pdf.worker.mjs)
// to load and parse before the app becomes interactive at all, even
// though no document is loaded yet at startup. This was a real,
// measurable chunk of the app's slow-to-become-usable-after-launch
// delay.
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

function base64ToUint8Array(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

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
  const bytes = base64ToUint8Array(result.data);
  currentPdfDoc = await pdfjsLib.getDocument({ data: bytes }).promise;
  return currentPdfDoc;
}

export function getLoadedDocument() {
  return currentPdfDoc;
}

// Renders one page (1-indexed, matching pdf.js convention) onto the
// given canvas at the given target width in CSS pixels, scaled for
// device pixel ratio so it stays sharp on hi-DPI displays.
export async function renderPageToCanvas(pageNumber, canvas, targetWidth) {
  const page = await currentPdfDoc.getPage(pageNumber);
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
  return { cssWidth: targetWidth, cssHeight: viewport.height / dpr };
}

export async function getPageCount() {
  return currentPdfDoc ? currentPdfDoc.numPages : 0;
}

// Renders every page of the currently loaded document as a captioned
// thumbnail into `container` -- the shared "here's your document"
// preview used by several tool panels.
export async function renderPageThumbnails(container, thumbWidth = 160) {
  container.innerHTML = '';
  if (!currentPdfDoc) return;

  const list = document.createElement('div');
  list.className = 'page-list';
  container.appendChild(list);

  for (let i = 1; i <= currentPdfDoc.numPages; i++) {
    const wrap = document.createElement('div');
    wrap.className = 'page-thumb-wrap';
    wrap.dataset.pageNumber = String(i);

    const canvas = document.createElement('canvas');
    wrap.appendChild(canvas);

    const caption = document.createElement('div');
    caption.className = 'page-caption';
    caption.textContent = `Page ${i}`;
    wrap.appendChild(caption);

    list.appendChild(wrap);
    await renderPageToCanvas(i, canvas, thumbWidth);
  }
}
