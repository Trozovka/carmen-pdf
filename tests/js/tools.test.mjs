// The logic of the tools added in 2.1.0 that lives in JS. Run with:  node --test tests/js
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

import {
  TOOLS, collectSignOps, cropBoxFromDrag, cropPageSpec, dateText, firstPageOfSpec, headerFooterHasContent,
  headerFooterOptions, nextStepText, parseSizeMb, placedSize, signObjectToOp, toolIsAvailable,
} from '../../web/js/util.js';

const webDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'web');
const read = (...parts) => readFileSync(path.join(webDir, ...parts), 'utf8');
const NEW_TOOLS = ['sign', 'numbers', 'watermark', 'crop', 'flatten'];

// --- the tool list ---------------------------------------------------------------

test('the new tools are in the list, need an open PDF and have a next-step line', () => {
  const html = read('index.html');
  const app = read('js', 'app.js');
  for (const name of NEW_TOOLS) {
    const tool = TOOLS.find((t) => t.name === name);
    assert.ok(tool && tool.needsDocument, name);
    assert.equal(toolIsAvailable(name, false), false);
    assert.equal(toolIsAvailable(name, true), true);
    assert.ok(nextStepText(name, true).length > 20, `${name} has a next-step line`);
    assert.match(html, new RegExp(`class="tool-btn" data-tool="${name}"`), `${name} button`);
    assert.match(html, new RegExp(`id="panel-${name}"`), `${name} panel`);
    assert.match(app, new RegExp(`${name}: \\(\\) => import\\('\\./tools/${name}\\.js'\\)`), `${name} loader`);
  }
});

test('every tool button has a tool, a label that matches, and a panel', () => {
  const html = read('index.html');
  const buttons = [...html.matchAll(/class="tool-btn" data-tool="([a-z]+)">([^<]+)/g)].map((m) => [m[1], m[2]]);
  assert.equal(buttons.length, TOOLS.length);
  for (const [name, label] of buttons) {
    const tool = TOOLS.find((t) => t.name === name);
    assert.ok(tool, name);
    assert.equal(tool.label, label, name);
  }
});

test('only the five new entries were added to the left list; the rest sit inside tools', () => {
  const html = read('index.html');
  const names = [...html.matchAll(/class="tool-btn" data-tool="([a-z]+)"/g)].map((m) => m[1]);
  assert.deepEqual(names, ['home', 'merge', 'images', 'split', 'reorder', 'delete', 'rotate', 'crop',
    'sign', 'edit', 'redact', 'numbers', 'watermark', 'compress', 'flatten', 'export', 'details', 'addpw', 'removepw']);
  assert.match(read('js', 'tools', 'split.js'), /value="size"[\s\S]+value="half"/);
  assert.match(read('js', 'tools', 'merge.js'), /value="alternate"> Fronts in one file, backs in another/);
  assert.match(read('js', 'tools', 'compress.js'), /Black and white \(grey\)/);
  const exportTool = read('js', 'tools', 'export.js');
  assert.match(exportTool, /value="text"/);
  assert.match(exportTool, /value="inside"/);
  assert.match(exportTool, /value="tif"/);
});

test('Pro tags: Edit, Redact and Watermark in the list; initials and stamps inside Sign', () => {
  const html = read('index.html');
  const tagged = [...html.matchAll(/data-tool="([a-z]+)">[^<]+<span class="pro-tag hidden">Pro<\/span>/g)].map((m) => m[1]);
  assert.deepEqual(tagged, ['edit', 'redact', 'watermark']);
  const sign = read('js', 'tools', 'sign.js');
  assert.match(sign, /id="sign-new-initials">New initials<span class="pro-tag">Pro<\/span>/);
  assert.match(sign, /id="sign-new-stamp">New stamp<span class="pro-tag">Pro<\/span>/);
  assert.doesNotMatch(sign, /id="sign-new-signature">[^<]*<span class="pro-tag"/);
});

test('the wording rules hold in every script and in the page', () => {
  const files = ['index.html', ...readdirSync(path.join(webDir, 'js')).filter((f) => f.endsWith('.js')).map((f) => `js/${f}`),
    ...readdirSync(path.join(webDir, 'js', 'tools')).map((f) => `js/tools/${f}`)];
  for (const file of files) {
    const text = read(file);
    assert.doesNotMatch(text, /Kantan|Simple PDF|Trozovka (WX|is|was|made)|gmail/i, file);
    assert.doesNotMatch(text, /practical|step by step|easy to use|powerful|seamless/i, file);
    assert.doesNotMatch(text, /[\u2014\u2013]/, `${file} has a long dash`);
  }
});

// --- Sign ------------------------------------------------------------------------

test('a placed signature becomes a mark with its box in PDF points', () => {
  const img = { type: 'image', customMarkId: 'abc123', left: 100, top: 200, width: 520, height: 160, scaleX: 0.25, scaleY: 0.25 };
  assert.deepEqual(signObjectToOp(img, 2, 0.8),
    { op: 'mark', id: 'abc123', page: 2, x0: 80, y0: 160, x1: 184, y1: 192 });
});

test('a date or a typed text becomes a text record; the letter size follows the page scale', () => {
  const text = { type: 'i-text', text: '07 Dec 2026', left: 50, top: 60, fontSize: 15, scaleY: 1, fill: '#000000', customFontFamily: 'Helvetica' };
  assert.deepEqual(signObjectToOp(text, 0, 0.8), {
    op: 'text', page: 0, x: 40, y: 48, text: '07 Dec 2026', font_size: 12, color: '#000000',
    font_family: 'Helvetica', bold: false, italic: false,
  });
  // made larger with the corner handle
  assert.equal(signObjectToOp({ ...text, scaleY: 2 }, 0, 0.8).font_size, 24);
});

test('what is not part of signing is never sent', () => {
  assert.equal(signObjectToOp({ type: 'image', customBase64: 'AAAA', left: 0, top: 0, width: 10, height: 10 }, 0, 1), null);
  assert.equal(signObjectToOp({ type: 'rect', left: 0, top: 0, width: 10, height: 10 }, 0, 1), null);
  assert.equal(signObjectToOp({ type: 'i-text', text: '   ', left: 0, top: 0, fontSize: 12 }, 0, 1), null);
});

test('everything placed on all pages goes out as one list, in page order', () => {
  const mark = (id, left) => ({ type: 'image', customMarkId: id, left, top: 10, width: 100, height: 40 });
  const ops = collectSignOps([
    { pageIndex: 0, scale: 1, objects: [mark('sig', 10), { type: 'i-text', text: 'Master', left: 10, top: 60, fontSize: 12 }] },
    { pageIndex: 3, scale: 2, objects: [mark('stamp', 20), { type: 'i-text', text: '', left: 0, top: 0, fontSize: 12 }] },
    { pageIndex: 5, scale: 1, objects: [] },
  ]);
  assert.deepEqual(ops.map((o) => [o.op, o.page, o.id || o.text]), [['mark', 0, 'sig'], ['text', 0, 'Master'], ['mark', 3, 'stamp']]);
  assert.deepEqual([ops[2].x0, ops[2].x1, ops[2].y1], [40, 240, 100]);
  assert.deepEqual(collectSignOps([]), []);
});

test('the date is written with the month as a word', () => {
  assert.equal(dateText(new Date(2026, 11, 7)), '07 Dec 2026');
  assert.equal(dateText(new Date(2027, 0, 31)), '31 Jan 2027');
  assert.equal(dateText(new Date(2024, 1, 29)), '29 Feb 2024');
});

test('a saved picture is put on the page at a sensible size, its shape kept', () => {
  const s = placedSize(520, 160, 760, 1075);
  assert.equal(Math.round(s.width), 170);
  assert.ok(Math.abs(s.width / s.height - 520 / 160) < 1e-9);
  // a tall stamp on a small page: never higher than 40 % of the page
  const tall = placedSize(200, 800, 300, 400, 130);
  assert.equal(Math.round(tall.height), 160);
  assert.ok(Math.abs(tall.width / tall.height - 0.25) < 1e-9);
  // a narrow page: never wider than 60 % of it
  assert.equal(Math.round(placedSize(1000, 100, 200, 800).width), 120);
  // a broken size never divides by zero
  assert.ok(Number.isFinite(placedSize(0, 0, 500, 500).width));
});

test('Sign asks before work that is not saved is lost, like the page editor', () => {
  const app = read('js', 'app.js');
  assert.match(app, /const PAGE_WORK_TOOLS = \['edit', 'sign'\];/);
  const sign = read('js', 'tools', 'sign.js');
  assert.match(sign, /registerTool\('sign', \{ activate, onDocumentChanged: handleDocumentChanged, hasUnsavedChanges, discard \}\)/);
  // after a good Save the placed things leave the drawing layer, so they can not be written twice
  assert.match(sign, /if \(result\.ok\) discard\(\);/);
  // removing a saved picture can be undone
  assert.match(sign, /id="sign-undo-remove"/);
});

// --- Crop ------------------------------------------------------------------------

test('a drag on the page picture becomes a box in parts of the page', () => {
  assert.deepEqual(cropBoxFromDrag(50, 100, 250, 400, 500, 800), [0.1, 0.125, 0.5, 0.5]);
  // dragged from the lower right to the upper left: the same box
  assert.deepEqual(cropBoxFromDrag(250, 400, 50, 100, 500, 800), [0.1, 0.125, 0.5, 0.5]);
  // the mouse left the page: the box stops at the edge
  assert.deepEqual(cropBoxFromDrag(-40, -10, 9999, 400, 500, 800), [0, 0, 1, 0.5]);
});

test('a click or a sliver is not a crop box', () => {
  assert.equal(cropBoxFromDrag(100, 100, 100, 100, 500, 800), null);
  assert.equal(cropBoxFromDrag(100, 100, 104, 600, 500, 800), null);
  assert.equal(cropBoxFromDrag(100, 100, 400, 110, 500, 800), null);
  assert.equal(cropBoxFromDrag(0, 0, 10, 10, 0, 0), null);
});

test('Crop sends the pages it is told to work on', () => {
  assert.equal(cropPageSpec('this', 7, '1-3'), '7');
  assert.equal(cropPageSpec('all', 7, '1-3'), '');
  assert.equal(cropPageSpec('range', 7, ' 1-3, 9 '), '1-3, 9');
  assert.equal(cropPageSpec('range', 7, ''), '');
});

// --- page numbers, header and footer -------------------------------------------------

test('the form becomes what the backend takes', () => {
  const options = headerFooterOptions({
    numberPosition: 'bottom-right', numberStyle: 'page_n_of_total', start: '3', headerText: '  MV EXAMPLE ',
    headerAlign: 'left', footerText: '', footerAlign: 'center', fontSize: '9', pages: ' 2-10 ',
  });
  assert.deepEqual(options, {
    number_position: 'bottom-right', number_style: 'page_n_of_total', start: 3, header_text: 'MV EXAMPLE',
    header_align: 'left', footer_text: '', footer_align: 'center', font_size: 9, pages: '2-10',
  });
  assert.equal(headerFooterHasContent(options), true);
});

test('no page number and no text is nothing to write', () => {
  const none = headerFooterOptions({ numberPosition: 'none', headerText: '  ', footerText: '' });
  assert.equal(none.number_position, null);
  assert.equal(headerFooterHasContent(none), false);
  assert.equal(headerFooterHasContent(headerFooterOptions({ numberPosition: 'none', footerText: 'Crew list' })), true);
  assert.equal(headerFooterHasContent(headerFooterOptions({ numberPosition: 'top-left' })), true);
});

test('empty or odd numbers in the form fall back to plain defaults', () => {
  const o = headerFooterOptions({ numberPosition: 'top-left', start: '', fontSize: 'abc' });
  assert.equal(o.start, 0);
  assert.equal(o.font_size, 10);
  assert.equal(o.number_style, 'n');
  assert.equal(headerFooterOptions({ start: '2.9' }).start, 2);
  assert.equal(headerFooterOptions({ start: 'x' }).start, 1);
});

test('the preview shows the first page of the range', () => {
  assert.equal(firstPageOfSpec(''), 0);
  assert.equal(firstPageOfSpec('3,5-8'), 2);
  assert.equal(firstPageOfSpec(' 12-14'), 11);
  assert.equal(firstPageOfSpec('abc'), 0);
  assert.equal(firstPageOfSpec('0'), 0);
});

// --- split by size ----------------------------------------------------------------------

test('the MB field takes a point or a comma and refuses the rest', () => {
  assert.equal(parseSizeMb('10'), 10);
  assert.equal(parseSizeMb(' 2.5 '), 2.5);
  assert.equal(parseSizeMb('2,5'), 2.5);
  for (const bad of ['', '0', '-3', 'ten', '1.2.3', '5 MB', null, undefined]) {
    assert.equal(parseSizeMb(bad), null, String(bad));
  }
});

// --- lists have Undo -----------------------------------------------------------------------

test('Remove and Clear in the file lists can be undone', () => {
  for (const [file, id] of [['merge.js', 'merge-undo-btn'], ['images.js', 'images-undo-btn']]) {
    const source = read('js', 'tools', file);
    assert.match(source, new RegExp(`id="${id}"`), file);
    assert.match(source, /listBefore = files\.slice\(\);/, file);
  }
});

// --- the program's own question boxes (hand test 25 Dec 2026) -------------------------------

test('no question box of the browser: it would show the local address as its title', () => {
  const files = ['app.js', 'modal.js', 'settings.js', 'tool-helpers.js', 'pdf-view.js',
    ...readdirSync(path.join(webDir, 'js', 'tools')).map((f) => path.join('tools', f))];
  for (const file of files) {
    const source = read('js', file);
    assert.doesNotMatch(source, /window\.(confirm|alert|prompt)\(/, file);
  }
  assert.match(read('js', 'app.js'), /await confirmDiscardUnsavedEdits\(\)/);
});

test('a file that is opened starts on page 1 in Crop, also when Crop was on another page', () => {
  const app = read('js', 'app.js');
  assert.match(app, /async function finishOpening[\s\S]+?window\.docOpened = \(window\.docOpened \|\| 0\) \+ 1;[\s\S]+?await notifyDocumentChanged\(\);/);
  const crop = read('js', 'tools', 'crop.js');
  assert.match(crop, /if \(!samePanel \|\| openedSeen !== window\.docOpened\) pageNumber = 1;/);
  assert.match(crop, /openedSeen = window\.docOpened;/);
});

// --- Compress to a size (Pro) ----------------------------------------------------------------

test('Compress has a Pro choice "not bigger than N MB", with Stop and the way on to Split by size', () => {
  const source = read('js', 'tools', 'compress.js');
  assert.match(source, /class="pro-tag"[\s\S]+value="size"[\s\S]+id="compress-size"[\s\S]+\$\{proTag\}/);
  assert.match(source, /if \(!proAllowed\(\)\) \{\s+showLicence\(\);/);
  assert.match(source, /api\.run_compress_to_size\(mb, grey\)/);
  assert.match(source, /api\.stop_job\(\)/);
  assert.match(source, /result\.offer_split/);
  assert.match(source, /value="\$\{escapeHtml\(sizeMb\)\}"/);
  assert.match(read('js', 'tools', 'split.js'), /if \(window\.splitSizeMb\)/);
});
