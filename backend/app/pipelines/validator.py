from dataclasses import dataclass
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, ExtractedRecord, ValidationIssue
from app.pipelines.normalization import (
    normalize_invoice_number,
    normalize_supplier_name,
    parse_decimal_amount,
)

TOLERANCE = Decimal("0.02")
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total", "currency")


@dataclass
class IssueDraft:
    rule_code: str
    severity: str  # error | warning
    field_name: Optional[str]
    message: str


def build_dedupe_key(supplier_name: Optional[str], invoice_number: Optional[str]) -> Optional[str]:
    sup_norm = normalize_supplier_name(supplier_name)
    inv_norm = normalize_invoice_number(invoice_number)
    if sup_norm and inv_norm:
        return f"{sup_norm}::{inv_norm}"
    return None


def validate_record(db: Session, record: ExtractedRecord) -> List[ValidationIssue]:
    """
    Run deterministic validation rules on an ExtractedRecord using Decimal arithmetic,
    update duplicate/needs_review flags, and persist ValidationIssue rows.
    """
    drafts: List[IssueDraft] = []

    # 1. Grounding failures from LLM verifier
    for flag in record.grounding_flags_json or []:
        field = flag.split(":", 1)[1] if ":" in flag else None
        drafts.append(
            IssueDraft(
                rule_code="GROUNDING_FAILED",
                severity="error",
                field_name=field,
                message=f"Extracted value failed source-evidence grounding check ({flag}) and was nulled.",
            )
        )

    # 2. Missing required fields
    for field in REQUIRED_FIELDS:
        val = getattr(record, field)
        if val is None or (isinstance(val, str) and not val.strip()):
            drafts.append(
                IssueDraft(
                    rule_code="MISSING_REQUIRED_FIELD",
                    severity="error",
                    field_name=field,
                    message=f"Required field '{field}' is missing or ungrounded.",
                )
            )

    # 3. Ambiguous date flag (e.g. 03/04/2026)
    if record.date_ambiguous:
        drafts.append(
            IssueDraft(
                rule_code="AMBIGUOUS_DATE",
                severity="warning",
                field_name="invoice_date",
                message=f"Invoice date '{record.invoice_date}' is ambiguous (DD/MM vs MM/DD); verify format.",
            )
        )

    # 4. Negative or invalid numeric values
    for num_field in ("subtotal", "tax", "discount", "shipping", "total"):
        val = getattr(record, num_field)
        if val is not None and Decimal(val) < Decimal("0.00"):
            drafts.append(
                IssueDraft(
                    rule_code="NEGATIVE_AMOUNT",
                    severity="error",
                    field_name=num_field,
                    message=f"Field '{num_field}' has unexpected negative value ({val}).",
                )
            )

    # 5. Line-item arithmetic checks
    line_sum = Decimal("0.00")
    has_line_totals = False
    for idx, item in enumerate(record.line_items_json or []):
        qty = parse_decimal_amount(item.get("quantity"))
        unit_p = parse_decimal_amount(item.get("unit_price"))
        line_tot = parse_decimal_amount(item.get("total"))

        if qty is not None and qty < Decimal("0"):
            drafts.append(
                IssueDraft(
                    rule_code="INVALID_LINE_ITEM_NUMERIC",
                    severity="error",
                    field_name=f"line_items[{idx}].quantity",
                    message=f"Line item {idx + 1} has negative quantity ({qty}).",
                )
            )
        if unit_p is not None and unit_p < Decimal("0"):
            drafts.append(
                IssueDraft(
                    rule_code="INVALID_LINE_ITEM_NUMERIC",
                    severity="error",
                    field_name=f"line_items[{idx}].unit_price",
                    message=f"Line item {idx + 1} has negative unit price ({unit_p}).",
                )
            )
        if qty is not None and unit_p is not None and line_tot is not None:
            expected_line = (qty * unit_p).quantize(Decimal("0.01"))
            if abs(expected_line - line_tot) > TOLERANCE:
                drafts.append(
                    IssueDraft(
                        rule_code="LINE_ITEM_ARITHMETIC_MISMATCH",
                        severity="error",
                        field_name=f"line_items[{idx}].total",
                        message=f"Line item {idx + 1}: {qty} x {unit_p} = {expected_line}, extracted {line_tot}.",
                    )
                )
        if line_tot is not None:
            line_sum += line_tot
            has_line_totals = True

    # 6. Subtotal vs sum(line_items)
    if has_line_totals and record.subtotal is not None:
        sub_dec = Decimal(record.subtotal)
        if abs(line_sum - sub_dec) > TOLERANCE:
            drafts.append(
                IssueDraft(
                    rule_code="SUBTOTAL_LINE_ITEMS_MISMATCH",
                    severity="error",
                    field_name="subtotal",
                    message=f"Sum of line items ({line_sum}) does not match subtotal ({sub_dec}).",
                )
            )

    # 7. Total vs (subtotal + tax + shipping - discount + rounding)
    if record.subtotal is not None and record.total is not None:
        sub_dec = Decimal(record.subtotal)
        tax_dec = Decimal(record.tax) if record.tax is not None else Decimal("0.00")
        disc_dec = Decimal(record.discount) if record.discount is not None else Decimal("0.00")
        ship_dec = Decimal(record.shipping) if record.shipping is not None else Decimal("0.00")
        round_dec = Decimal(record.rounding) if record.rounding is not None else Decimal("0.00")
        tot_dec = Decimal(record.total)

        expected_total = (sub_dec + tax_dec + ship_dec - disc_dec + round_dec).quantize(Decimal("0.01"))
        if abs(expected_total - tot_dec) > TOLERANCE:
            drafts.append(
                IssueDraft(
                    rule_code="TOTAL_ARITHMETIC_MISMATCH",
                    severity="error",
                    field_name="total",
                    message=(
                        f"Subtotal ({sub_dec}) + Tax ({tax_dec}) + Shipping ({ship_dec}) "
                        f"- Discount ({disc_dec}) + Rounding ({round_dec}) = {expected_total}, "
                        f"but total is {tot_dec}."
                    ),
                )
            )

    # 8. Duplicate invoice detection (business key or identical file hash across another doc)
    record.supplier_normalized = normalize_supplier_name(record.supplier_name)
    record.dedupe_key = build_dedupe_key(record.supplier_name, record.invoice_number)
    record.is_duplicate = False
    record.duplicate_of_record_id = None

    if record.dedupe_key:
        existing = db.execute(
            select(ExtractedRecord)
            .where(
                ExtractedRecord.dedupe_key == record.dedupe_key,
                ExtractedRecord.id != record.id,
            )
            .order_by(ExtractedRecord.created_at.asc())
        ).scalars().first()
        if existing:
            record.is_duplicate = True
            record.duplicate_of_record_id = existing.id
            drafts.append(
                IssueDraft(
                    rule_code="DUPLICATE_INVOICE",
                    severity="error",
                    field_name="invoice_number",
                    message=f"Duplicate invoice detected: matches record {existing.id} (document {existing.document_id}).",
                )
            )
    else:
        doc = db.get(Document, record.document_id)
        if doc:
            other_doc = db.execute(
                select(Document)
                .where(Document.file_hash == doc.file_hash, Document.id != doc.id)
                .order_by(Document.created_at.asc())
            ).scalars().first()
            if other_doc:
                record.is_duplicate = True
                drafts.append(
                    IssueDraft(
                        rule_code="DUPLICATE_FILE_HASH",
                        severity="warning",
                        field_name=None,
                        message=f"File content SHA-256 matches previously uploaded document {other_doc.id} ({other_doc.original_filename}).",
                    )
                )

    # Clear old unresolved issues on re-validation and persist current issues
    for old_issue in list(record.validation_issues):
        db.delete(old_issue)
    db.flush()

    created_issues: List[ValidationIssue] = []
    for d in drafts:
        issue = ValidationIssue(
            record_id=record.id,
            document_id=record.document_id,
            rule_code=d.rule_code,
            severity=d.severity,
            field_name=d.field_name,
            message=d.message,
            resolved=False,
        )
        db.add(issue)
        created_issues.append(issue)

    record.needs_review = len(created_issues) > 0
    if record.needs_review:
        record.is_verified = False

    db.flush()
    return created_issues
