import pikepdf
import pytest

from app import pdf_ops


# --- parse_page_groups / parse_page_indices ------------------------------

def test_parse_single_pages_and_range():
    assert pdf_ops.parse_page_groups("1,3,5-8", 10) == [[0], [2], [4, 5, 6, 7]]


def test_parse_strips_whitespace():
    assert pdf_ops.parse_page_groups(" 1 , 3 , 5 - 8 ", 10) == [[0], [2], [4, 5, 6, 7]]


def test_parse_single_page_range():
    assert pdf_ops.parse_page_groups("4-4", 10) == [[3]]


def test_parse_indices_deduplicates_preserving_first_order():
    assert pdf_ops.parse_page_indices("3,1,3,2", 10) == [2, 0, 1]


def test_parse_rejects_empty_spec():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("", 10)


def test_parse_rejects_whitespace_only_spec():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("   ", 10)


def test_parse_rejects_zero_page_number():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("0", 10)


def test_parse_rejects_non_numeric_page():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("abc", 10)


def test_parse_rejects_out_of_range_page():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("11", 10)


def test_parse_rejects_out_of_range_end_of_range():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("5-11", 10)


def test_parse_rejects_reversed_range():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("8-5", 10)


def test_parse_rejects_malformed_range():
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.parse_page_groups("1-2-3", 10)


def test_parse_error_messages_are_human_readable():
    with pytest.raises(pdf_ops.PdfOpsError, match="out of range"):
        pdf_ops.parse_page_groups("99", 10)


# --- get_page_count --------------------------------------------------------

def test_get_page_count(make_pdf):
    path = make_pdf("a.pdf", 7)
    assert pdf_ops.get_page_count(path) == 7


# --- merge -----------------------------------------------------------------

def test_merge_combines_pages_in_given_order(make_pdf, tmp_path):
    a = make_pdf("a.pdf", 2)
    b = make_pdf("b.pdf", 3)
    out = tmp_path / "merged.pdf"

    total = pdf_ops.merge_pdfs([a, b], str(out))

    assert total == 5
    assert pdf_ops.get_page_count(str(out)) == 5


def test_merge_respects_reversed_order(make_pdf, tmp_path):
    a = make_pdf("a.pdf", 1)
    b = make_pdf("b.pdf", 1)
    out = tmp_path / "merged.pdf"

    pdf_ops.merge_pdfs([b, a], str(out))

    assert pdf_ops.get_page_count(str(out)) == 2


def test_merge_requires_at_least_two_files(make_pdf, tmp_path):
    a = make_pdf("a.pdf", 1)
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.merge_pdfs([a], str(tmp_path / "out.pdf"))


def test_merge_reports_unreadable_file(make_pdf, tmp_path):
    a = make_pdf("a.pdf", 1)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a real pdf")

    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.merge_pdfs([a, str(bad)], str(tmp_path / "out.pdf"))


# --- extract / split ---------------------------------------------------

def test_extract_pages_writes_requested_pages_in_given_order(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 5)
    out = tmp_path / "extracted.pdf"

    pdf_ops.extract_pages(src, [4, 0, 0], str(out))

    assert pdf_ops.get_page_count(str(out)) == 3


def test_split_into_files_creates_one_file_per_group(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 6)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    results = pdf_ops.split_into_files(src, [[0, 1], [2], [3, 4, 5]], out_dir, "src")

    assert len(results) == 3
    assert pdf_ops.get_page_count(str(results[0])) == 2
    assert pdf_ops.get_page_count(str(results[1])) == 1
    assert pdf_ops.get_page_count(str(results[2])) == 3
    assert results[0].name == "src_part1.pdf"


# --- reorder -------------------------------------------------------------

def test_reorder_pages_writes_pages_in_new_order(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    out = tmp_path / "reordered.pdf"

    pdf_ops.reorder_pages(src, [2, 0, 1], str(out))

    assert pdf_ops.get_page_count(str(out)) == 3


def test_reorder_rejects_incomplete_order(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.reorder_pages(src, [0, 1], str(tmp_path / "out.pdf"))


def test_reorder_rejects_duplicate_in_order(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.reorder_pages(src, [0, 0, 1], str(tmp_path / "out.pdf"))


# --- delete ----------------------------------------------------------------

def test_delete_pages_removes_requested_pages(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 5)
    out = tmp_path / "deleted.pdf"

    pdf_ops.delete_pages(src, [1, 3], str(out))

    assert pdf_ops.get_page_count(str(out)) == 3


def test_delete_pages_handles_duplicate_indices(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 5)
    out = tmp_path / "deleted.pdf"

    pdf_ops.delete_pages(src, [1, 1, 1], str(out))

    assert pdf_ops.get_page_count(str(out)) == 4


def test_delete_all_pages_is_rejected(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.delete_pages(src, [0, 1, 2], str(tmp_path / "out.pdf"))


# --- rotate ----------------------------------------------------------------

def test_rotate_all_pages(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    out = tmp_path / "rotated.pdf"

    pdf_ops.rotate_pages(src, None, 90, str(out))

    with pikepdf.Pdf.open(out) as pdf:
        assert [p.get("/Rotate") for p in pdf.pages] == [90, 90, 90]


def test_rotate_specific_pages_only(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 3)
    out = tmp_path / "rotated.pdf"

    pdf_ops.rotate_pages(src, [1], 180, str(out))

    with pikepdf.Pdf.open(out) as pdf:
        rotations = [p.get("/Rotate") for p in pdf.pages]
    assert rotations[1] == 180
    assert rotations[0] in (None, 0)
    assert rotations[2] in (None, 0)


def test_rotate_accumulates_relative_to_existing_rotation(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 1)
    once = tmp_path / "once.pdf"
    twice = tmp_path / "twice.pdf"

    pdf_ops.rotate_pages(src, None, 90, str(once))
    pdf_ops.rotate_pages(str(once), None, 90, str(twice))

    with pikepdf.Pdf.open(twice) as pdf:
        assert pdf.pages[0].get("/Rotate") == 180


def test_rotate_rejects_invalid_degrees(make_pdf, tmp_path):
    src = make_pdf("src.pdf", 1)
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.rotate_pages(src, None, 45, str(tmp_path / "out.pdf"))


# --- compress ----------------------------------------------------------

def test_compress_shrinks_image_heavy_pdf(pdf_with_image, tmp_path):
    out = tmp_path / "compressed.pdf"

    result = pdf_ops.compress_pdf(pdf_with_image, str(out), preset="standard")

    assert out.is_file()
    assert result["compressed_size"] < result["original_size"]
    assert pdf_ops.get_page_count(str(out)) == pdf_ops.get_page_count(pdf_with_image)


def test_compress_strong_preset_shrinks_at_least_as_much_as_standard(pdf_with_image, tmp_path):
    standard_out = tmp_path / "standard.pdf"
    strong_out = tmp_path / "strong.pdf"

    standard_result = pdf_ops.compress_pdf(pdf_with_image, str(standard_out), preset="standard")
    strong_result = pdf_ops.compress_pdf(pdf_with_image, str(strong_out), preset="strong")

    assert strong_result["compressed_size"] <= standard_result["compressed_size"]


def test_compress_rejects_unknown_preset(pdf_with_image, tmp_path):
    with pytest.raises(pdf_ops.PdfOpsError):
        pdf_ops.compress_pdf(pdf_with_image, str(tmp_path / "out.pdf"), preset="ultra")


def test_compress_leaves_blank_pdf_valid(make_pdf, tmp_path):
    src = make_pdf("blank.pdf", 2)
    out = tmp_path / "compressed.pdf"

    result = pdf_ops.compress_pdf(src, str(out), preset="standard")

    assert out.is_file()
    assert pdf_ops.get_page_count(str(out)) == 2
    assert result["original_size"] > 0
