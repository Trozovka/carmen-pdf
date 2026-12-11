# Third-party notices

Carmen PDF is open source under the GNU Affero General Public License,
version 3 (AGPL-3.0). The full text is in the file LICENSE (LICENSE.txt
in the installed program folder).

Carmen PDF is built with the parts below. Each one stays under its own
licence. Thank you to the people who make them.

| Part | What it does here | Licence | Home |
| --- | --- | --- | --- |
| PyMuPDF (with MuPDF) | Page editing, redaction, pictures, passwords on open | AGPL-3.0 | https://github.com/pymupdf/PyMuPDF |
| pikepdf (with qpdf) | Merge, split, reorder, delete, rotate, compress, add password | MPL-2.0 (qpdf: Apache-2.0) | https://github.com/pikepdf/pikepdf |
| pdf.js | Shows the pages on screen | Apache-2.0 | https://github.com/mozilla/pdf.js |
| Fabric.js | Drawing layer of the page editor | MIT | https://github.com/fabricjs/fabric.js |
| Pillow | Reads and writes pictures | MIT-CMU (HPND) | https://github.com/python-pillow/Pillow |
| requests | Licence key check and update check | Apache-2.0 | https://github.com/psf/requests |
| pywebview | The program window | BSD-3-Clause | https://github.com/r0x0r/pywebview |
| pythonnet | Used by pywebview on Windows | MIT | https://github.com/pythonnet/pythonnet |
| PyQt6 and Qt WebEngine (Linux program only) | The program window on Linux | PyQt6: GPL-3.0; Qt: LGPL-3.0 (Qt WebEngine includes Chromium, BSD-style) | https://www.riverbankcomputing.com/software/pyqt/ and https://www.qt.io |
| QtPy (Linux program only) | Used by pywebview on Linux | MIT | https://github.com/spyder-ide/qtpy |
| bottle | Used by pywebview | MIT | https://github.com/bottlepy/bottle |
| IBM Plex Sans | The typeface | SIL Open Font License 1.1 | https://github.com/IBM/plex |
| Nunito | The letters in the logo, kept as drawn shapes. The font file itself is not shipped | SIL Open Font License 1.1 | https://github.com/googlefonts/nunito |
| Python | The language the program runs on | PSF License | https://www.python.org |

Licence texts shipped with the program:

- `LICENSE` (AGPL-3.0), which also covers PyMuPDF
- `web/vendor/pdfjs/LICENSE` (Apache-2.0)
- `web/vendor/fabric/LICENSE` (MIT)
- `web/fonts/OFL.txt` (SIL Open Font License 1.1)

The other parts are installed from the Python package index. Their
licence texts are in the package folders inside the program folder, and
at the home pages listed above.

The Microsoft Edge WebView2 Runtime is not part of Carmen PDF. The
installer runs Microsoft's own small setup for it when it is missing.

The Linux program (a folder made with PyInstaller) carries the parts
above, PyQt6 and Qt WebEngine included, and its own copy of Python. It
does not use WebView2. AGPL-3.0 allows combining with GPL-3.0 parts
such as PyQt6.
