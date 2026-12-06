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
  { name: 'edit', label: 'Edit', needsDocument: true },
  { name: 'redact', label: 'Redact', needsDocument: true },
  { name: 'compress', label: 'Compress', needsDocument: true },
  { name: 'export', label: 'Pages to pictures', needsDocument: true },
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
    case 'split': return 'Type the page numbers, then press the button.';
    case 'reorder': return 'Drag the pages into the new order, then press Save new order.';
    case 'delete': return 'Type the page numbers to remove, then press Delete Pages.';
    case 'rotate': return 'Choose the angle and the pages, then press Rotate.';
    case 'compress': return 'Choose how strong, then press Compress.';
    case 'edit': return 'Pick a tool in the bar, work on the page, then press Save.';
    case 'redact': return 'Draw a box over the text to remove, then press Save.';
    case 'export': return 'Choose PNG or JPG, then press Make pictures.';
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
    const text = obj.text || '';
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
