"""Pipeline-level tests: normalization, PDF parsing, OCR engines, spreadsheets, security."""
import io
import shutil
import struct
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
import pymupdf as fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.core.security import escape_spreadsheet_cell, guard_xlsx_zip_bomb
from app.pipelines.normalization import (
    bangla_to_ascii_digits,
    normalize_currency,
    normalize_supplier_name,
    parse_date_with_ambiguity,
    parse_decimal_amount,
)
from app.pipelines.ocr import CorruptedImageError, extract_image_file
from app.pipelines.pdf_parser import (
    CorruptedPdfError,
    EncryptedPdfError,
    inspect_pdf_metadata,
    segment_pages_into_invoices,
    stream_pdf_pages,
)
from app.pipelines.spreadsheet_parser import CorruptedSpreadsheetError, map_ledger_columns, parse_spreadsheet_file


def _build_minimal_biff5_xls(rows: list[list[str]]) -> bytes:
    """Build a valid minimal BIFF5 .xls stream for testing xlrd parsing without external libs."""
    def rec(rid: int, payload: bytes = b"") -> bytes:
        return struct.pack("<HH", rid, len(payload)) + payload

    def label(r: int, c: int, text: str) -> bytes:
        b = text.encode("latin-1")
        return rec(0x0204, struct.pack("<HHHH", r, c, 0, len(b)) + b)

    wb_bof = rec(0x0809, struct.pack("<HHHH", 0x0500, 0x0005, 0, 0))
    codepage = rec(0x0042, struct.pack("<H", 1252))
    sname = b"Sheet1"
    bs_dummy = struct.pack("<IHB", 0, 0, len(sname)) + sname
    eof = rec(0x000A)
    wb_globals_len = len(wb_bof) + len(codepage) + (4 + len(bs_dummy)) + len(eof)
    bs = rec(0x0085, struct.pack("<IHB", wb_globals_len, 0, len(sname)) + sname)
    ws_bof = rec(0x0809, struct.pack("<HHHH", 0x0500, 0x0010, 0, 0))
    cells = b"".join(
        label(r_idx, c_idx, val)
        for r_idx, row in enumerate(rows)
        for c_idx, val in enumerate(row)
    )
    return wb_bof + codepage + bs + eof + ws_bof + cells + eof


# ─── 1. Bangladeshi normalization & date handling ───

def test_bangladeshi_normalization_and_dates():
    assert bangla_to_ascii_digits("১২,৩৪৫.৫০") == "12,345.50"
    assert parse_decimal_amount("৳ 1,00,000.50") == Decimal("100000.50")
    assert parse_decimal_amount("Tk ১২,৫০০") == Decimal("12500.00")
    assert normalize_currency("৳") == "BDT"
    assert normalize_currency("Tk") == "BDT"

    iso_amb, is_amb = parse_date_with_ambiguity("03/04/2026")
    assert iso_amb == "2026-04-03"
    assert is_amb is True

    iso_clear, not_amb = parse_date_with_ambiguity("25/04/2026")
    assert iso_clear == "2026-04-25"
    assert not_amb is False


def test_bangla_digit_amounts():
    assert parse_decimal_amount("৳ ১,০০,০০০.৫০") == Decimal("100000.50")
    assert parse_decimal_amount("BDT ৫০০") == Decimal("500.00")
    assert parse_decimal_amount("০.৫০") == Decimal("0.50")
    assert parse_decimal_amount("(1,250.00)") == Decimal("-1250.00")


def test_supplier_name_normalization():
    assert normalize_supplier_name("Green Care Ltd.") == "green care"
    assert normalize_supplier_name("Dhaka Pharma Inc") == "dhaka pharma"
    assert normalize_supplier_name(None) == ""


def test_named_month_date_formats():
    iso, amb = parse_date_with_ambiguity("15 Nov 2026")
    assert iso == "2026-11-15"
    assert amb is False

    iso2, amb2 = parse_date_with_ambiguity("Nov 15, 2026")
    assert iso2 == "2026-11-15"
    assert amb2 is False


# ─── 2. PDF digital, multipage segmentation, digital vs OCR routing, corruption ───

def test_pdf_digital_multipage_segmentation_and_corruption(tmp_path: Path):
    pdf_path = tmp_path / "multi_invoice.pdf"
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Page 1 of 1\nTax Invoice\nInvoice No: INV-101\nSupplier: CareMed Ltd\nTotal: 500.00 USD")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Page 1 of 1\nTax Invoice\nInvoice No: INV-102\nSupplier: Dhaka Pharma\nTotal: 1200.00 BDT")
    doc.save(pdf_path)
    doc.close()

    assert inspect_pdf_metadata(pdf_path) == 2
    pages = list(stream_pdf_pages(pdf_path))
    assert len(pages) == 2
    assert all(p.extraction_method == "digital" for p in pages)

    segments = segment_pages_into_invoices(pages)
    assert len(segments) == 2
    assert segments[0].page_start == 1 and segments[1].page_start == 2

    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 broken binary garbage")
    with pytest.raises(CorruptedPdfError):
        inspect_pdf_metadata(bad_pdf)

    enc_path = tmp_path / "encrypted.pdf"
    enc_doc = fitz.open()
    enc_doc.new_page().insert_text((72, 72), "Secret Invoice")
    enc_doc.save(enc_path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user123")
    enc_doc.close()
    with pytest.raises(EncryptedPdfError):
        inspect_pdf_metadata(enc_path)


def test_digital_pdf_text_extraction(tmp_path: Path):
    pdf_path = tmp_path / "single.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Invoice No: INV-999\nSupplier: Test Medical\nTotal: 123.45 USD")
    doc.save(pdf_path)
    doc.close()

    pages = list(stream_pdf_pages(pdf_path))
    assert len(pages) == 1
    assert "INV-999" in pages[0].raw_text
    assert pages[0].extraction_method == "digital"


def test_multipage_pdf_routes_digital_and_ocr(tmp_path: Path):
    """Page 1 has selectable digital text; Page 2 is an image-only scan with 0 text layer -> must route Page 1=digital, Page 2=ocr."""
    scan_img = Image.new("RGB", (900, 350), color="white")
    draw = ImageDraw.Draw(scan_img)
    draw.text((40, 40), "Page 1 of 1\nInvoice No: OCR-PAGE-2\nTotal: 450.00 USD", fill="black")
    img_buf = io.BytesIO()
    scan_img.save(img_buf, format="PNG")

    pdf_path = tmp_path / "hybrid_digital_and_scan.pdf"
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Page 1 of 1\nTax Invoice\nInvoice No: DIG-001\nSupplier: Digital Corp\nTotal: 100.00 USD")
    p2 = doc.new_page()
    p2.insert_image(fitz.Rect(50, 50, 550, 250), stream=img_buf.getvalue())
    doc.save(pdf_path)
    doc.close()

    pages = list(stream_pdf_pages(pdf_path))
    assert len(pages) == 2
    assert pages[0].extraction_method == "digital"
    assert pages[1].extraction_method == "ocr"
    assert pages[1].status == "completed"


# ─── 3. OCR tests (recording engine used + real Tesseract eng & ben when installed) ───

def test_image_ocr_multiframe_tiff_and_corrupt_image(tmp_path: Path):
    img = Image.new("RGB", (900, 400), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 40), "INVOICE NO: INV-8899\nSupplier: Apex Labs\nTotal: 250.00 USD", fill="black")
    png_path = tmp_path / "inv.png"
    img.save(png_path)

    res = extract_image_file(png_path)
    assert len(res) == 1
    assert res[0].engine in {"tesseract", "rapidocr"}
    print(f"[OCR_ENGINE_USED] test_image_ocr_multiframe_tiff: png={res[0].engine}")

    img2 = Image.new("RGB", (600, 300), color="white")
    ImageDraw.Draw(img2).text((30, 30), "Page 2 Total: 100.00 USD", fill="black")
    tiff_path = tmp_path / "multi.tiff"
    img.save(tiff_path, save_all=True, append_images=[img2])
    tiff_res = extract_image_file(tiff_path)
    assert len(tiff_res) == 2
    assert all(r.engine in {"tesseract", "rapidocr"} for r in tiff_res)
    print(f"[OCR_ENGINE_USED] multi_tiff={[r.engine for r in tiff_res]}")

    bad_img = tmp_path / "bad.jpg"
    bad_img.write_bytes(b"\xff\xd8\xff\xe0corrupted-bytes")
    with pytest.raises(CorruptedImageError):
        extract_image_file(bad_img)


def test_webp_magic_bytes_and_ocr(tmp_path: Path):
    from app.core.security import validate_magic_bytes
    img = Image.new("RGB", (600, 250), color="white")
    ImageDraw.Draw(img).text((30, 30), "Invoice No: WEBP-101\nTotal: 99.00 USD", fill="black")
    webp_path = tmp_path / "inv.webp"
    img.save(webp_path, format="WEBP")

    ok, err = validate_magic_bytes(webp_path, ".webp")
    assert ok is True and err is None

    res = extract_image_file(webp_path)
    assert len(res) == 1
    assert res[0].engine in {"tesseract", "rapidocr"}

    # Spoofed RIFF WAVE claiming to be .webp must fail
    fake_webp = tmp_path / "fake.webp"
    fake_webp.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
    ok_fake, err_fake = validate_magic_bytes(fake_webp, ".webp")
    assert ok_fake is False and err_fake is not None


def test_noisy_rotated_image_ocr(tmp_path: Path):
    img = Image.new("RGB", (1200, 400), color=(240, 240, 240))
    draw = ImageDraw.Draw(img)
    draw.text((50, 50), "Invoice No: INV-420\nTotal: 999.00 BDT", fill="black")
    for i in range(0, 1200, 7):
        for j in range(0, 400, 11):
            draw.point((i, j), fill=(180, 180, 180))
    img = img.rotate(3.5, expand=True, fillcolor=(240, 240, 240))
    noisy_path = tmp_path / "noisy_rotated.png"
    img.save(noisy_path)

    res = extract_image_file(noisy_path)
    assert len(res) == 1
    assert res[0].engine in {"tesseract", "rapidocr"}
    assert isinstance(res[0].confidence, float)
    print(f"[OCR_ENGINE_USED] noisy_rotated={res[0].engine} conf={res[0].confidence}")


def test_tesseract_ocr_eng_and_ben(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Exercise real Tesseract (eng + ben) when tesseract binary is installed (e.g. CI)."""
    if shutil.which("tesseract") is None:
        pytest.skip("Tesseract binary not installed on local machine (tested in Linux CI with tesseract-ocr + tesseract-ocr-ben)")

    import pytesseract
    langs = pytesseract.get_languages(config="")
    assert "eng" in langs, f"Missing eng tessdata; found {langs}"
    assert "ben" in langs, f"Missing ben tessdata; found {langs}"

    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    monkeypatch.setenv("TESSERACT_LANGS", "eng+ben")
    from app.core.config import get_settings
    get_settings.cache_clear()

    try:
        img = Image.new("RGB", (1000, 350), color="white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=24) if hasattr(ImageFont, "load_default") else None
        draw.text((40, 40), "INVOICE NO: TESS-100\nSupplier: Dhaka Health\nTotal: 550.00 BDT", fill="black", font=font)
        p = tmp_path / "tess_eng.png"
        img.save(p)

        res = extract_image_file(p)
        assert len(res) == 1
        assert res[0].engine == "tesseract"
        print(f"[OCR_ENGINE_USED] test_tesseract_ocr_eng_and_ben={res[0].engine} langs={langs}")
    finally:
        get_settings.cache_clear()


# ─── 4. Spreadsheet: multisheet xlsx, .xls, fuzzy headers, CSV encodings, malformed, zip bomb ───

def test_spreadsheet_multisheet_fuzzy_headers_and_csv_security(tmp_path: Path):
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Invoices"
    ws1.append(["Inv #", "Vendor", "Bill Date", "Grand Total", "Curr"])
    ws1.append(["INV-2026-01", "CareGuide Supplies", "2026-11-20", "1,00,000.00", "BDT"])
    ws2 = wb.create_sheet("Summary")
    ws2.append(["Note"])
    ws2.append(["November Ledger"])
    xlsx_path = tmp_path / "ledger.xlsx"
    wb.save(xlsx_path)

    ok, err = guard_xlsx_zip_bomb(xlsx_path)
    assert ok is True and err is None

    sheets = parse_spreadsheet_file(xlsx_path)
    assert len(sheets) == 2
    assert sheets[0].rows[0]["invoice_number"] == "INV-2026-01"
    assert sheets[0].rows[0]["total"] == "100000.00"
    assert sheets[0].rows[0]["currency"] == "BDT"

    mapped = map_ledger_columns(["Inv #", "Vendor", "Grand Total"])
    assert mapped["invoice_number"] == "Inv #"
    assert mapped["supplier_name"] == "Vendor"
    assert mapped["total"] == "Grand Total"

    csv_path = tmp_path / "ledger.csv"
    csv_path.write_text("Invoice No;Supplier;Total\nINV-77;Delta Medical;450.50\n", encoding="utf-8")
    csv_sheets = parse_spreadsheet_file(csv_path)
    assert len(csv_sheets) == 1
    assert csv_sheets[0].rows[0]["invoice_number"] == "INV-77"

    bad_xlsx = tmp_path / "bad.xlsx"
    bad_xlsx.write_bytes(b"PK\x03\x04not-a-real-zip")
    with pytest.raises(CorruptedSpreadsheetError):
        parse_spreadsheet_file(bad_xlsx)

    assert escape_spreadsheet_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert escape_spreadsheet_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert escape_spreadsheet_cell("Normal Text") == "Normal Text"


def test_real_xls_biff5_format_parsing(tmp_path: Path):
    """Parse a real binary BIFF5 .xls spreadsheet using xlrd."""
    xls_path = tmp_path / "legacy_ledger.xls"
    xls_path.write_bytes(
        _build_minimal_biff5_xls(
            [
                ["Invoice No", "Vendor", "Total", "Currency"],
                ["XLS-2026-09", "Bengal Surgical", "1250.00", "BDT"],
            ]
        )
    )
    sheets = parse_spreadsheet_file(xls_path)
    assert len(sheets) == 1
    assert sheets[0].rows[0]["invoice_number"] == "XLS-2026-09"
    assert sheets[0].rows[0]["total"] == "1250.00"


def test_csv_encodings_utf8_bom_and_cp1252(tmp_path: Path):
    """CSV parser should handle UTF-8 BOM, CP1252/Latin-1, and tab delimiters."""
    bom_csv = tmp_path / "utf8_bom.csv"
    bom_csv.write_bytes("\ufeffInvoice No,Supplier,Total\nBOM-01,Alpha Care,300.00\n".encode("utf-8"))
    s1 = parse_spreadsheet_file(bom_csv)
    assert s1[0].rows[0]["invoice_number"] == "BOM-01"

    cp_csv = tmp_path / "cp1252.csv"
    cp_csv.write_bytes("Invoice No\tSupplier\tTotal\nCP-02\tCafé Med €\t450.00\n".encode("cp1252"))
    s2 = parse_spreadsheet_file(cp_csv)
    assert len(s2) == 1
    assert s2[0].rows[0]["invoice_number"] == "CP-02"


def test_malformed_csv_raises_corrupted_spreadsheet(tmp_path: Path):
    """Empty, binary, or structurally broken CSV raises CorruptedSpreadsheetError."""
    bad_bin = tmp_path / "binary.csv"
    bad_bin.write_bytes(b"col1,col2\n\x00\x01\x02")
    with pytest.raises(CorruptedSpreadsheetError):
        parse_spreadsheet_file(bad_bin)

    bad_rows = tmp_path / "mismatched.csv"
    bad_rows.write_text("col1,col2\na,b\nx,y,z,w\n", encoding="utf-8")
    with pytest.raises(CorruptedSpreadsheetError):
        parse_spreadsheet_file(bad_rows)


def test_xlsx_zip_bomb_guard(tmp_path: Path):
    bomb_path = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(bomb_path, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", "x" * 100)
        for i in range(6000):
            zf.writestr(f"extra/file_{i}.xml", "y" * 10)

    ok, err = guard_xlsx_zip_bomb(bomb_path)
    assert ok is False
    assert err is not None and "too many entries" in err.lower()
