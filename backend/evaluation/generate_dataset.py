"""Generate a reproducible labeled dataset of invoices, noisy scans, Excel/CSV ledgers, and corrupted files."""
import json
import random
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import pymupdf as fitz
import openpyxl
from faker import Faker
from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

DATASET_DIR = Path(__file__).resolve().parent / "dataset"


def _render_pdf_invoice(out_path: Path, inv: Dict[str, Any]) -> None:
    c = canvas.Canvas(str(out_path), pagesize=LETTER)
    y = 750
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, f"Supplier: {inv['supplier_name']}")
    y -= 24
    c.setFont("Helvetica", 11)
    c.drawString(50, y, f"TAX INVOICE")
    y -= 18
    if inv.get("invoice_number"):
        c.drawString(50, y, f"Invoice No: {inv['invoice_number']}")
        y -= 16
    c.drawString(50, y, f"Invoice Date: {inv['raw_date']}")
    y -= 16
    c.drawString(50, y, f"Customer: {inv['customer_name']}")
    y -= 26
    c.drawString(50, y, "Line Items:")
    y -= 18
    for item in inv["line_items"]:
        c.drawString(
            60,
            y,
            f"{item['description']}  {item['quantity']} x {item['unit_price']}  {item['total']}",
        )
        y -= 16
    y -= 14
    curr = inv["currency_symbol"]
    c.drawString(50, y, f"Subtotal: {curr} {inv['subtotal_str']}")
    y -= 16
    c.drawString(50, y, f"Tax: {curr} {inv['tax_str']}")
    if inv.get("discount_str"):
        y -= 16
        c.drawString(50, y, f"Discount: {curr} {inv['discount_str']}")
    if inv.get("shipping_str"):
        y -= 16
        c.drawString(50, y, f"Shipping: {curr} {inv['shipping_str']}")
    y -= 18
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y, f"Total: {curr} {inv['total_str']}")
    c.save()


def _render_noisy_scan_image(out_path: Path, inv: Dict[str, Any], rotate_deg: float = 0.0, blur: bool = False) -> None:
    img = Image.new("RGB", (1100, 850), color=(248, 248, 245))
    draw = ImageDraw.Draw(img)
    lines = [
        f"Supplier: {inv['supplier_name']}",
        "TAX INVOICE",
        f"Invoice No: {inv['invoice_number']}" if inv.get("invoice_number") else "",
        f"Invoice Date: {inv['raw_date']}",
        f"Customer: {inv['customer_name']}",
        "",
    ]
    for item in inv["line_items"]:
        lines.append(f"{item['description']} {item['quantity']} x {item['unit_price']} {item['total']}")
    lines.extend(
        [
            "",
            f"Subtotal: {inv['currency_symbol']} {inv['subtotal_str']}",
            f"Tax: {inv['currency_symbol']} {inv['tax_str']}",
            f"Total: {inv['currency_symbol']} {inv['total_str']}",
        ]
    )
    y = 50
    for ln in lines:
        if ln:
            draw.text((55, y), ln, fill=(25, 25, 25))
        y += 32
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor=(242, 242, 238))
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))
    img.save(out_path)


def generate_labeled_dataset(output_dir: Path = DATASET_DIR, seed: int = 42) -> List[Dict[str, Any]]:
    random.seed(seed)
    fake = Faker()
    Faker.seed(seed)
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest: List[Dict[str, Any]] = []
    ledger_rows: List[Dict[str, Any]] = []

    def make_invoice(idx: int, force_error: str | None = None, bd_format: bool = False) -> Dict[str, Any]:
        qty1, p1 = random.randint(1, 5), Decimal(random.randint(100, 400))
        qty2, p2 = random.randint(1, 4), Decimal(random.randint(50, 200))
        t1 = (qty1 * p1).quantize(Decimal("0.01"))
        t2 = (qty2 * p2).quantize(Decimal("0.01"))
        subtotal = (t1 + t2).quantize(Decimal("0.01"))
        tax = (subtotal * Decimal("0.10")).quantize(Decimal("0.01"))
        discount = Decimal("20.00") if idx % 3 == 0 else Decimal("0.00")
        shipping = Decimal("30.00") if idx % 4 == 0 else Decimal("0.00")
        total = (subtotal + tax + shipping - discount).quantize(Decimal("0.01"))

        if force_error == "math_mismatch":
            total += Decimal("75.00")

        inv_no = None if force_error == "missing_inv" else f"INV-2026-{1000 + idx}"
        raw_date = "03/04/2026" if force_error == "ambiguous_date" else f"2026-11-{(idx % 28) + 1:02d}"
        iso_date = "2026-04-03" if force_error == "ambiguous_date" else raw_date
        curr_sym = "BDT" if bd_format else "USD"

        return {
            "invoice_number": inv_no,
            "raw_date": raw_date,
            "invoice_date": iso_date,
            "supplier_name": f"{fake.company()} Supplies",
            "customer_name": "Care Guide BD",
            "subtotal": str(subtotal),
            "tax": str(tax),
            "discount": str(discount) if discount else None,
            "shipping": str(shipping) if shipping else None,
            "total": str(total),
            "currency": "BDT" if bd_format else "USD",
            "currency_symbol": curr_sym,
            "subtotal_str": f"{subtotal:,.2f}",
            "tax_str": f"{tax:,.2f}",
            "discount_str": f"{discount:,.2f}" if discount else None,
            "shipping_str": f"{shipping:,.2f}" if shipping else None,
            "total_str": f"{total:,.2f}",
            "line_items": [
                {"description": "Medical Gloves Box", "quantity": str(qty1), "unit_price": f"{p1:.2f}", "total": f"{t1:.2f}"},
                {"description": "Sanitizer Pack", "quantity": str(qty2), "unit_price": f"{p2:.2f}", "total": f"{t2:.2f}"},
            ],
            "expected_needs_review": force_error is not None,
        }

    # 12 clean digital PDFs (including BD format & discounts)
    for i in range(1, 13):
        inv = make_invoice(i, bd_format=(i % 2 == 0))
        fname = f"digital_clean_{i:02d}.pdf"
        _render_pdf_invoice(output_dir / fname, inv)
        manifest.append({"filename": fname, "category": "digital_pdf", "expected_status": "completed", "ground_truth": inv})
        if i <= 6:
            ledger_rows.append(inv)

    # 8 noisy/rotated/blurred scanned images (PNG/JPG)
    for i in range(13, 21):
        inv = make_invoice(i)
        ext = "png" if i % 2 == 0 else "jpg"
        fname = f"scanned_noisy_{i:02d}.{ext}"
        _render_noisy_scan_image(
            output_dir / fname,
            inv,
            rotate_deg=2.5 if i % 2 == 0 else -2.0,
            blur=(i % 3 == 0),
        )
        manifest.append({"filename": fname, "category": "scanned_image", "expected_status": "completed", "ground_truth": inv})

    # 6 validation edge cases (math mismatch, missing inv #, ambiguous date, duplicate)
    edge_errors = ["math_mismatch", "math_mismatch", "missing_inv", "ambiguous_date", "duplicate", "duplicate"]
    for idx, err_kind in enumerate(edge_errors, start=21):
        if err_kind == "duplicate":
            inv = dict(manifest[0]["ground_truth"])
            inv["expected_needs_review"] = True
        else:
            inv = make_invoice(idx, force_error=err_kind)
        fname = f"edge_{err_kind}_{idx:02d}.pdf"
        _render_pdf_invoice(output_dir / fname, inv)
        manifest.append({"filename": fname, "category": f"edge_{err_kind}", "expected_status": "needs_review", "ground_truth": inv})

    # 3 spreadsheets (XLSX + CSV) for PDF-to-Excel cross-verification (including 1 intentional mismatch)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "InvoiceLedger"
    ws.append(["Inv #", "Vendor", "Date", "Grand Total", "Currency"])
    for idx, r in enumerate(ledger_rows):
        tot = r["total"] if idx != 0 else str(Decimal(r["total"]) + Decimal("100.00"))  # 1 planted mismatch
        ws.append([r["invoice_number"], r["supplier_name"], r["invoice_date"], tot, r["currency"]])
    wb.save(output_dir / "ledger_master.xlsx")
    manifest.append({"filename": "ledger_master.xlsx", "category": "spreadsheet", "expected_status": "completed", "ground_truth": None})

    # 3 corrupted files (corrupt PDF, corrupt JPEG, 0-byte PDF)
    (output_dir / "corrupt_header.pdf").write_bytes(b"%PDF-1.4\n%%%CORRUPT_BINARY_STREAM")
    (output_dir / "corrupt_image.jpg").write_bytes(b"\xff\xd8\xff\xe0INVALID_JPEG")
    (output_dir / "empty_file.pdf").write_bytes(b"")
    for bad in ("corrupt_header.pdf", "corrupt_image.jpg", "empty_file.pdf"):
        manifest.append({"filename": bad, "category": "corrupted", "expected_status": "failed", "ground_truth": None})

    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def generate_1000_page_pdf(out_path: Path, num_pages: int = 1000) -> Path:
    """Create a 1,000-page synthetic multi-invoice PDF (250 4-page or 500 2-page invoices) for scale testing."""
    doc = fitz.open()
    for p in range(1, num_pages + 1):
        page = doc.new_page()
        inv_idx = (p - 1) // 2 + 1
        page_in_inv = 1 if (p % 2 == 1) else 2
        if page_in_inv == 1:
            txt = (
                f"Page 1 of 2\n"
                f"Supplier: ScaleMed Corp\n"
                f"Invoice No: SCALE-{inv_idx:04d}\n"
                f"Invoice Date: 2026-11-25\n"
                f"Customer: Care Guide BD\n"
                f"Surgical Kit 2 x 250.00 500.00\n"
            )
        else:
            txt = (
                f"Page 2 of 2 (Continued)\n"
                f"Subtotal: 500.00\n"
                f"Tax: 50.00\n"
                f"Total: 550.00 USD\n"
            )
        page.insert_text((72, 72), txt)
    doc.save(out_path)
    doc.close()
    return out_path


if __name__ == "__main__":
    items = generate_labeled_dataset()
    print(f"Generated {len(items)} labeled evaluation artifacts in {DATASET_DIR}")
