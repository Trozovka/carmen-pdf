# Kantan PDF

A PDF editor for Windows that works on your own computer. Merge, split,
reorder, delete and rotate pages, compress, edit the page, redact, add
or remove a password, turn pictures into a PDF and PDF pages into
pictures. No account. Nothing is uploaded.

Kantan PDF was called Simple PDF Editor up to version 1.1.0.

Open source, AGPL-3.0. See `LICENSE` and `THIRD-PARTY-NOTICES.md`.

Website: [captainmunar.com](https://captainmunar.com). Email:
hello@captainmunar.com. Made by John Winsome Munar, Master Mariner.

Keywords: PDF editor Windows, offline PDF tool, merge PDF, split PDF,
rotate PDF, compress PDF, redact PDF, PDF password, images to PDF, PDF
to PNG, PDF to JPG, fill PDF form.

## Download

Open [Releases](https://github.com/Trozovka/simple-pdf-editor-releases/releases/latest)
and take the file `KantanPDFSetup.exe` (Windows 10 or 11). If Windows
shows "Windows protected your PC", press More info, then Run anyway.
`SHA256.txt` beside it holds the checksum of the file.

## How to use it

1. Run `KantanPDFSetup.exe` and start Kantan PDF.
2. Press "Open PDF", or drag a PDF into the window.
3. Pick a tool in the list on the left. The line under the top bar
   tells you what to do next.
4. Press the button of the tool. The result is a new file. Your own
   file is not changed.
5. Press "Open file" or "Open folder" on the result line to see it.
6. Settings is the gear at the top right: How to use, Preferences,
   Licence, Check for updates, Suggest an improvement, About.

Tools that need an open PDF are grey until you open one. Merge PDFs and
Images to PDF take several files of their own.

## The tools

| Tool | What it does |
| --- | --- |
| Merge PDFs | Several PDFs in, one PDF out, in the order of the list |
| Images to PDF | Several pictures in, one PDF out, one page for each picture |
| Split / Extract | Chosen pages into one new PDF, or into several |
| Reorder | Drag pages into a new order |
| Delete Pages | Take pages out |
| Rotate | Turn all pages or chosen pages |
| Edit (Pro) | Text, shapes, pictures, highlight, strike out, draw, form fields, links, find and replace |
| Redact (Pro) | Draw a box. Save removes the text under the box |
| Compress | Smaller file; pictures inside lose some quality |
| Pages to pictures | Each page as a PNG or JPG file |
| Document details | Title, author, subject, keywords |
| Add password | The file asks for the password when it is opened (AES-256) |
| Remove password | You must type the password to remove it |

Limits to know about:

- Redact removes the text under the box. Always open the result and
  check it before you send it. It does not look for the same words
  elsewhere in the file.
- New text, changed text and find and replace are written in the
  built-in fonts (Helvetica, Times, Courier). These only have Latin
  letters. Text with other letters is refused with a message; the file
  is not changed.
- A file that only has "permission" flags (no printing, no copying) and
  no password to open it is treated as an open file. Such flags are not
  security and Kantan PDF does not offer them.
- A password protects the file only as well as the password is hard to
  guess.

## Where results are saved

Settings > Preferences:

- **In the Kantan PDF folder** (default): `Documents\Kantan PDF Output`.
- **Beside the file I opened**: the same folder as your own file.
- **Ask each time**: a Save As window for every result.

A file that is already there is never overwritten without you knowing.
The new one gets a number: `report (1).pdf`. Several steps on the same
open PDF (Compress, then Rotate, then Save in the editor) keep writing
the same result file, not `(1) (1)` copies.

Preferences also holds the compress strength to start with, and the Day
or Night look.

## Free and Pro (one program)

The program always opens. There is no key screen at the door.

- **Free for good:** everything except the page editor.
- **Pro:** the page editor (Edit and Redact).
- **Trial:** every new install has all of Pro for 30 days, counted from
  the first start. After that Edit shows what Pro adds. The free tools
  go on working.
- The split is enforced in Python (`Api._require_pro` in `app/api.py`
  guards every `edit_*` call), not only on the screen.

To unlock Pro: Settings > Licence, paste the licence key from your
purchase email, press "Unlock Pro". The key is checked once over the
internet and tied to that computer. After that Pro works offline. A key
already used on one computer is refused on a second one. A licence
problem never stops the program: it falls back to Free.

The licence code (`app/license.py`) is the same as in 1.1.0. The owner's
own key is read from the environment variable `SPE_OWNER_KEY` or
`KANTAN_OWNER_KEY` on his own computer and is not in the source.

## Coming from Simple PDF Editor 1.1.0

Install Kantan PDF over the old program. The installer has the same
AppId, so Windows sees it as an update, not a second program.

- The old program file and its shortcuts are removed. New shortcuts are
  named Kantan PDF.
- Your licence and your trial start date are copied once from
  `%APPDATA%\SimplePdfEditor` to `%APPDATA%\KantanPDF`. The old folder
  is left in place.
- If `Documents\Simple PDF Editor Output` is there, Kantan PDF keeps
  saving in it. A new install uses `Documents\Kantan PDF Output`.
- The update check reads the key `kantan-pdf` from the public
  `versions.json` and falls back to the old key `simple-pdf-editor`.

## How it is built

A web front end in a native window, not a browser tab and not Electron.

- **Window:** [`pywebview`](https://pywebview.flowrl.com/) shows
  `web/index.html` in Windows' own WebView2 (Edge) engine.
- **Front end:** plain HTML, CSS and JS in `web/`, no build step.
  `pdf.js` draws the pages; `Fabric.js` is the drawing layer of the
  page editor. Both are in `web/vendor/`, so the app works offline.
  **`web/vendor/pdfjs` is pinned to v4.10.38. Do not bump it without
  care.** Every pdf.js release from 5.x on calls
  `Map.prototype.getOrInsertComputed`, which WebView2 does not have
  yet, and page drawing breaks after the first page.
- **Back end:** Python does the PDF work. `app/pdf_ops.py` (pikepdf:
  merge, split, reorder, delete, rotate, compress, password, pictures)
  and `app/edit_ops.py` (PyMuPDF: the page editor and redaction).
  `app/api.py` is the bridge: every public method of `Api` can be
  called from JS as `window.pywebview.api.<name>(...)`.
- **One document, every tool:** `Api` holds the open document in memory
  for the whole session. Each tool continues from the result of the one
  before. Merge PDFs and Images to PDF take their own file lists; their
  result also becomes the open document.

Rules the code keeps (each has a test):

- **A failed save loses nothing.** Every result is written to a temp
  file beside the target and moved over it in one step. If the target
  is open in another program the user gets "The file is open in another
  program. Close it there and save again." and the open document stays
  as it was.
- **The editor saves all or nothing.** Everything drawn on the pages
  goes to the back end in one call (`edit_apply_batch`). If one object
  or the save fails, the document is put back and the drawn objects
  stay on screen, so nothing can be written twice.
- **One job at a time.** A lock guards the open document. A second job
  started while one runs is refused.
- **Closing waits for a running save** (up to two minutes) before the
  process ends.
- **Find and replace** counts the matches and asks first, takes the
  replacement text as typed, and refuses text the built-in font cannot
  write before anything is changed.
- **Password-protected files** are held in memory without encryption
  while open. Every result is written with the same password again.
- **Long documents:** page pictures are drawn only when they come into
  view, and a change redraws only the tool that is on screen.

## Tests

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install pytest

python -m pytest -q tests          # Python tests
node --test tests/js/*.test.mjs    # JS tests (Node 22 or newer)
```

The tests never touch the real Documents or settings folders (see
`tests/conftest.py`). Do not call `monkeypatch.undo()` in a test: it
removes that protection.

Screen pictures without starting the program, on the Windows laptop
from WSL:

```bash
python tools/preview.py            # all scenes, Day and Night
python tools/preview.py edit menu  # only these
```

This loads the front end in headless Microsoft Edge with a stand-in for
the Python side and a made-up PDF. Pictures go to
`C:\Users\Public\kantan-pdf-preview\shots`. It shows the page only. It
cannot show the native file dialogs or the real window frame.

`python3 main.py` runs the real app. On Linux it needs a pywebview GUI
back end (`pip install pyqt6 pyqt6-webengine qtpy`), for development
only. With the variable `KANTAN_PDF_SHOW` set to a tool name or to
`menu`, `howto`, `preferences`, `licence`, `suggest` or `about`, the app
opens straight on that screen.

## How update checking works

`app/version.py` holds `APP_NAME` and `APP_VERSION`. The app checks once
at start (silent unless there is a newer version) and from Settings >
Check for updates (always answers).

A token must never be put in a program, so `app/update_check.py` reads
a small public file,
`versions.json` in [Trozovka/app-versions](https://github.com/Trozovka/app-versions):
a version number and a download link, nothing else.

On each release: bump `APP_VERSION`, `installer.iss` (`AppVersion`) and
`version_info.txt`, and update the `kantan-pdf` entry in that file. A
test checks that the three version numbers in this repo agree.

## Building the installer

A Windows `.exe` cannot be built from Linux/WSL. The GitHub Actions
workflow `.github/workflows/build.yml` builds it on a `windows-latest`
runner. It is started by hand (Actions tab, or `gh workflow run`), not
on every push.

1. Installs the Python packages and PyInstaller.
2. Imports the key packages once, so a bad wheel fails here in plain
   sight (`shell: bash` on purpose: PowerShell does not fail a step on
   a non-zero exit).
3. Packs the app into `dist/KantanPDF/` with PyInstaller (`--onedir`,
   `--noconsole`). `--collect-all pythonnet` and `clr_loader` are
   needed: pywebview's Windows back end imports `clr` deep inside a
   dynamic import chain that PyInstaller does not follow, and without
   them the packed app fails at start with `Failed to resolve
   Python.Runtime.Loader.Initialize`. `--add-data "web;web"` packs the
   front end.
4. Starts the packed app and checks that it is still running after 10
   seconds.
5. Wraps `dist/KantanPDF/` into one installer with Inno Setup
   (`installer.iss`): `KantanPDFSetup.exe`. The installer also puts
   `LICENSE.txt` and `THIRD-PARTY-NOTICES.md` in the program folder and
   installs the WebView2 Runtime when it is missing.
6. Publishes a release tagged `latest-build` in this repo.

`installer.iss` must keep its `AppId`. That is what makes 2.0.0 an
update of 1.x on the user's computer.

## Known issue: antivirus can hang the first start

Confirmed on a real machine (2026-07-28): with Bitdefender installed,
the app can hang on the startup screen. The Windows crash report showed
a normal start up to the point where WebView2 hands over to its browser
process; Bitdefender's Advanced Threat Defense module was loaded in the
process from the start. Adding an Advanced Threat Defense exception for
the install folder fixed it at once and every time. Other antivirus
programs with a "behaviour" module may do the same; only Bitdefender is
confirmed.

Workaround for a user: Bitdefender > Advanced Threat Defense > Manage
exceptions > add the install folder (default
`C:\Program Files\Kantan PDF`; after an update from 1.x the folder is
still `C:\Program Files\Simple PDF Editor`).

Real fix, not done yet: sign the installer, and send the built app to
Bitdefender's false-positive review.
