// Run with:  node --test tests/js
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

import {
  TOOLS, base64ToBytes, bytesToBase64, collectOps, createRenderQueue, escapeHtml,
  newPasswordProblem, nextStepText, objectToOp, plural, toolIsAvailable,
} from '../../web/js/util.js';

const webDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'web');
const read = (...parts) => readFileSync(path.join(webDir, ...parts), 'utf8');

test('escapeHtml makes a file name safe for innerHTML', () => {
  assert.equal(escapeHtml('<img src=x onerror=alert(1)>.pdf'), '&lt;img src=x onerror=alert(1)&gt;.pdf');
  assert.equal(escapeHtml(`a&b "c" 'd'`), 'a&amp;b &quot;c&quot; &#39;d&#39;');
  assert.equal(escapeHtml(null), '');
  assert.equal(escapeHtml(12), '12');
});

test('Merge and Images to PDF put file names through escapeHtml', () => {
  for (const file of ['merge.js', 'images.js']) {
    const source = read('js', 'tools', file);
    assert.match(source, /\$\{escapeHtml\(f\.name\)\}/, file);
    assert.doesNotMatch(source, /\$\{f\.name\}/, file);
  }
});

test('bytesToBase64 gives the same result as Buffer for every byte value', () => {
  const bytes = new Uint8Array(256 * 3 + 1);
  for (let i = 0; i < bytes.length; i++) bytes[i] = i % 256;
  assert.equal(bytesToBase64(bytes), Buffer.from(bytes).toString('base64'));
  assert.equal(bytesToBase64(new Uint8Array(0)), '');
});

test('bytesToBase64 handles a file larger than one chunk, and fast', () => {
  const bytes = new Uint8Array(5 * 1024 * 1024 + 7);
  for (let i = 0; i < bytes.length; i += 4099) bytes[i] = (i * 31) % 256;
  const started = Date.now();
  const text = bytesToBase64(bytes);
  assert.ok(Date.now() - started < 3000, 'took too long');
  assert.equal(text, Buffer.from(bytes).toString('base64'));
  assert.deepEqual(base64ToBytes(text).subarray(0, 5000), bytes.subarray(0, 5000));
  assert.equal(base64ToBytes(text).length, bytes.length);
});

test('plural', () => {
  assert.equal(plural(1, 'page'), '1 page');
  assert.equal(plural(0, 'page'), '0 pages');
  assert.equal(plural(12, 'day'), '12 days');
});

test('tools that need a document are off until one is open', () => {
  const free = TOOLS.filter((t) => toolIsAvailable(t.name, false)).map((t) => t.name);
  assert.deepEqual(free, ['home', 'merge', 'images']);
  for (const t of TOOLS) assert.equal(toolIsAvailable(t.name, true), true, t.name);
  assert.equal(toolIsAvailable('nothing', true), false);
});

test('every tool in the list has a button, a panel and a next-step line', () => {
  const html = read('index.html');
  const app = read('js', 'app.js');
  for (const t of TOOLS) {
    assert.ok(html.includes(`data-tool="${t.name}"`), `button for ${t.name}`);
    assert.match(app, new RegExp(`\\b${t.name}: \\(\\) => import\\(`), `loader for ${t.name}`);
    assert.notEqual(nextStepText(t.name, true), '', `next step for ${t.name}`);
  }
  const buttons = [...html.matchAll(/data-tool="([a-z]+)"/g)].map((m) => m[1]);
  assert.deepEqual(buttons.sort(), TOOLS.map((t) => t.name).sort());
  for (const t of TOOLS.filter((x) => x.name !== 'redact')) {
    assert.ok(html.includes(`id="panel-${t.name}"`), `panel for ${t.name}`);
  }
});

test('next-step line', () => {
  assert.match(nextStepText('home', false), /^Open a PDF to start\./);
  assert.match(nextStepText('rotate', false), /^Open a PDF to start\./);
  assert.match(nextStepText('merge', false), /two or more PDFs/);
  assert.equal(nextStepText('home', true), 'Pick a tool on the left.');
  assert.match(nextStepText('redact', true), /Draw a box/);
});

test('settings menu order and labels', () => {
  const html = read('index.html');
  const menu = html.slice(html.indexOf('id="settings-menu"'), html.indexOf('id="modal-root"'));
  const items = [...menu.matchAll(/<button data-item="([a-z]+)">([^<]+)/g)].map((m) => [m[1], m[2]]);
  assert.deepEqual(items, [
    ['howto', 'How to use'],
    ['preferences', 'Preferences'],
    ['licence', 'Licence'],
    ['updates', 'Check for updates'],
    ['suggest', 'Suggest an improvement'],
    ['about', 'About'],
  ]);
  // "How to use" has no second line under it.
  assert.match(menu, /<button data-item="howto">How to use<\/button>/);
});

test('the gear is a drawn picture, not a text character', () => {
  const html = read('index.html');
  const button = html.slice(html.indexOf('id="settings-btn"'), html.indexOf('</header>'));
  assert.match(button, /<svg[\s\S]+<path[\s\S]+<\/svg>/);
  assert.doesNotMatch(html, /&#9881;|⚙/);
});

test('user text: new name everywhere, no old name, no Gumroad, no Gmail', () => {
  const files = ['index.html', ...readdirSync(path.join(webDir, 'js')).filter((f) => f.endsWith('.js')).map((f) => `js/${f}`),
    ...readdirSync(path.join(webDir, 'js', 'tools')).map((f) => `js/tools/${f}`)];
  for (const file of files) {
    const text = read(file);
    assert.doesNotMatch(text, /Simple PDF Editor/, file);
    assert.doesNotMatch(text, /gumroad/i, file);
    assert.doesNotMatch(text, /gmail/i, file);
    assert.doesNotMatch(text, /practical/i, file);
    assert.doesNotMatch(text, /—/, `${file} has an em dash`);
  }
  assert.match(read('index.html'), /<title>Kantan PDF<\/title>/);
});

test('About has the website, the email and the licence line', () => {
  const settings = read('js', 'settings.js');
  assert.match(settings, /data-url="https:\/\/captainmunar\.com"/);
  assert.match(settings, /data-url="mailto:hello@captainmunar\.com"/);
  assert.match(settings, /Open source, AGPL-3\.0/);
  assert.match(settings, /data-url="https:\/\/github\.com\/Trozovka\/simple-pdf-editor-releases"/);
});

test('day and night colour sets hold the agreed colours', () => {
  const css = read('css', 'style.css');
  const block = (selector) => {
    const start = css.indexOf(selector);
    return css.slice(start, css.indexOf('}', start)).toUpperCase();
  };
  const day = block(':root[data-theme="day"]');
  const night = block(':root[data-theme="night"]');
  const want = (text, name, value) => assert.ok(text.includes(`--${name.toUpperCase()}: ${value}`), `${name} ${value}`);
  [['bg', '#F7F5F0'], ['surface', '#FFFFFF'], ['text', '#1F2A30'], ['muted', '#5A6B73'],
    ['line', '#D9DEE1'], ['teal', '#00695C'], ['accent', '#E8590C']].forEach(([n, v]) => want(day, n, v));
  [['bg', '#1E272C'], ['surface', '#263238'], ['text', '#ECEFF1'], ['muted', '#9FB3BD'],
    ['line', '#37474F'], ['teal', '#4DB6AC'], ['accent', '#FF7043']].forEach(([n, v]) => want(night, n, v));
  // the look follows the app's own setting, never the system
  assert.doesNotMatch(css, /prefers-color-scheme/);
});

test('password fields', () => {
  assert.equal(newPasswordProblem('', ''), 'Type a password first.');
  assert.equal(newPasswordProblem('abc', 'abd'), 'The two passwords are not the same.');
  assert.equal(newPasswordProblem('abc', 'abc'), '');
});

test('objectToOp: text', () => {
  const op = objectToOp({ type: 'i-text', text: 'Hello', left: 10, top: 20, fontSize: 16, scaleY: 2, fill: '#112233',
    customFontFamily: 'Times', fontWeight: 'bold', fontStyle: 'normal' }, 3, 0.5);
  assert.deepEqual(op, { op: 'text', page: 3, x: 5, y: 10, text: 'Hello', font_size: 16, color: '#112233',
    font_family: 'Times', bold: true, italic: false });
  assert.equal(objectToOp({ type: 'i-text', text: '   ', left: 0, top: 0, fontSize: 12 }, 0, 1), null);
});

test('objectToOp: a redaction box is a redaction, not a plain rectangle', () => {
  const op = objectToOp({ type: 'rect', left: 100, top: 50, width: 40, height: 10, scaleX: 2, scaleY: 1,
    customIsRedaction: true, customRedactColor: '#000000', fill: '#000000', stroke: '#e8590c' }, 0, 0.75);
  assert.deepEqual(op, { op: 'redaction', page: 0, x0: 75, y0: 37.5, x1: 135, y1: 45, fill: '#000000' });
});

test('objectToOp: shapes, marks, strokes, pictures', () => {
  assert.deepEqual(
    objectToOp({ type: 'ellipse', left: 0, top: 0, rx: 10, ry: 5, stroke: '#000000', fill: '', strokeWidth: 2 }, 1, 1),
    { op: 'shape', page: 1, shape: 'ellipse', x0: 0, y0: 0, x1: 20, y1: 10, stroke: '#000000', fill: null, width: 2 });
  assert.equal(objectToOp({ type: 'rect', left: 0, top: 0, width: 5, height: 5, customAnnotType: 'highlight' }, 0, 1).op, 'highlight');
  assert.equal(objectToOp({ type: 'rect', left: 0, top: 0, width: 5, height: 5, customAnnotType: 'strikeout' }, 0, 1).color, '#dc2626');
  assert.deepEqual(
    objectToOp({ type: 'polyline', customIsFreehand: true, customStrokePoints: [[1, 2], [3, 4]], customStrokeWidthPt: 3 }, 0, 2),
    { op: 'freehand', page: 0, strokes: [[[2, 4], [6, 8]]], color: '#000000', width: 6 });
  assert.deepEqual(
    objectToOp({ type: 'polyline', customIsEraseStroke: true, customStrokePoints: [[1, 2]], customEraseWidthPt: 10 }, 0, 2),
    { op: 'erase', page: 0, points: [[2, 4]], brush_width: 20, fill: '#ffffff' });
  assert.equal(objectToOp({ type: 'image', left: 1, top: 1, width: 10, height: 10, customBase64: 'QUJD' }, 0, 1).data, 'QUJD');
  assert.equal(objectToOp({ type: 'image', left: 1, top: 1, width: 10, height: 10 }, 0, 1), null);
  assert.equal(objectToOp({ type: 'polyline' }, 0, 1), null);
});

test('collectOps keeps page order and drops empty objects', () => {
  const ops = collectOps([
    { pageIndex: 0, scale: 1, objects: [{ type: 'i-text', text: '', left: 0, top: 0, fontSize: 12 },
      { type: 'rect', left: 0, top: 0, width: 5, height: 5 }] },
    { pageIndex: 4, scale: 1, objects: [{ type: 'i-text', text: 'x', left: 0, top: 0, fontSize: 12 }] },
  ]);
  assert.deepEqual(ops.map((o) => [o.page, o.op]), [[0, 'shape'], [4, 'text']]);
});

test('the editor saves through one all-or-nothing call', () => {
  const edit = read('js', 'tools', 'edit.js');
  assert.match(edit, /edit_apply_batch\(ops\)/);
  for (const old of ['edit_add_text(', 'edit_add_shape(', 'edit_add_image(', 'edit_erase_stroke(', 'edit_save(']) {
    assert.ok(!edit.includes(old), `edit.js still calls ${old}`);
  }
  // replace: count and confirm before anything changes
  assert.ok(edit.indexOf('edit_find_count(') < edit.indexOf('edit_find_and_replace('));
  assert.ok(edit.indexOf('confirmDialog(') < edit.indexOf('edit_find_and_replace('));
});

test('render queue draws each page once, newest first, one at a time', async () => {
  const drawn = [];
  let active = 0;
  let maxActive = 0;
  const queue = createRenderQueue(async (key) => {
    active += 1;
    maxActive = Math.max(maxActive, active);
    await new Promise((r) => setTimeout(r, 5));
    drawn.push(key);
    active -= 1;
  });
  queue.request(1);
  queue.request(2);
  queue.request(3);
  queue.request(2);
  queue.cancel(2);
  await new Promise((r) => setTimeout(r, 60));
  assert.deepEqual(drawn, [1, 3]);
  assert.equal(maxActive, 1);
  queue.request(1);
  queue.request(2);
  await new Promise((r) => setTimeout(r, 40));
  assert.deepEqual(drawn, [1, 3, 2]);
  assert.ok(queue.idle());
});

test('render queue lets a failed page be asked for again', async () => {
  let calls = 0;
  const queue = createRenderQueue(async () => {
    calls += 1;
    if (calls === 1) throw new Error('first try fails');
  });
  queue.request('p');
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(queue.isDone('p'), false);
  queue.request('p');
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(calls, 2);
  assert.equal(queue.isDone('p'), true);
});

test('thumbnails are drawn when in view, not all at once', () => {
  const view = read('js', 'pdf-view.js');
  assert.match(view, /IntersectionObserver/);
  assert.match(view, /createRenderQueue/);
  const app = read('js', 'app.js');
  // one change redraws only the tool on screen
  assert.doesNotMatch(app, /TOOLS\.map\(\(name\)/);
});

test('drawn objects are placed by their top-left corner, as the saved boxes are', () => {
  // Fabric 7 places by the centre unless told otherwise; objectToOp reads
  // left/top as the corner. Both must agree or a box is saved somewhere
  // else than it is shown.
  const edit = read('js', 'tools', 'edit.js');
  assert.match(edit, /ownDefaults\.originX = 'left'/);
  assert.match(edit, /ownDefaults\.originY = 'top'/);
  assert.match(edit, /lockRotation: true/);
  assert.doesNotMatch(edit, /origin[XY]:\s*'center'/);
});
