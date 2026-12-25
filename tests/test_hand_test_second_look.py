"""Faults from HQ's second hand test of Carmen PDF 2.4.0 (25 Dec 2026)."""
import struct
import zlib
from io import BytesIO
from pathlib import Path

import fitz
import pytest
from PIL import Image, PngImagePlugin

from app import edit_ops, page_tools, pdf_ops

# --- Fault 1: no position of a photo goes into the PDF --------------------------------------

# Made-up place and owner: never the position of a real photo.
LAT = ((47, 1), (31, 1), (176543, 10000))
LON = ((122, 1), (19, 1), (284917, 10000))
SECRETS = (b"47,31.29423N", b"122,19.47486W", b"OWNERZQX", b"SER778899", b"NOTEQQX", b"IPTCQQX",
           b"EXTQQX", b"SECONDQQX")
LAT_BYTES = struct.pack(">II", 176543, 10000)  # the seconds of the made-up latitude, as EXIF stores them
LON_BYTES = struct.pack(">II", 284917, 10000)


def _segment(marker: int, payload: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


def _gps_exif(orientation: int = 1, owner: bytes = b"OWNERZQX") -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x013B] = owner.decode()          # Artist
    exif[0xA431] = "SER778899"             # body serial number (stored in the first part here)
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", tuple(a / b for a, b in LAT)
    gps[3], gps[4] = "W", tuple(a / b for a, b in LON)
    return exif.tobytes()


def _xmp() -> bytes:
    return (b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:RDF "
            b"xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'><rdf:Description "
            b"xmlns:exif='http://ns.adobe.com/exif/1.0/' exif:GPSLatitude='47,31.29423N' "
            b"exif:GPSLongitude='122,19.47486W'/></rdf:RDF></x:xmpmeta>")


def _leaky_jpeg(size=(320, 240), orientation: int = 1) -> bytes:
    """A made-up phone photo with every kind of details block: EXIF with
    GPS, XMP and extended XMP, Photoshop/IPTC, a comment, a colour
    profile, an MPF block and a second picture after the end with its
    own EXIF. Plain colours (no noise), so the made-up numbers cannot
    turn up in the picture data by chance."""
    img = Image.new("RGB", size, (30, 90, 200))
    img.paste((255, 0, 0), (0, 0, size[0] // 4, size[1] // 4))
    from PIL import ImageCms
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    buffer = BytesIO()
    img.save(buffer, format="JPEG", quality=90, exif=_gps_exif(orientation), icc_profile=icc,
             comment=b"NOTEQQX")
    data = buffer.getvalue()
    second = BytesIO()
    Image.new("RGB", (40, 30), (0, 200, 0)).save(second, format="JPEG", exif=_gps_exif(owner=b"SECONDQQX"))
    extra = (_segment(0xE1, _xmp())
             + _segment(0xE1, b"http://ns.adobe.com/xmp/extension/\x00" + b"0" * 32 + b"\x00\x00\x00\x10\x00\x00\x00\x00EXTQQX exif:GPSLatitude")
             + _segment(0xED, b"Photoshop 3.0\x008BIM\x04\x04\x00\x00\x00\x00\x00\x0bIPTCQQX\x00\x00\x00\x00")
             + _segment(0xE2, b"MPF\x00" + b"\x00" * 16))
    # the extra blocks go right after the start mark, before the tables
    return data[:2] + extra + data[2:] + second.getvalue()


def _scan_data(jpeg: bytes) -> bytes:
    """The picture data of the first picture: from its first scan to its end mark."""
    start = jpeg.index(b"\xff\xda")
    return jpeg[start:jpeg.index(b"\xff\xd9", start) + 2]


def _everything(path: Path) -> bytes:
    """The PDF's bytes and every stream in it, decompressed."""
    doc = fitz.open(path)
    parts = [path.read_bytes()]
    for xref in range(1, doc.xref_length()):
        if doc.xref_is_stream(xref):
            parts.append(doc.xref_stream_raw(xref) or b"")
            try:
                parts.append(doc.xref_stream(xref) or b"")
            except Exception:
                pass
        parts.append((doc.xref_object(xref) or "").encode("latin-1", "replace"))
    parts.append(str(doc.metadata).encode())
    parts.append((doc.get_xml_metadata() or "").encode())
    doc.close()
    return b"".join(parts)


def _images_out_of(path: Path) -> list[bytes]:
    doc = fitz.open(path)
    out = [doc.xref_stream_raw(xref) for page in doc for xref, *_ in page.get_images(full=True)]
    doc.close()
    return out


def _assert_no_details(path: Path) -> None:
    everything = _everything(path)
    for secret in SECRETS + (LAT_BYTES, LON_BYTES, b"Exif\x00\x00", b"GPSLatitude", b"8BIM",
                             b"http://ns.adobe.com/xap/1.0/", b"MPF\x00"):
        assert secret not in everything, secret
    for raw in _images_out_of(path):
        if raw[:2] == b"\xff\xd8":
            with Image.open(BytesIO(raw)) as img:
                assert not len(img.getexif()) and not img.getexif().get_ifd(0x8825)
                assert not {"exif", "xmp", "photoshop", "comment"} & set(img.info)
            assert not pdf_ops.jpeg_holds_details(raw)


def test_images_to_pdf_takes_every_detail_out_of_a_jpg_and_keeps_its_picture_data(tmp_path):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(_leaky_jpeg())
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([str(photo)], str(out))
    _assert_no_details(out)
    (image,) = _images_out_of(out)
    assert _scan_data(image) == _scan_data(photo.read_bytes())   # not stored again
    assert b"ICC_PROFILE\x00" in image and image.startswith(b"\xff\xd8\xff")


def test_a_turned_photo_without_its_details_still_stands_upright(tmp_path):
    photo = tmp_path / "turned.jpg"
    photo.write_bytes(_leaky_jpeg(size=(400, 300), orientation=6))
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([str(photo)], str(out))
    _assert_no_details(out)
    doc = fitz.open(out)
    page = doc[0]
    box = page.get_image_info()[0]["bbox"]
    assert page.rect.width < page.rect.height and box[2] - box[0] < box[3] - box[1]
    pix = page.get_pixmap(dpi=36)
    sx, sy = pix.width / page.rect.width, pix.height / page.rect.height
    r, g, b = pix.pixel(int((box[2] - 5) * sx), int((box[1] + 5) * sy))  # mark 6: red top right
    assert r > 200 and g < 60 and b < 60
    doc.close()


def test_other_picture_kinds_bring_no_details_into_the_pdf(tmp_path):
    img = Image.new("RGB", (64, 48), (10, 200, 30))
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "NOTEQQX")
    info.add_itxt("XML:com.adobe.xmp", _xmp()[29:].decode())
    img.save(tmp_path / "a.png", format="PNG", pnginfo=info, exif=_gps_exif())
    img.save(tmp_path / "b.tif", format="TIFF", exif=_gps_exif(), description="NOTEQQX")
    img.save(tmp_path / "c.webp", format="WEBP", exif=_gps_exif(), xmp=_xmp()[29:])
    img.save(tmp_path / "d.gif", format="GIF", comment=b"NOTEQQX")
    img.save(tmp_path / "e.bmp", format="BMP")
    names = ["a.png", "b.tif", "c.webp", "d.gif", "e.bmp"]
    out = tmp_path / "o.pdf"
    assert pdf_ops.images_to_pdf([str(tmp_path / n) for n in names], str(out)) == 5
    _assert_no_details(out)


def test_the_pdf_details_name_no_place_owner_or_file(tmp_path):
    photo = tmp_path / "Captain photo OWNERZQX.jpg"
    photo.write_bytes(_leaky_jpeg())
    out = tmp_path / "o.pdf"
    pdf_ops.images_to_pdf([str(photo)], str(out))
    doc = fitz.open(out)
    assert not any(doc.metadata.get(k) for k in ("author", "title", "subject", "keywords"))
    assert not doc.get_xml_metadata()
    doc.close()
    assert str(tmp_path).encode() not in out.read_bytes() and b"Captain photo" not in _everything(out)


def test_a_position_still_found_after_writing_means_nothing_is_saved(tmp_path, monkeypatch):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(_leaky_jpeg())
    out = tmp_path / "o.pdf"
    monkeypatch.setattr(pdf_ops, "picture_without_details", lambda data: (data, 0))  # as if the cut failed
    with pytest.raises(pdf_ops.PdfOpsError) as e:
        pdf_ops.images_to_pdf([str(photo)], str(out))
    assert str(e.value) == "This photo holds a GPS position that could not be taken out. Nothing was saved."
    assert not out.exists()


def test_a_jpg_that_cannot_be_cut_is_not_put_in():
    broken = b"\xff\xd8\xff\xe1\x00\x40Exif\x00\x00"  # a block longer than the file
    with pytest.raises(pdf_ops.PdfOpsError, match="GPS position"):
        pdf_ops.picture_without_details(broken)


def test_progressive_jpg_keeps_every_scan_and_loses_its_details():
    img = Image.new("RGB", (200, 150), (200, 100, 50))
    buffer = BytesIO()
    img.save(buffer, format="JPEG", progressive=True, exif=_gps_exif(), comment=b"NOTEQQX")
    data = buffer.getvalue() + b"SECONDQQX trailing"
    clean, turn = pdf_ops.picture_without_details(data)
    assert turn == 0 and not any(s in clean for s in SECRETS) and b"Exif" not in clean
    start = data.index(b"\xff\xda")
    assert clean[clean.index(b"\xff\xda"):] == data[start:data.rindex(b"\xff\xd9") + 2]
    with Image.open(BytesIO(clean)) as back:
        back.load()
        assert back.size == (200, 150)


def test_edit_add_picture_and_placed_pictures_bring_no_details(tmp_path):
    raw = _leaky_jpeg(orientation=6)
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    edit_ops.add_image(doc, 0, 50, 50, 200, 250, raw)
    page_tools.place_picture(doc[1], 50, 50, 200, 250, image_bytes=raw)
    out = tmp_path / "e.pdf"
    doc.save(out)
    doc.close()
    _assert_no_details(out)
    for image in _images_out_of(out):
        assert _scan_data(image) == _scan_data(raw)
    # the turn mark is given back as a turn on the page: red stands top right
    doc = fitz.open(out)
    for page in doc:
        box = page.get_image_info()[0]["bbox"]
        pix = page.get_pixmap(dpi=72)
        r, g, b = pix.pixel(int(box[2]) - 4, int(box[1]) + 4)
        assert r > 200 and g < 60 and b < 60
    doc.close()


def test_png_text_and_exif_chunks_do_not_reach_the_pdf_through_edit(tmp_path):
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "NOTEQQX")
    buffer = BytesIO()
    Image.new("RGB", (40, 40), (1, 2, 3)).save(buffer, format="PNG", pnginfo=info, exif=_gps_exif())
    doc = fitz.open()
    doc.new_page()
    edit_ops.add_image(doc, 0, 10, 10, 100, 100, buffer.getvalue())
    out = tmp_path / "p.pdf"
    doc.save(out)
    doc.close()
    _assert_no_details(out)


# --- Fault 2: a tool that keeps the first file open never writes over a file ----------------

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def api():
    from app.api import Api
    instance = Api()
    yield instance
    instance.shutdown()


def test_a_second_extract_gets_a_new_name_and_the_first_stays(api):
    api._load_from_path(str(FIXTURES / "a.pdf"))
    first = api.run_split("extract", "1-2")
    second = api.run_split("extract", "4")
    assert first["ok"] and second["ok"]
    one, two = Path(first["output_path"]), Path(second["output_path"])
    assert one.name == "a_extracted.pdf" and two.name == "a_extracted (1).pdf"
    assert fitz.open(one).page_count == 2 and fitz.open(two).page_count == 1


def test_a_second_text_export_gets_a_new_name(api):
    api._load_from_path(str(FIXTURES / "a.pdf"))
    first = api.run_export_text()
    second = api.run_export_text()
    assert Path(first["output_path"]).name == "a.txt"
    assert Path(second["output_path"]).name == "a (1).txt"
    assert Path(first["output_path"]).exists()


def test_tools_that_keep_the_first_file_open_never_write_over_their_last_result(api):
    api._load_from_path(str(FIXTURES / "a.pdf"))
    names = set()
    for _ in range(2):
        for answer in (api.run_split("split", "1,2"), api.run_split_by_size(10),
                       api.run_export_images("png", 72, "1"), api.run_export_embedded_images()):
            if answer.get("ok"):
                names.update(answer.get("output_paths") or [])
    for _ in range(2):
        answer = api.run_split("extract", "1")
        names.add(answer["output_path"])
    # every file written is a file of its own, still there
    assert all(Path(n).exists() for n in names)
    assert len([n for n in names if n.endswith("_extracted.pdf") or "_extracted (" in n]) == 2


# --- Fault 3: a field with boxes on two pages is drawn again on every page ------------------

def _field_on_two_pages(path: Path) -> Path:
    """A made-up form: the ship's name, a check box and a radio group,
    each with one box on page 1 and one on page 2. Each box carries its
    own drawn picture with the old words, as a real form does."""
    import pikepdf
    doc = fitz.open()
    for _ in range(2):
        doc.new_page()
    doc.save(path)
    doc.close()
    Name, Dictionary = pikepdf.Name, pikepdf.Dictionary
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        helv = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
        pdf.Root.AcroForm = Dictionary(Fields=[], DR=Dictionary(Font=Dictionary(Helv=helv)))

        def drawn(words: bytes):
            stream = pdf.make_stream(b"/Tx BMC BT /Helv 12 Tf 2 5 Td (" + words + b") Tj ET EMC")
            stream.Type, stream.Subtype, stream.BBox = Name.XObject, Name.Form, [0, 0, 200, 20]
            stream.Resources = Dictionary(Font=Dictionary(Helv=helv))
            return stream

        def looks(*states):
            return Dictionary(N=Dictionary({f"/{s}": pdf.make_stream(b"") for s in states}))
        ship = pdf.make_indirect(Dictionary(FT=Name.Tx, T="ship", V="MV OLDNAME", DA="/Helv 12 Tf 0 g", Kids=[]))
        ticked = pdf.make_indirect(Dictionary(FT=Name.Btn, T="ticked", V=Name.Off, Kids=[]))
        cargo = pdf.make_indirect(Dictionary(FT=Name.Btn, Ff=49152, T="cargo", V=Name("/grain"), Kids=[]))
        for page_no, state in ((0, "grain"), (1, "coal")):
            page = pdf.pages[page_no].obj
            page.Annots = pikepdf.Array()
            for field, y, extra in (
                    (ship, 700, {"AP": Dictionary(N=drawn(b"MV OLDNAME"))}),
                    (ticked, 650, {"AS": Name.Off, "AP": looks("Yes", "Off")}),
                    (cargo, 600, {"AS": Name("/grain") if state == "grain" else Name.Off, "AP": looks(state, "Off")})):
                kid = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=[100, y, 300, y + 20],
                                                   Parent=field, P=page, F=4, **extra))
                field.Kids.append(kid)
                page.Annots.append(kid)
        for field in (ship, ticked, cargo):
            pdf.Root.AcroForm.Fields.append(field)
        pdf.save(path)
    return path


def _states(path: Path, name: str) -> list[str]:
    import pikepdf
    with pikepdf.open(path) as pdf:
        return [str(a.get("/AS")) for page in pdf.pages for a in page.get("/Annots", [])
                if str(a.Parent.T) == name]


def test_a_field_on_two_pages_shows_the_new_words_on_both_pages_after_save(api, tmp_path):
    src = _field_on_two_pages(tmp_path / "two page.pdf")
    assert [p.get_text().strip() for p in fitz.open(src)] == ["MV OLDNAME", "MV OLDNAME"]
    api._load_from_path(str(src))
    assert api.edit_fill_form_field(0, "ship", "MV CHANGED")["ok"]
    saved = Path(api.edit_save()["output_path"])
    doc = fitz.open(saved)
    assert [p.get_text().strip() for p in doc] == ["MV CHANGED", "MV CHANGED"]   # what is shown and printed
    for page in doc:  # the page as a picture: the box is not empty
        pix = page.get_pixmap(clip=fitz.Rect(100, 842 - 720, 300, 842 - 700), dpi=72)
        assert min(pix.samples) < 100
    doc.close()
    assert b"OLDNAME" not in _everything(saved)


def test_check_box_and_radio_group_on_two_pages_change_on_both_pages(api, tmp_path):
    src = _field_on_two_pages(tmp_path / "two page.pdf")
    api._load_from_path(str(src))
    page_two = {f["name"]: f for f in api.get_form_fields(1)["fields"]}
    assert api.edit_fill_form_field(1, "ticked", True, page_two["ticked"]["xref"])["ok"]
    assert api.edit_fill_form_field(1, "cargo", True, page_two["cargo"]["xref"])["ok"]  # coal, on page 2
    saved = Path(api.edit_save()["output_path"])
    assert _states(saved, "ticked") == ["/Yes", "/Yes"]
    assert _states(saved, "cargo") == ["/Off", "/coal"]
    doc = fitz.open(saved)
    values = {(w.field_name, p.number): w.field_value for p in doc for w in p.widgets()}
    doc.close()
    assert values[("cargo", 0)] in ("Off", False) and values[("cargo", 1)] == "coal"


# --- Small: the red lines of Edit start with what to do --------------------------------------

def test_the_red_lines_of_edit_start_with_what_to_do():
    assert edit_ops.unwritable_message(["€"]).startswith("Write EUR, not the euro sign.")
    assert edit_ops.unwritable_message(["€", "Ж"]).startswith("Write EUR, not the euro sign,")
    assert edit_ops.unwritable_message(["Ж"]).startswith("Use only Latin letters")
    doc = fitz.open()
    doc.new_page()
    with pytest.raises(edit_ops.EditOpsError) as caught:
        edit_ops.add_text(doc, 0, 500, 50, "A line far too long for the page " * 3, 12)
    assert str(caught.value).startswith("Move the text")
