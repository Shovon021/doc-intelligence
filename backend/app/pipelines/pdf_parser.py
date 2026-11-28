import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, List, Optional

import pymupdf as fitz

from app.pipelines.ocr import CorruptedImageError, run_ocr_on_bytes


class EncryptedPdfError(Exception):
    pass


class CorruptedPdfError(Exception):
    pass


@dataclass
class ParsedPdfPage:
    page_number: int
    extraction_method: str  # digital | ocr
    raw_text: str
    ocr_confidence: Optional[float]
    status: str  # completed | failed
    error_message: Optional[str] = None


@dataclass
class InvoiceSegment:
    segment_index: int
    page_start: int
    page_end: int
    text: str


INVOICE_START_PATTERN = re.compile(
    r"(?im)^.*("
    r"tax\s+invoice|commercial\s+invoice|invoice\s*(no|number|#|:)|"
    r"bill\s*(no|number|#)|page\s+1\s+of\s+\d+|চালান\s*নং|ইনভয়েস"
    r").*$"
)


def inspect_pdf_metadata(file_path: Path) -> int:
    """Validate PDF integrity and encryption status; return total page count."""
    try:
        with fitz.open(file_path) as doc:
            if doc.is_encrypted:
                raise EncryptedPdfError("PDF is password-protected / encrypted")
            if doc.page_count == 0:
                raise CorruptedPdfError("PDF contains zero pages")
            return doc.page_count
    except EncryptedPdfError:
        raise
    except CorruptedPdfError:
        raise
    except Exception as exc:
        raise CorruptedPdfError(f"Corrupted or unreadable PDF: {exc}") from exc


def _is_digital_text_usable(text: str) -> bool:
    cleaned = "".join(ch for ch in text if not ch.isspace())
    if len(cleaned) < 35:
        return False
    replacement_ratio = text.count("\ufffd") / max(len(text), 1)
    return replacement_ratio < 0.05


def stream_pdf_pages(
    file_path: Path,
    start_page: int = 1,
    dpi: int = 200,
    on_page: Optional[Callable[[ParsedPdfPage], None]] = None,
) -> Iterator[ParsedPdfPage]:
    """
    Stream PDF pages one by one from start_page so memory stays bounded even on 1,000-page PDFs.
    Automatically switches between digital text extraction and OCR per page.
    """
    try:
        doc = fitz.open(file_path)
    except Exception as exc:
        raise CorruptedPdfError(f"Failed to open PDF: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise EncryptedPdfError("PDF is password-protected / encrypted")

        total = doc.page_count
        for page_idx in range(max(0, start_page - 1), total):
            page_num = page_idx + 1
            try:
                page = doc.load_page(page_idx)
                digital_text = (page.get_text("text") or "").strip()
                if _is_digital_text_usable(digital_text):
                    parsed = ParsedPdfPage(
                        page_number=page_num,
                        extraction_method="digital",
                        raw_text=digital_text,
                        ocr_confidence=1.0,
                        status="completed",
                    )
                else:
                    pix = page.get_pixmap(dpi=dpi, alpha=False)
                    ocr_res = run_ocr_on_bytes(pix.tobytes("png"), page_number=page_num)
                    parsed = ParsedPdfPage(
                        page_number=page_num,
                        extraction_method="ocr",
                        raw_text=ocr_res.text,
                        ocr_confidence=ocr_res.confidence,
                        status="completed",
                    )
            except CorruptedImageError as exc:
                parsed = ParsedPdfPage(
                    page_number=page_num,
                    extraction_method="ocr",
                    raw_text="",
                    ocr_confidence=0.0,
                    status="failed",
                    error_message=str(exc),
                )
            except Exception as exc:
                parsed = ParsedPdfPage(
                    page_number=page_num,
                    extraction_method="digital",
                    raw_text="",
                    ocr_confidence=0.0,
                    status="failed",
                    error_message=f"Page processing failed: {exc}",
                )

            if on_page:
                on_page(parsed)
            yield parsed
    finally:
        doc.close()


def _extract_invoice_no_hint(text: str) -> Optional[str]:
    m = re.search(r"(?im)(?:invoice|inv|bill|চালান)\s*(?:no\.?|number|#|:)\s*([A-Za-z0-9\-/]{3,30})", text)
    return m.group(1).strip().upper() if m else None


def segment_pages_into_invoices(pages: List[ParsedPdfPage]) -> List[InvoiceSegment]:
    """
    Detect invoice boundaries across multi-page PDFs (including 1,000-page batches)
    using header markers ('Page 1 of', 'Invoice No', 'Tax Invoice') and invoice-number transitions.
    """
    completed_pages = [p for p in pages if p.raw_text.strip()]
    if not completed_pages:
        return []

    segments: List[InvoiceSegment] = []
    current_pages: List[ParsedPdfPage] = []
    current_inv_hint: Optional[str] = None

    for page in completed_pages:
        top_lines = "\n".join(page.raw_text.splitlines()[:12])
        has_page1_marker = bool(re.search(r"(?im)\bpage\s+1\s*(of|/)\s*\d+\b", page.raw_text))
        has_header_marker = bool(INVOICE_START_PATTERN.search(top_lines))
        inv_hint = _extract_invoice_no_hint(top_lines)

        is_new_segment = False
        if current_pages:
            if has_page1_marker:
                is_new_segment = True
            elif inv_hint and current_inv_hint and inv_hint != current_inv_hint:
                is_new_segment = True
            elif has_header_marker and not inv_hint and len(current_pages) >= 1:
                # Avoid splitting if previous page lacked any total/footer and current has 'continued'
                if not re.search(r"(?i)\bcontinued\b|page\s+[2-9]", top_lines):
                    is_new_segment = True

        if is_new_segment:
            segments.append(
                InvoiceSegment(
                    segment_index=len(segments),
                    page_start=current_pages[0].page_number,
                    page_end=current_pages[-1].page_number,
                    text="\n\n--- PAGE BREAK ---\n\n".join(
                        f"[Page {p.page_number}]\n{p.raw_text}" for p in current_pages
                    ),
                )
            )
            current_pages = [page]
            current_inv_hint = inv_hint
        else:
            current_pages.append(page)
            if not current_inv_hint and inv_hint:
                current_inv_hint = inv_hint

    if current_pages:
        segments.append(
            InvoiceSegment(
                segment_index=len(segments),
                page_start=current_pages[0].page_number,
                page_end=current_pages[-1].page_number,
                text="\n\n--- PAGE BREAK ---\n\n".join(
                    f"[Page {p.page_number}]\n{p.raw_text}" for p in current_pages
                ),
            )
        )

    return segments
