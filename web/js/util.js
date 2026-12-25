// Small functions with no page and no backend in them, so they can be
// tested with Node (tests/js). Keep it that way: no `window`, no
// `document` in this file.

const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

// A file name or any other outside text must go through this before it
// is put into innerHTML.
export function escapeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

// Bytes to base64 in pieces of 32 KB. The old code added one character
// at a time to a string, which is very slow for a large file.
export function bytesToBase64(bytes) {
  const CHUNK = 0x8000;
  const parts = [];
  for (let i = 0; i < bytes.length; i += CHUNK) {
    parts.push(String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK)));
  }
  return btoa(parts.join(''));
}

export function base64ToBytes(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

export function plural(count, word) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

// --- which tools need an open document -----------------------------------

export const TOOLS = [
  { name: 'home', label: 'Overview', needsDocument: false },
  { name: 'merge', label: 'Merge PDFs', needsDocument: false },
  { name: 'images', label: 'Images to PDF', needsDocument: false },
  { name: 'split', label: 'Split / Extract', needsDocument: true },
  { name: 'reorder', label: 'Reorder', needsDocument: true },
  { name: 'delete', label: 'Delete Pages', needsDocument: true },
  { name: 'rotate', label: 'Rotate', needsDocument: true },
  { name: 'crop', label: 'Crop', needsDocument: true },
  { name: 'sign', label: 'Sign', needsDocument: true },
  { name: 'edit', label: 'Edit', needsDocument: true },
  { name: 'redact', label: 'Redact', needsDocument: true },
  { name: 'numbers', label: 'Page numbers', needsDocument: true },
  { name: 'watermark', label: 'Watermark', needsDocument: true },
  { name: 'compress', label: 'Compress', needsDocument: true },
  { name: 'flatten', label: 'Flatten', needsDocument: true },
  { name: 'export', label: 'Export', needsDocument: true },
  { name: 'details', label: 'Document details', needsDocument: true },
  { name: 'addpw', label: 'Add password', needsDocument: true },
  { name: 'removepw', label: 'Remove password', needsDocument: true },
];

export function toolIsAvailable(name, documentLoaded) {
  const tool = TOOLS.find((t) => t.name === name);
  if (!tool) return false;
  return documentLoaded || !tool.needsDocument;
}

// The plain line under the top bar: what to do next.
export function nextStepText(toolName, documentLoaded) {
  if (toolName === 'merge') return 'Add two or more PDFs, put them in order, then press Merge.';
  if (toolName === 'images') return 'Add one or more pictures, put them in order, then press Make PDF.';
  if (!documentLoaded) {
    return 'Open a PDF to start. Merge PDFs and Images to PDF take their own files.';
  }
  switch (toolName) {
    case 'home': return 'Pick a tool on the left.';
    case 'split': return 'Choose how to split, then press the button.';
    case 'reorder': return 'Drag the pages into the new order, then press Save new order.';
    case 'delete': return 'Type the page numbers to remove, then press Delete Pages.';
    case 'rotate': return 'Choose the angle and the pages, then press Rotate.';
    case 'crop': return 'Draw a box on the page, choose the pages, then press Crop.';
    case 'sign': return 'Pick your signature, click on the page where it goes, then press Save.';
    case 'compress': return 'Choose how strong, then press Compress.';
    case 'edit': return 'Pick a tool in the bar, work on the page, then press Save.';
    case 'redact': return 'Draw a box over the text to remove, then press Save.';
    case 'numbers': return 'Choose the place of the page number or type a text, then press Add to pages.';
    case 'watermark': return 'Type the text or choose a picture, then press Add watermark.';
    case 'flatten': return 'Press Flatten. Filled form fields and notes can not be changed after that.';
    case 'export': return 'Choose what to save, then press the button.';
    case 'details': return 'Change the fields, then press Save details.';
    case 'addpw': return 'Type the password twice, then press Add password.';
    case 'removepw': return 'Type the password of this file, then press Remove password.';
    default: return '';
  }
}

// --- password dialog -------------------------------------------------------

// '' when the two fields are fine, else the message to show.
export function newPasswordProblem(first, second) {
  if (!first) return 'Type a password first.';
  if (first !== second) return 'The two passwords are not the same.';
  return '';
}

// --- drawn objects -> one list for the backend --------------------------------

function boxOf(obj, scale) {
  const w = (obj.width ?? (obj.rx || 0) * 2) * (obj.scaleX || 1);
  const h = (obj.height ?? (obj.ry || 0) * 2) * (obj.scaleY || 1);
  return {
    x0: obj.left * scale,
    y0: obj.top * scale,
    x1: (obj.left + w) * scale,
    y1: (obj.top + h) * scale,
  };
}

// Turns one object of the drawing layer into the plain record the
// backend's edit_apply_batch understands, or null for an object that
// has nothing to save (an empty text box). `scale` is PDF points per
// screen pixel of that page.
export function objectToOp(obj, pageIndex, scale) {
  const type = obj.type;

  if (type === 'i-text' || type === 'text' || type === 'textbox') {
    // A text box wraps long lines on screen. Its lines as shown are
    // sent, so the file gets the same line breaks.
    const text = type === 'textbox' && Array.isArray(obj.textLines) && obj.textLines.length
      ? obj.textLines.join('\n') : (obj.text || '');
    if (!text.trim()) return null;
    return {
      op: 'text',
      page: pageIndex,
      x: obj.left * scale,
      y: obj.top * scale,
      text,
      font_size: obj.fontSize * (obj.scaleY || 1) * scale,
      color: obj.fill || '#000000',
      font_family: obj.customFontFamily || 'Helvetica',
      bold: obj.fontWeight === 'bold',
      italic: obj.fontStyle === 'italic',
      // only for text that runs down or up a turned page
      ...(rightAngle(obj.angle) ? { angle: rightAngle(obj.angle) } : {}),
    };
  }

  if (type === 'rect' && obj.customIsRedaction) {
    return { op: 'redaction', page: pageIndex, ...boxOf(obj, scale), fill: obj.customRedactColor || '#ffffff' };
  }

  if (type === 'rect' && (obj.customAnnotType === 'highlight' || obj.customAnnotType === 'strikeout')) {
    const fallback = obj.customAnnotType === 'highlight' ? '#eab308' : '#dc2626';
    return {
      op: obj.customAnnotType,
      page: pageIndex,
      ...boxOf(obj, scale),
      color: obj.customAnnotColor || fallback,
    };
  }

  if (type === 'polyline' && obj.customIsFreehand) {
    return {
      op: 'freehand',
      page: pageIndex,
      strokes: [obj.customStrokePoints.map(([x, y]) => [x * scale, y * scale])],
      color: obj.customStrokeColor || '#000000',
      width: (obj.customStrokeWidthPt || 2) * scale,
    };
  }

  if (type === 'polyline' && obj.customIsEraseStroke) {
    return {
      op: 'erase',
      page: pageIndex,
      points: obj.customStrokePoints.map(([x, y]) => [x * scale, y * scale]),
      brush_width: (obj.customEraseWidthPt || 16) * scale,
      fill: obj.customEraseColor || '#ffffff',
    };
  }

  if (type === 'rect' || type === 'ellipse') {
    return {
      op: 'shape',
      page: pageIndex,
      shape: type === 'ellipse' ? 'ellipse' : 'rectangle',
      ...boxOf(obj, scale),
      stroke: obj.stroke || null,
      fill: obj.fill || null,
      width: (obj.strokeWidth || 1) * scale,
    };
  }

  if (type === 'image' && obj.customBase64) {
    return { op: 'image', page: pageIndex, ...boxOf(obj, scale), data: obj.customBase64 };
  }

  return null;
}

// --- typed text: size in points, a box that ends at the page edge ----------------

// Part of the letter size from the top of a text box down to its first
// baseline, as the drawing library draws it (the backend writes the
// file with the same number: edit_ops.FIRST_BASELINE).
export const TEXT_FIRST_BASELINE = 1.13 * (1 - 0.222);
export const TEXT_LINE_STEP = 1.13 * 1.16;

// The letter size of a text object in PDF points, to one decimal.
// `scale` is PDF points per screen pixel of that page.
export function textSizePt(obj, scale) {
  return Math.round(obj.fontSize * (obj.scaleY || 1) * scale * 10) / 10;
}

// Where a new text box goes when the user clicks at x on a page that is
// pageWidth pixels wide: from the click to a little before the right
// edge. A click very near the right edge moves the box left, so there
// is room for a few letters.
export function newTextBoxPlace(x, pageWidth, sizePx, margin = 6) {
  const most = Math.max(20, pageWidth - 2 * margin);
  const least = Math.min(most, Math.max(60, sizePx * 6));
  let left = Math.max(0, x);
  if (pageWidth - margin - left < least) left = Math.max(margin, pageWidth - margin - least);
  return { left, width: Math.max(20, pageWidth - margin - left) };
}

// True when a text object reaches over an edge of its page (pixels).
export function textIsOverEdge(obj, pageWidth, pageHeight, tolerance = 1) {
  const lines = Array.isArray(obj.textLines) ? obj.textLines : [];
  let widest = obj.width || 0;
  if (typeof obj.getLineWidth === 'function' && lines.length) {
    widest = Math.max(...lines.map((_line, i) => obj.getLineWidth(i)));
  }
  const across = widest * (obj.scaleX || 1);
  // the last baseline, as the backend checks it: the empty room under
  // the last line of the box may hang over the lower edge
  const room = (TEXT_LINE_STEP - TEXT_FIRST_BASELINE) * (obj.fontSize || 0);
  const deep = ((obj.height || 0) - room) * (obj.scaleY || 1);
  // text that runs down or up a turned page: the box turns about its top left
  const rad = (rightAngle(obj.angle) * Math.PI) / 180;
  const cos = Math.round(Math.cos(rad));
  const sin = Math.round(Math.sin(rad));
  const corners = [[0, 0], [across, 0], [0, deep], [across, deep]].map(([a, d]) => [
    obj.left + a * cos - d * sin, obj.top + a * sin + d * cos]);
  return corners.some(([x, y]) => x < -tolerance || y < -tolerance
    || x > pageWidth + tolerance || y > pageHeight + tolerance);
}

// 0, 90, 180 or 270 (degrees clockwise); any other angle counts as 0.
export function rightAngle(angle) {
  const a = ((Math.round(Number(angle) || 0) % 360) + 360) % 360;
  return [0, 90, 180, 270].includes(a) ? a : 0;
}

// All objects of all pages, in page order. pages: [{ pageIndex, scale, objects }]
export function collectOps(pages) {
  const ops = [];
  for (const page of pages) {
    for (const obj of page.objects) {
      const op = objectToOp(obj, page.pageIndex, page.scale);
      if (op) ops.push(op);
    }
  }
  return ops;
}

// --- lazy page pictures ----------------------------------------------------------

// Draws pages one at a time, newest request first, and never the same
// page twice. `draw(key)` returns a promise. Pages that scroll out of
// view before their turn can be dropped with cancel(key).
export function createRenderQueue(draw) {
  const waiting = [];
  const done = new Set();
  let running = false;

  async function pump() {
    if (running) return;
    running = true;
    while (waiting.length) {
      const key = waiting.pop();
      if (done.has(key)) continue;
      done.add(key);
      try {
        await draw(key);
      } catch {
        done.delete(key); // may be asked for again
      }
    }
    running = false;
  }

  return {
    request(key) {
      if (done.has(key) || waiting.includes(key)) return;
      waiting.push(key);
      pump();
    },
    cancel(key) {
      const i = waiting.indexOf(key);
      if (i >= 0) waiting.splice(i, 1);
    },
    isDone: (key) => done.has(key),
    idle: () => !running && waiting.length === 0,
  };
}

// --- Sign: placed signatures, stamps, dates and texts -> one list for the backend ----

// `scale` is PDF points per screen pixel of that page. A saved picture
// (signature, initials, stamp) carries customMarkId; a date or a typed
// text is a text object. Anything else is not part of signing.
export function signObjectToOp(obj, pageIndex, scale) {
  if (obj.type === 'image' && obj.customMarkId) {
    return { op: 'mark', id: obj.customMarkId, page: pageIndex, ...boxOf(obj, scale) };
  }
  if (obj.type === 'i-text' || obj.type === 'text' || obj.type === 'textbox') {
    return objectToOp(obj, pageIndex, scale);
  }
  return null;
}

export function collectSignOps(pages) {
  const ops = [];
  for (const page of pages) {
    for (const obj of page.objects) {
      const op = signObjectToOp(obj, page.pageIndex, page.scale);
      if (op) ops.push(op);
    }
  }
  return ops;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// 07 Dec 2026: the month as a word, so day and month can not be mixed up.
export function dateText(date) {
  return `${String(date.getDate()).padStart(2, '0')} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

// Width and height on screen for a saved picture that is put on a page:
// `wanted` pixels wide, never wider than 60 % or higher than 40 % of the
// page, its own shape kept.
export function placedSize(markWidth, markHeight, pageWidth, pageHeight, wanted = 170) {
  const w0 = Math.max(1, markWidth);
  const h0 = Math.max(1, markHeight);
  const scale = Math.min(wanted / w0, (pageWidth * 0.6) / w0, (pageHeight * 0.4) / h0);
  return { width: w0 * scale, height: h0 * scale, scale };
}

// --- Crop: a drag on the page picture -> the box as parts of the page ---------

// Start and end of the drag in pixels of the page picture. Returns
// [x0, y0, x1, y1] from 0 to 1, or null for a drag that is only a click.
export function cropBoxFromDrag(startX, startY, endX, endY, width, height) {
  if (!(width > 0) || !(height > 0)) return null;
  const clamp = (v) => Math.min(1, Math.max(0, v));
  const x0 = clamp(Math.min(startX, endX) / width);
  const x1 = clamp(Math.max(startX, endX) / width);
  const y0 = clamp(Math.min(startY, endY) / height);
  const y1 = clamp(Math.max(startY, endY) / height);
  if (x1 - x0 < 0.02 || y1 - y0 < 0.02) return null;
  return [x0, y0, x1, y1];
}

// What Crop sends as its pages: '' means all pages.
export function cropPageSpec(applyTo, currentPageNumber, typed) {
  if (applyTo === 'this') return String(currentPageNumber);
  if (applyTo === 'range') return String(typed || '').trim();
  return '';
}

// --- Page numbers, header and footer: the form -> what the backend takes -------

export function headerFooterOptions(form) {
  const size = Number(form.fontSize);
  const start = Number(form.start);
  return {
    number_position: form.numberPosition && form.numberPosition !== 'none' ? form.numberPosition : null,
    number_style: form.numberStyle || 'n',
    start: Number.isFinite(start) ? Math.trunc(start) : 1,
    header_text: String(form.headerText || '').trim(),
    header_align: form.headerAlign || 'center',
    footer_text: String(form.footerText || '').trim(),
    footer_align: form.footerAlign || 'center',
    font_size: Number.isFinite(size) && size > 0 ? size : 10,
    pages: String(form.pages || '').trim(),
  };
}

// True when there is something to write: a number place or a text.
export function headerFooterHasContent(options) {
  return Boolean(options.number_position || options.header_text || options.footer_text);
}

// The first page (0-based) a page list like "3,5-8" names, for the
// preview. 0 when the field is empty or can not be read: the backend
// says what is wrong with it when the job runs.
export function firstPageOfSpec(spec) {
  const match = String(spec || '').match(/\d+/);
  if (!match) return 0;
  return Math.max(0, Number(match[0]) - 1);
}

// --- Split by size ---------------------------------------------------------------

// The MB field: a number above 0, with a comma or a point. null = not a size.
export function parseSizeMb(text) {
  const cleaned = String(text ?? '').trim().replace(',', '.');
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null;
  const value = Number(cleaned);
  return value > 0 ? value : null;
}
