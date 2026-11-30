import logging
from decimal import Decimal
from pathlib import Path
from typing import List

from sqlalchemy import func, select

from app.ai.embeddings import embed_text
from app.ai.extractor import extract_invoice_with_cache
from app.core.config import get_settings
from app.db.database import db_session, is_postgres
from app.db.models import (
    Batch,
    Document,
    DocumentEmbedding,
    DocumentPage,
    ExtractedRecord,
    ProcessingHistory,
)
from app.pipelines.cross_verifier import run_cross_verification
from app.pipelines.normalization import normalize_supplier_name, parse_decimal_amount
from app.pipelines.ocr import CorruptedImageError, extract_image_file
from app.pipelines.pdf_parser import (
    CorruptedPdfError,
    EncryptedPdfError,
    ParsedPdfPage,
    inspect_pdf_metadata,
    segment_pages_into_invoices,
    stream_pdf_pages,
)
from app.pipelines.spreadsheet_parser import CorruptedSpreadsheetError, parse_spreadsheet_file
from app.pipelines.validator import validate_record

logger = logging.getLogger(__name__)


def _tsv_value(text_val: str):
    if is_postgres():
        return func.to_tsvector("simple", text_val[:50000])
    return text_val[:50000].lower()


def _record_summary_for_embedding(rec: ExtractedRecord, filename: str) -> str:
    parts = [
        f"File: {filename}",
        f"Invoice Number: {rec.invoice_number or 'unknown'}",
        f"Date: {rec.invoice_date or 'unknown'}",
        f"Supplier: {rec.supplier_name or 'unknown'}",
        f"Customer: {rec.customer_name or 'unknown'}",
        f"Total: {rec.total or 'unknown'} {rec.currency or ''}",
    ]
    for item in (rec.line_items_json or [])[:15]:
        desc = item.get("description")
        if desc:
            parts.append(f"Item: {desc} ({item.get('total') or ''})")
    return " | ".join(parts)


def _refresh_batch_status(db, batch_id: str | None) -> None:
    if not batch_id:
        return
    batch = db.get(Batch, batch_id)
    if not batch:
        return
    docs = db.execute(select(Document).where(Document.batch_id == batch_id)).scalars().all()
    if not docs:
        return
    statuses = {d.status for d in docs}
    if statuses & {"queued", "processing"}:
        batch.status = "processing"
    elif statuses == {"failed"}:
        batch.status = "failed"
    elif "needs_review" in statuses or "failed" in statuses:
        batch.status = "completed_with_warnings"
    else:
        batch.status = "completed"


def process_document_pipeline(
    document_id: str,
    llm_override: dict | None = None,
) -> str:
    """
    Process a queued/failed document end-to-end with page-level DB checkpoints.
    Supports resume from last completed page for large (~1,000-page) PDFs.
    """
    settings = get_settings()
    with db_session() as db:
        doc = db.get(Document, document_id)
        if not doc:
            logger.warning("Document %s not found for processing", document_id)
            return "not_found"

        doc.status = "processing"
        doc.error_code = None
        doc.error_message = None
        db.add(
            ProcessingHistory(
                document_id=doc.id,
                event_type="processing_started",
                actor="worker",
                details_json={"file_type": doc.file_type, "filename": doc.original_filename},
            )
        )
        db.commit()

        file_path = Path(doc.storage_path)
        if not file_path.exists():
            doc.status = "failed"
            doc.error_code = "FILE_MISSING"
            doc.error_message = "Stored file is missing on disk."
            _refresh_batch_status(db, doc.batch_id)
            return "failed"

        try:
            parsed_pages: List[ParsedPdfPage] = []
            ftype = doc.file_type.lower()

            if ftype == "pdf":
                total_pages = inspect_pdf_metadata(file_path)
                doc.page_count = total_pages
                db.flush()

                existing_pages = {
                    p.page_number: p
                    for p in db.execute(
                        select(DocumentPage).where(DocumentPage.document_id == doc.id)
                    ).scalars().all()
                }
                completed_nums = {num for num, p in existing_pages.items() if p.status == "completed"}
                start_page = 1
                while start_page <= total_pages and start_page in completed_nums:
                    p = existing_pages[start_page]
                    parsed_pages.append(
                        ParsedPdfPage(
                            page_number=p.page_number,
                            extraction_method=p.extraction_method,
                            raw_text=p.raw_text,
                            ocr_confidence=p.ocr_confidence,
                            status=p.status,
                            error_message=p.error_message,
                        )
                    )
                    start_page += 1

                for idx, page_res in enumerate(stream_pdf_pages(file_path, start_page=start_page), start=1):
                    parsed_pages.append(page_res)
                    page_row = existing_pages.get(page_res.page_number)
                    if page_row is None:
                        page_row = DocumentPage(
                            document_id=doc.id,
                            page_number=page_res.page_number,
                        )
                        db.add(page_row)
                    page_row.extraction_method = page_res.extraction_method
                    page_row.raw_text = page_res.raw_text
                    page_row.ocr_confidence = page_res.ocr_confidence
                    page_row.status = page_res.status
                    page_row.error_message = page_res.error_message
                    page_row.search_tsv = _tsv_value(page_res.raw_text)

                    doc.processed_pages = len(parsed_pages)
                    # Checkpoint every N pages so 1,000-page PDFs resume cleanly without excessive commits
                    if idx % settings.PDF_CHUNK_SIZE == 0:
                        db.commit()

                db.commit()
                segments = segment_pages_into_invoices(parsed_pages)

            elif ftype in {"jpg", "jpeg", "png", "tif", "tiff", "webp"}:
                ocr_results = extract_image_file(file_path)
                doc.page_count = len(ocr_results)
                doc.processed_pages = len(ocr_results)
                for res in ocr_results:
                    page_row = db.execute(
                        select(DocumentPage).where(
                            DocumentPage.document_id == doc.id,
                            DocumentPage.page_number == res.page_number,
                        )
                    ).scalars().first()
                    if page_row is None:
                        page_row = DocumentPage(document_id=doc.id, page_number=res.page_number)
                        db.add(page_row)
                    page_row.extraction_method = "ocr"
                    page_row.raw_text = res.text
                    page_row.ocr_confidence = res.confidence
                    page_row.status = "completed"
                    page_row.search_tsv = _tsv_value(res.text)
                    parsed_pages.append(
                        ParsedPdfPage(
                            page_number=res.page_number,
                            extraction_method="ocr",
                            raw_text=res.text,
                            ocr_confidence=res.confidence,
                            status="completed",
                        )
                    )
                db.flush()
                segments = segment_pages_into_invoices(parsed_pages)

            elif ftype in {"xlsx", "xls", "csv"}:
                sheets = parse_spreadsheet_file(file_path)
                doc.page_count = len(sheets)
                doc.processed_pages = len(sheets)
                all_rows = []
                for s in sheets:
                    all_rows.extend(s.rows)
                    page_row = db.execute(
                        select(DocumentPage).where(
                            DocumentPage.document_id == doc.id,
                            DocumentPage.page_number == s.sheet_index,
                        )
                    ).scalars().first()
                    if page_row is None:
                        page_row = DocumentPage(document_id=doc.id, page_number=s.sheet_index)
                        db.add(page_row)
                    page_row.extraction_method = "spreadsheet"
                    page_row.raw_text = s.raw_text
                    page_row.ocr_confidence = 1.0
                    page_row.status = "completed"
                    page_row.search_tsv = _tsv_value(s.raw_text)
                doc.spreadsheet_rows_json = all_rows
                db.flush()
                segments = []  # Spreadsheets serve as structured ledger data + searchable sheets

            else:
                raise CorruptedPdfError(f"Unsupported file type: {ftype}")

            # Extract & validate each invoice segment (PDFs / images)
            any_needs_review = False
            any_page_failed = any(p.status == "failed" for p in parsed_pages)

            # Clear stale embeddings for this doc before regenerating, and release DB lock before LLM/embedding I/O
            for old_emb in list(doc.embeddings):
                db.delete(old_emb)
            db.commit()

            for seg in segments:
                payload, grounding_flags, raw_llm_json, cache_hit = extract_invoice_with_cache(
                    db, seg.text, llm_override=llm_override
                )

                rec = db.execute(
                    select(ExtractedRecord).where(
                        ExtractedRecord.document_id == doc.id,
                        ExtractedRecord.segment_index == seg.segment_index,
                    )
                ).scalars().first()
                if rec is None:
                    rec = ExtractedRecord(document_id=doc.id, segment_index=seg.segment_index)
                    db.add(rec)

                rec.page_start = seg.page_start
                rec.page_end = seg.page_end
                rec.invoice_number = payload.invoice_number
                rec.invoice_date = payload.invoice_date
                rec.date_ambiguous = payload.date_ambiguous
                rec.supplier_name = payload.supplier_name
                rec.supplier_normalized = normalize_supplier_name(payload.supplier_name)
                rec.customer_name = payload.customer_name
                rec.subtotal = payload.subtotal
                rec.tax = payload.tax
                rec.discount = payload.discount
                rec.shipping = payload.shipping
                rec.rounding = payload.rounding
                rec.total = payload.total
                rec.currency = payload.currency
                rec.line_items_json = [item.model_dump(mode="json") for item in payload.line_items]
                rec.confidence_scores_json = payload.confidence_scores
                rec.source_evidence_json = payload.source_evidence
                rec.grounding_flags_json = grounding_flags
                rec.raw_llm_json = raw_llm_json
                db.flush()

                issues = validate_record(db, rec)
                if issues:
                    any_needs_review = True

                summary_text = _record_summary_for_embedding(rec, doc.original_filename)
                vec = embed_text(summary_text, is_query=False)
                db.add(
                    DocumentEmbedding(
                        document_id=doc.id,
                        record_id=rec.id,
                        chunk_text=summary_text,
                        embedding=vec,
                    )
                )
                db.add(
                    ProcessingHistory(
                        document_id=doc.id,
                        record_id=rec.id,
                        event_type="extracted_and_validated",
                        actor="worker",
                        details_json={
                            "segment_index": seg.segment_index,
                            "pages": f"{seg.page_start}-{seg.page_end}",
                            "llm_cache_hit": cache_hit,
                            "grounding_flags": grounding_flags,
                            "validation_issue_count": len(issues),
                        },
                    )
                )

            # For spreadsheets, store one summary embedding per sheet for semantic search
            if ftype in {"xlsx", "xls", "csv"}:
                pages_for_emb = db.execute(select(DocumentPage).where(DocumentPage.document_id == doc.id)).scalars().all()
                db.commit()
                for p in pages_for_emb:
                    if p.raw_text.strip():
                        snippet = f"Spreadsheet {doc.original_filename} | {p.raw_text[:2500]}"
                        vec = embed_text(snippet, is_query=False)
                        db.add(
                            DocumentEmbedding(
                                document_id=doc.id,
                                record_id=None,
                                chunk_text=snippet,
                                embedding=vec,
                            )
                        )

            # Also synthesize ExtractedRecord rows if spreadsheet explicitly contains invoice ledger rows?
            # Wait: keeping spreadsheet rows in spreadsheet_rows_json keeps PDF<->Excel reconciliation clean
            # without polluting PDF invoice counts; spreadsheets are searchable via pages + embeddings!

            doc.status = "needs_review" if (any_needs_review or any_page_failed) else "completed"
            db.flush()

            # Run cross-verification against existing documents
            run_cross_verification(db, document_ids=[doc.id] if ftype not in {"xlsx", "xls", "csv"} else None)
            _refresh_batch_status(db, doc.batch_id)
            return doc.status

        except EncryptedPdfError as exc:
            doc.status = "failed"
            doc.error_code = "ENCRYPTED_PDF"
            doc.error_message = str(exc)
        except CorruptedPdfError as exc:
            doc.status = "failed"
            doc.error_code = "CORRUPTED_PDF"
            doc.error_message = str(exc)
        except CorruptedImageError as exc:
            doc.status = "failed"
            doc.error_code = "CORRUPTED_IMAGE"
            doc.error_message = str(exc)
        except CorruptedSpreadsheetError as exc:
            doc.status = "failed"
            doc.error_code = "CORRUPTED_SPREADSHEET"
            doc.error_message = str(exc)
        except Exception as exc:
            logger.exception("Unhandled error processing document %s", document_id)
            doc.status = "failed"
            doc.error_code = "PROCESSING_ERROR"
            doc.error_message = str(exc)[:500]

        db.add(
            ProcessingHistory(
                document_id=doc.id,
                event_type="processing_failed",
                actor="worker",
                details_json={"error_code": doc.error_code, "error_message": doc.error_message},
            )
        )
        _refresh_batch_status(db, doc.batch_id)
        return "failed"
