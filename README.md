# Carmen PDF

A PDF tool for Windows that works on your own computer: merge, split,
sign, edit, compress and protect PDF files. No account. Nothing is
uploaded.

Carmen PDF is one of the Carmen Tools, the programs for land and office
on [captainmunar.com/carmen](https://captainmunar.com/carmen/). Earlier
versions had another name. See "Updating from an older version" below.

Website: [captainmunar.com](https://captainmunar.com). Email:
hello@captainmunar.com. Made by John Winsome Munar, Master Mariner.

Keywords: PDF editor Windows, offline PDF tool, merge PDF, split PDF,
split PDF by size, rotate PDF, crop PDF, sign PDF, signature, ship
stamp, page numbers, header and footer, watermark, flatten PDF form,
compress PDF, grey scan, redact PDF, PDF password, images to PDF, PDF to
PNG, PDF to JPG, PDF to TIFF, PDF to text, fill PDF form.

## Download

Open [Releases](https://github.com/Trozovka/carmen-pdf/releases/latest)
and take the installer file (Windows 10 or 11). From version 2.1.0 it is
named `CarmenPDFSetup.exe`. If Windows shows "Windows protected your
PC", press More info, then Run anyway. `SHA256.txt` beside it holds the
checksum of the file.

## How to use it

1. Run `CarmenPDFSetup.exe` and start Carmen PDF.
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

How to sign a paper:

1. Open the PDF and pick Sign.
2. The first time: press "New signature". Draw it with the mouse, or
   press "Load picture" and take a photo or scan of your signature
   (PNG or JPG; "Make white paper see-through" takes the paper away).
   Press Keep. It is saved for next time.
3. Click your signature in the bar, then click on the page where it
   goes. Drag it to move it, drag a corner to make it larger or smaller.
4. "Date" and "Text" work the same way: click the button, click on the
   page. Text is for your name and rank.
5. Press Save.

## The tools

| Tool | What it does |
| --- | --- |
| Merge PDFs | Several PDFs in, one PDF out, in the order of the list. Or "Fronts in one file, backs in another": two files mixed page by page, for a two-sided paper scanned in two runs (the backs may be in reverse order) |
| Images to PDF | Several pictures in, one PDF out, one page for each picture |
| Split / Extract | Chosen pages into one new PDF, or into several. Or parts not bigger than a size in MB (for an email limit). Or each page cut in half (two pages on one sheet) |
| Reorder | Drag pages into a new order |
| Delete Pages | Take pages out |
| Rotate | Turn all pages or chosen pages |
| Crop | Draw a box on the page, or trim the white margins automatically. This page, all pages or chosen pages |
| Sign | Put a saved signature on the page, with the date and typed text (name, rank). Pro: more signatures, initials and stamps |
| Edit (Pro) | Text (size in points, long lines break at the page edge), shapes, pictures, highlight, strike out, draw, form fields, links, find and replace |
| Redact (Pro) | Draw a box. Save removes the text under the box |
| Page numbers | Page numbers (top or bottom; left, centre or right; "1", "Page 1", "1 of N", "Page 1 of N", "1 / N"; start number) and a header and footer line (file name, date, any text) |
| Watermark (Pro) | A text (COPY, DRAFT, For port clearance only, your own words) or a picture across the pages. Diagonal or straight, three sizes, grey or red, as strong as you choose |
| Compress | Smaller file; pictures inside lose some quality. "Black and white (grey)" turns pictures and scans grey, which makes a colour scan much smaller. Pro: "Not bigger than 5 MB" for a mail limit, with the best picture quality that fits; text is never touched. When the size cannot be reached the smallest file is kept and Split by size is offered |
| Flatten | Filled form fields and notes become part of the page and can not be changed any more |
| Export | Each page as a PNG, JPG or TIFF picture; all the text as one .txt file; or the pictures stored inside the PDF |
| Document details | Title, author, subject, keywords |
| Add password | The file asks for the password when it is opened (AES-256) |
| Remove password | You must type the password to remove it |

Every tool works on a file with a password too: you type the password
once when you open it, and every result keeps that password. (The text
file from Export has no password: it is not a PDF.)

Limits to know about:

- Redact removes the text under the box. Always open the result and
  check it before you send it. It does not look for the same words
  elsewhere in the file.
- Crop hides what is outside the box. It does not delete it: someone
  with a PDF tool can bring it back. To remove something for good, use
  Redact.
- A signature made here is a picture on the page. It is not a digital
  signature with a certificate, and it does not prove who signed.
- Your saved signature and stamps are picture files in the settings
  folder of your Windows user (`%APPDATA%\CarmenPDF\signatures`). They
  have no password. Anyone who can use your Windows account can use
  them. "Remove" (the small x on the picture) deletes the file; "Undo
  remove" brings it back until the program is closed.
- New text, changed text, page numbers, header, footer and watermark
  text are written in the built-in fonts (Helvetica, Times, Courier).
  These only have Latin letters. Text with other letters is refused
  with a message; the file is not changed.
- "Black and white (grey)" turns pictures grey. Text and lines that
  were typed or drawn (not scanned) keep their colour.
- There is no OCR. "Text of the PDF" in Export saves text that is
  stored as text. A scan is a picture of text and gives nothing.
- Split by size: a single page that is bigger than the limit on its own
  becomes a part of its own, and the result line says so. Compress the
  PDF first.
- Flatten keeps links as links. Find and replace on a page that is
  stored turned (a scan with a rotation) may write the new words the
  wrong way up; the other tools handle such pages.
- A file that only has "permission" flags (no printing, no copying) and
  no password to open it is treated as an open file. Such flags are not
  security and Carmen PDF does not offer them.
- A password protects the file only as well as the password is hard to
  guess.

## Where results are saved

Settings > Preferences:

- **In the Carmen PDF folder** (default): `Documents\Carmen PDF Output`.
- **Beside the file I opened**: the same folder as your own file.
- **Ask each time**: a Save As window for every result.

A file that is already there is never overwritten without you knowing.
The new one gets a number: `report (1).pdf`. Several steps on the same
open PDF (Compress, then Rotate, then Save in the editor) keep writing
the same result file, not `(1) (1)` copies.

Jobs that make many files (pages as pictures, pictures inside the PDF)
put them in a new folder of their own.

Preferences also holds the compress strength to start with. There is
one look; the Day and Night choice of 2.0.0 was taken out in 2.1.0.

## Free and Pro (one program)

The program always opens. There is no key screen at the door.

- **Free for good:** every tool in the table above that is not marked
  Pro, all of it, with one saved signature plus date and typed text in
  Sign.
- **Pro:** the page editor (Edit and Redact), Watermark, Compress to a
  size in MB, and in Sign
  more than one saved signature, saved initials and saved stamps (ship
  stamp, company stamp).
- **Trial:** every new install has all of Pro for 30 days, counted from
  the first start. After that the Pro tools show what Pro adds. The
  free tools go on working. Signatures and stamps saved in the trial
  are kept: the first signature stays usable, the others show a Pro tag
  until Pro is unlocked.

To unlock Pro: Settings > Licence, paste the licence key from your
purchase email, press "Unlock Pro". The key is checked once over the
internet and tied to that computer. A licence problem never stops the program: it falls back to Free.

Licence rules (the same in TrimStab, PassPlan, Carmen PDF and Carmen
Resizer):

- One computer. Move it to a new computer yourself, up to 3 times a
  year (at least 30 days apart). On the new computer enter the key: the
  program asks "Move it here", then for the 6-digit code that is
  emailed to the address used for the purchase (good for 24 hours;
  look under Updates, Promotions or Spam too; the subject is "Your code
  to move Carmen PDF Pro"). The first time a key is entered no code is
  needed. Or on the old computer: Settings > Licence > Move to another
  computer. More than that: write to hello@captainmunar.com with your
  key.
- If the computer's clock is set back more than 48 hours, Pro pauses
  and the program says so. Set the date and time right and start the
  program again. If they are right, go online once.
- Pro works 12 months offline. From 60 days before the end the licence
  screen says "Pro needs to go online once in the next N days."
- When online, the program checks once a day, in the background, that
  the licence is still active. It sends only the licence key and a
  scrambled code made from this computer's ID (a SHA-256 of the Windows
  MachineGuid, never the ID itself). Pro ends only when the server
  clearly answers that the licence was refunded or moved to another
  computer, and then only from the next start of the program. No
  answer, an error or a blocked line changes nothing.
- Lost your key? On captainmunar.com press "Send email in case you lost
  your keys" (link in Settings > Licence).
- Nothing the program writes into your PDF files carries your name or
  email.

## New in 2.4.0

- **The place where a photo was taken no longer goes into your PDF.**
  A phone can store the GPS position inside a photo, so a picture
  taken on board can show where the ship was. In earlier versions a
  JPG added to a page in Edit kept it. Now the position is taken out
  of every photo before it goes into the PDF, and the picture itself
  stays as it was. A PDF made before still holds it: if you are going
  to pass it on, make it again with this version.
- Export text never writes over an earlier file. The new one gets (1),
  (2) and so on.
- A form field on two pages: after a change in Edit, every page shows
  the new words. Before, the second page could keep the old ones.
- Edit refused the euro sign without saying why. Now it says to write
  EUR, not the euro sign.
- Compress to a size in MB (Pro): give the size you need, like 5 MB
  for a mail, and the pictures are made smaller until the file fits.
  Text is never touched. When it cannot fit, Split by size is offered.
- Images to PDF made a phone photo many times bigger. Now the PDF is
  about the size of its photos.
- Merge, Extract, Split, Reorder and fronts and backs lost the form
  fields, bookmarks, title and author. Now they are kept.
- Cut in half put a dead copy of every form box on the second half.
  Now each box works on one half only.
- Redact and the Eraser left a form box, comment or link under the
  black box in the file. Now it is taken out.
- Delete Pages left the form fields, notes and links of a deleted page
  in the file. Now they go with the page.
- After Extract the program went on with the new file. Now the first
  file stays open.
- The question about changes not saved came in a strange box. Now it
  comes in the program's own box.
- A damaged or empty file showed inner words. Now it says This file is
  damaged. or This file is empty.
- Edit Text on a turned page wrote the text level, over the page edge.
  Now it runs the same way as the old text.
- Compress on a small file said 0.00 MB. Now small sizes are in KB.
- A message or a red warning pushed the boxes under it down. Now the
  line keeps its room, so nothing moves; a long message ends in ...
  and shows whole when you hold the mouse over it.
- A new file opened on the page of the last file. Now it opens on
  page 1.
- A damaged licence file stopped a new activation being saved. Now it
  can always be saved.

## New in 2.3.1

- Pro from the old shop works until 31 March 2027; for a key from the
  new shop, write to hello@captainmunar.com.
- The free trial keeps its start date safely. A key bought in the shop
  works as before.

## New in 2.3.0

- Pro can move to a new computer when the old one is lost: the program
  asks for a 6-digit code that is sent to you by email.
- Pro pauses if the computer's clock is set back more than 48 hours.
  Set the date right and it is back.
- New program icon.
- The old shop's key check is gone. Nothing changes for buyers.

## New in 2.2.1

- New program icon.
- The licence check is tidied. Nothing changes for buyers.

## New in 2.2.0

- One computer per licence key. Enter the key on a new computer and the
  program asks if the licence should move there ("Move it here"), up to
  3 times a year. Settings > Licence has "Move to another computer".
- Pro works 12 months offline; the licence screen warns 60 days before.
- A quiet daily check when online. It never blocks opening or saving
  and never ends Pro in the middle of your work.
- "Lost your key?" line in Settings > Licence.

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
`C:\Program Files\Carmen PDF`). After an update from an older version
the program is still in the older version's folder. To find it,
right-click the Carmen PDF shortcut and choose "Open file location".

Real fix, not done yet: sign the installer, and send the built app to
Bitdefender's false-positive review.

## Updating from an older version

Install Carmen PDF over the old program. Windows sees it as an update,
not a second program.

- The old program file and its shortcuts are removed. New shortcuts are
  named Carmen PDF. The program stays in the folder it was installed
  in; a new install goes to `C:\Program Files\Carmen PDF`.
- Your licence, your trial start date and your preferences are copied
  once to `%APPDATA%\CarmenPDF` from the older version's folder. The
  old folder is left in place and is not changed.
- If the older version's output folder is in Documents, Carmen PDF
  keeps saving in it. A new install uses `Documents\Carmen PDF Output`.

The older version's folders, to find them on your disk (you have one
of each pair):

```
%APPDATA%\KantanPDF
%APPDATA%\SimplePdfEditor
Documents\Kantan PDF Output
Documents\Simple PDF Editor Output
```

## For developers

The sections below are for whoever builds or changes the code.

### How it is built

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
  merge, split, reorder, delete, rotate, compress, password, pictures,
  text), `app/edit_ops.py` (PyMuPDF: the page editor and redaction),
  `app/page_tools.py` (PyMuPDF: page numbers, watermark, flatten, crop,
  cut in half, placing signature pictures) and `app/sign_store.py` (the
  saved signatures and stamps).
  `app/api.py` is the bridge: every public method of `Api` can be
  called from JS as `window.pywebview.api.<name>(...)`.
- **One document, every tool:** `Api` holds the open document in memory
  for the whole session. Each tool continues from the result of the one
  before. Merge PDFs and Images to PDF take their own file lists; their
  result also becomes the open document.

Licence code:

- The split is enforced in Python, not only on the screen:
  `Api._require_pro` in `app/api.py` guards every `edit_*` call,
  `run_watermark` and `preview_watermark`, and in `sign_add` and
  `sign_apply` everything beyond the one free signature.
- Test builds only: started with the variable
  `CARMEN_LICENCE_SERVER=sandbox` the program talks to the sandbox copy
  of the licence server. Without it, always the live server.
- A licence key is a key from the captainmunar.com shop and nothing
  else; any other text is refused on the spot, without a call. There is
  no owner code: the owner uses an ordinary licence key.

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
  while open.
- **Long documents:** page pictures are drawn only when they come into
  view, and a change redraws only the tool that is on screen.
- **Turned pages:** a page that is stored with a rotation (many scans
  are) is shown upright. What is drawn, signed, numbered, watermarked
  or cropped on it lands where it is on screen.
- **The new tools change a copy.** Sign, Page numbers, Watermark,
  Flatten, Crop and cut in half work on a copy of the open document and
  write it only when the whole job worked. A wrong input is refused
  before any Save As window opens.

### Tests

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
python tools/preview.py            # all scenes
python tools/preview.py sign crop  # only these
```

This loads the front end in headless Microsoft Edge with a stand-in for
the Python side and a made-up PDF. Pictures go to
`C:\Users\Public\carmen-pdf-preview\shots`. It shows the page only. It
cannot show the native file dialogs or the real window frame.

The packed program in its real window, on the Windows laptop, with the
Windows Python of the build folder:

```
venv-win\Scripts\python.exe tools\real_check.py dist\CarmenPDF\CarmenPDF.exe
venv-win\Scripts\python.exe tools\real_check.py dist\CarmenPDF\CarmenPDF.exe sign tools
```

`tools/real_check.py` starts the packed program with a temporary
settings folder and a temporary Documents folder, so your own settings,
licence, saved signatures and results are never touched. It sends
clicks, drags and typing to the page through the WebView2 debug port
(your mouse and keyboard are not used), fills the real Open and Save As
windows by window message, and opens every saved result with PyMuPDF to
see that the drawing, the signature, the page numbers and so on are
really in the file. Scenes: `licence` (settings and a Pro licence of
the older versions carry over), `look`, `drop` (drag and drop), `edit`
(drawing and redacting with the mouse), `sign`, `tools`, `folders`,
`typed` (text in Edit: the size in points, a long line that wraps, the
saved page against the page while typing) and `wording` ("1 page",
"2 pages").
Pictures of the program's own windows go to
`C:\Users\Public\carmen-pdf-real\shots`, or to the folder named in
`CARMEN_REAL_SHOTS`. It needs the package `websocket-client` in
`C:\Users\Public\carmen-pdf-real\lib`.

`tools/real_memory_check.py <exe> <big.pdf>` opens one big PDF ten
times in the packed program, runs a few tools and prints the memory of
the Python part and of the browser part after every step. Make the big
PDF with `tools/make_big_pdf.py out.pdf` (340 pages of made-up text,
fonts and pictures). Use it to compare two builds.

`python3 main.py` runs the real app. On Linux it needs a pywebview GUI
back end (`pip install pyqt6 pyqt6-webengine qtpy`), for development
only. With the variable `CARMEN_PDF_SHOW` set to a tool name or to
`menu`, `howto`, `preferences`, `licence`, `suggest` or `about`, the app
opens straight on that screen. With `CARMEN_PDF_DOCUMENTS` set to a
folder that is there, that folder is used in place of Documents (this
is what keeps `tools/real_check.py` out of the real Documents folder).

### How update checking works

`app/version.py` holds `APP_NAME` and `APP_VERSION`. The app checks once
at start (silent unless there is a newer version) and from Settings >
Check for updates (always answers).

A token must never be put in a program, so `app/update_check.py` reads
a small public file,
`versions.json` in [Trozovka/app-versions](https://github.com/Trozovka/app-versions):
a version number and a download link, nothing else. It reads the key
`carmen-pdf` and falls back to the two keys of the older versions.

On each release: bump `APP_VERSION`, `installer.iss` (`AppVersion` and
`VersionInfoVersion`) and `version_info.txt`, and update the `carmen-pdf` entry in that file. A
test checks that the three version numbers in this repo agree.

### Building the installer

A Windows `.exe` cannot be built from Linux/WSL. The GitHub Actions
workflow `.github/workflows/build.yml` builds it on a `windows-latest`
runner. It is started by hand (Actions tab, or `gh workflow run`), not
on every push.

1. Installs the Python packages and PyInstaller.
2. Imports the key packages once, so a bad wheel fails here in plain
   sight (`shell: bash` on purpose: PowerShell does not fail a step on
   a non-zero exit).
3. Packs the app into `dist/CarmenPDF/` with PyInstaller (`--onedir`,
   `--noconsole`). `--collect-all pythonnet` and `clr_loader` are
   needed: pywebview's Windows back end imports `clr` deep inside a
   dynamic import chain that PyInstaller does not follow, and without
   them the packed app fails at start with `Failed to resolve
   Python.Runtime.Loader.Initialize`. `--add-data "web;web"` packs the
   front end.
4. Starts the packed app and checks that it is still running after 10
   seconds.
5. Wraps `dist/CarmenPDF/` into one installer with Inno Setup
   (`installer.iss`): `CarmenPDFSetup.exe`. The installer also puts
   `LICENSE.txt` and `THIRD-PARTY-NOTICES.md` in the program folder and
   installs the WebView2 Runtime when it is missing.
6. Publishes a release tagged `latest-build` in this repo.

`installer.iss` must keep its `AppId`. That is what makes each new
version an update of the one before on the user's computer, also across
the two changes of name.

On a Windows computer the same two steps can be run by hand in a copy
of the committed tree with a Windows Python in `venv-win`: PyInstaller
with the options above, then Inno Setup, `ISCC.exe installer.iss`. The
installer lands in `installer_output\CarmenPDFSetup.exe`.

## Licence

Open source, AGPL-3.0. See `LICENSE` and `THIRD-PARTY-NOTICES.md`.
