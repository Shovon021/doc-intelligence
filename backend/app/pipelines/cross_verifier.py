from decimal import Decimal
from typing import Any, Dict, List, Optional

from rapidfuzz import fuzz
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.db.models import CrossVerificationResult, Document, ExtractedRecord
from app.pipelines.normalization import (
    normalize_invoice_number,
    normalize_supplier_name,
    parse_decimal_amount,
)

AMOUNT_TOLERANCE = Decimal("0.02")


def _compare_fields(
    source_vals: Dict[str, Any],
    target_vals: Dict[str, Any],
) -> List[Dict[str, Any]]:
    discrepancies: List[Dict[str, Any]] = []

    for amt_field in ("subtotal", "tax", "total"):
        s_amt = parse_decimal_amount(source_vals.get(amt_field))
        t_amt = parse_decimal_amount(target_vals.get(amt_field))
        if s_amt is not None and t_amt is not None and abs(s_amt - t_amt) > AMOUNT_TOLERANCE:
            discrepancies.append(
                {
                    "field": amt_field,
                    "source_value": str(s_amt),
                    "target_value": str(t_amt),
                    "difference": str((s_amt - t_amt).quantize(Decimal("0.01"))),
                }
            )

    for str_field in ("invoice_date", "currency"):
        s_str = source_vals.get(str_field)
        t_str = target_vals.get(str_field)
        if s_str and t_str and str(s_str).strip().upper() != str(t_str).strip().upper():
            discrepancies.append(
                {
                    "field": str_field,
                    "source_value": str(s_str),
                    "target_value": str(t_str),
                }
            )

    return discrepancies


def run_cross_verification(
    db: Session,
    document_ids: Optional[List[str]] = None,
) -> List[CrossVerificationResult]:
    """
    Execute both PDF-to-PDF and PDF-to-Excel/CSV cross-verification using
    normalized invoice numbers and rapidfuzz supplier matching.
    """
    if document_ids:
        db.execute(
            delete(CrossVerificationResult).where(
                or_(
                    CrossVerificationResult.source_document_id.in_(document_ids),
                    CrossVerificationResult.target_document_id.in_(document_ids),
                )
            )
        )
    else:
        db.execute(delete(CrossVerificationResult))
    db.flush()

    doc_stmt = select(Document).where(Document.status.in_(["completed", "needs_review"]))
    all_docs = db.execute(doc_stmt).scalars().all()
    doc_by_id = {d.id: d for d in all_docs}

    pdf_like_types = {"pdf", "jpg", "jpeg", "png", "tif", "tiff", "webp"}
    sheet_types = {"xlsx", "xls", "csv"}

    records_stmt = select(ExtractedRecord)
    all_records = db.execute(records_stmt).scalars().all()

    pdf_records = [
        r for r in all_records
        if (d := doc_by_id.get(r.document_id)) and d.file_type in pdf_like_types
    ]
    sheet_docs = [d for d in all_docs if d.file_type in sheet_types and d.spreadsheet_rows_json]

    results: List[CrossVerificationResult] = []
    target_source_records = (
        [r for r in pdf_records if r.document_id in set(document_ids)]
        if document_ids
        else pdf_records
    )

    # 1. PDF <-> PDF cross-verification (pair records across distinct documents by invoice_number)
    seen_pairs = set()
    for src in target_source_records:
        src_inv = normalize_invoice_number(src.invoice_number)
        if not src_inv:
            continue
        src_sup = normalize_supplier_name(src.supplier_name)

        for tgt in pdf_records:
            if tgt.document_id == src.document_id:
                continue
            pair_key = tuple(sorted([src.id, tgt.id]))
            if pair_key in seen_pairs:
                continue

            tgt_inv = normalize_invoice_number(tgt.invoice_number)
            if tgt_inv != src_inv:
                continue

            tgt_sup = normalize_supplier_name(tgt.supplier_name)
            sup_score = fuzz.token_sort_ratio(src_sup, tgt_sup) if (src_sup and tgt_sup) else 80.0
            if sup_score < 70.0:
                continue

            seen_pairs.add(pair_key)
            discrepancies = _compare_fields(
                {
                    "subtotal": src.subtotal,
                    "tax": src.tax,
                    "total": src.total,
                    "invoice_date": src.invoice_date,
                    "currency": src.currency,
                },
                {
                    "subtotal": tgt.subtotal,
                    "tax": tgt.tax,
                    "total": tgt.total,
                    "invoice_date": tgt.invoice_date,
                    "currency": tgt.currency,
                },
            )
            res = CrossVerificationResult(
                source_document_id=src.document_id,
                target_document_id=tgt.document_id,
                source_record_id=src.id,
                target_record_id=tgt.id,
                match_type="pdf_pdf",
                match_score=round(float(sup_score), 2),
                status="mismatch" if discrepancies else "matched",
                discrepancies_json=discrepancies,
            )
            db.add(res)
            results.append(res)

    # 2. PDF <-> Excel/CSV cross-verification
    if sheet_docs:
        for src in target_source_records:
            src_inv = normalize_invoice_number(src.invoice_number)
            src_sup = normalize_supplier_name(src.supplier_name)
            if not src_inv and not src_sup:
                continue

            best_match: Optional[tuple[Document, Dict[str, Any], float]] = None
            for sdoc in sheet_docs:
                for row in sdoc.spreadsheet_rows_json or []:
                    row_inv = row.get("invoice_number_norm") or ""
                    row_sup = row.get("supplier_norm") or ""
                    if src_inv and row_inv == src_inv:
                        sup_score = fuzz.token_sort_ratio(src_sup, row_sup) if (src_sup and row_sup) else 85.0
                        score = 60.0 + 0.4 * sup_score
                        if best_match is None or score > best_match[2]:
                            best_match = (sdoc, row, score)

            if best_match is not None:
                sdoc, row, score = best_match
                discrepancies = _compare_fields(
                    {
                        "subtotal": src.subtotal,
                        "tax": src.tax,
                        "total": src.total,
                        "invoice_date": src.invoice_date,
                        "currency": src.currency,
                    },
                    row,
                )
                if discrepancies:
                    discrepancies.append({"sheet": row.get("sheet_name"), "row_number": row.get("row_number")})
                res = CrossVerificationResult(
                    source_document_id=src.document_id,
                    target_document_id=sdoc.id,
                    source_record_id=src.id,
                    target_record_id=None,
                    match_type="pdf_excel",
                    match_score=round(float(score), 2),
                    status="mismatch" if discrepancies else "matched",
                    discrepancies_json=discrepancies,
                )
                db.add(res)
                results.append(res)
            else:
                res = CrossVerificationResult(
                    source_document_id=src.document_id,
                    target_document_id=None,
                    source_record_id=src.id,
                    target_record_id=None,
                    match_type="pdf_excel",
                    match_score=0.0,
                    status="missing_counterpart",
                    discrepancies_json=[
                        {
                            "field": "invoice_number",
                            "source_value": src.invoice_number,
                            "target_value": None,
                            "note": "No matching invoice row found in uploaded Excel/CSV ledgers.",
                        }
                    ],
                )
                db.add(res)
                results.append(res)

    db.flush()
    return results
