# Simple PDF Editor: merge, split, compress and edit PDF files on Windows

Downloads for Simple PDF Editor (Windows 10/11). It works on your own computer: no account, and your documents are never uploaded.

Keywords: PDF editor offline, merge PDF, split PDF, extract pages, reorder pages, delete pages, rotate PDF, compress PDF, reduce PDF size, fill PDF form, redact PDF, Windows.

---

## Download
Open [Releases](https://github.com/Trozovka/simple-pdf-editor-releases/releases/latest) and take the file `SimplePdfEditorSetup.exe`. If Windows shows "Windows protected your PC", press More info, then Run anyway.

## How to use
1. Run `SimplePdfEditorSetup.exe` and start Simple PDF Editor.
2. Drag a PDF into the window, or press "click to browse".
3. Pick a tool in the row under the green bar: Merge, Split / Extract, Reorder, Delete Pages, Rotate, Compress or Edit.
4. The new file is saved in Documents, folder "Simple PDF Editor Output". Your original file is not changed.
5. Settings is the gear at the top right: Licence, Check for updates, Suggest an improvement, About.

## What it does
- Merge several PDFs into one.
- Split a PDF, or take out the pages you need.
- Reorder, delete and rotate pages.
- Compress a PDF to a smaller file.
- Edit the page (Pro): type text, draw shapes, place pictures and signatures, highlight, strike out, black out, fill and add form fields, add links, find and replace words.

## Free and Pro
Free for good: Merge, Split / Extract, Reorder, Delete Pages, Rotate and Compress. The page editor (Edit) is the Pro part. Every new install has all of Pro for 30 days.

Pro is one payment, no subscription. To buy, open Settings > Licence in the app and press the buy button. After buying, paste the licence key there. Questions: hello@captainmunar.com.

---

## For developers
The whole source code is in this repository. Python, with pikepdf and PyMuPDF for the PDF work, pdf.js and Fabric.js for the page view, in a native window (pywebview, WebView2). Packed with PyInstaller and Inno Setup (`installer.iss`, `.github/workflows/build.yml`).

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python main.py
venv\Scripts\python -m pytest tests
```

Parts by others keep their own licences: PyMuPDF (AGPL-3.0), pikepdf (MPL-2.0), pdf.js (Apache-2.0), Fabric.js (MIT), Pillow (MIT-CMU), requests (Apache-2.0), pywebview (BSD-3), IBM Plex Sans (SIL Open Font License). The WebView2 runtime is a Microsoft system part and is not in this repository.

---

## Licence
GNU Affero General Public License, version 3 (AGPL-3.0). See [LICENSE](LICENSE) for the full text.

```
Copyright (c) 2026 John Winsome Munar
```

In plain words: you may read, build, change and share this code. If you pass on or publish a changed version, you must publish your source code under the same licence and keep the copyright notice above.

**Name and icon.** The licence covers the code. The name "Simple PDF Editor" and the app icon are not part of it. A changed version must use its own name and its own icon.

---

By John Winsome Munar, Master Mariner. [captainmunar.com](https://captainmunar.com) · [GitHub](https://github.com/Trozovka). This program is not maritime; it is one of the small Windows tools I wrote for everyday work.
