from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class LineItemSchema(BaseModel):
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    total: Optional[Decimal] = None
    source_evidence: Optional[str] = None


class ExtractedInvoicePayload(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    date_ambiguous: bool = False
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[Decimal] = None
    tax: Optional[Decimal] = None
    discount: Optional[Decimal] = None
    shipping: Optional[Decimal] = None
    rounding: Optional[Decimal] = None
    total: Optional[Decimal] = None
    currency: Optional[str] = None
    line_items: List[LineItemSchema] = Field(default_factory=list)
    confidence_scores: Dict[str, float] = Field(default_factory=dict)
    source_evidence: Dict[str, Optional[str]] = Field(default_factory=dict)


class ValidationIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    rule_code: str
    severity: str
    field_name: Optional[str]
    message: str
    resolved: bool
    created_at: datetime


class ExtractedRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    segment_index: int
    page_start: int
    page_end: int
    invoice_number: Optional[str]
    invoice_date: Optional[str]
    date_ambiguous: bool
    supplier_name: Optional[str]
    customer_name: Optional[str]
    subtotal: Optional[Decimal]
    tax: Optional[Decimal]
    discount: Optional[Decimal]
    shipping: Optional[Decimal]
    rounding: Optional[Decimal]
    total: Optional[Decimal]
    currency: Optional[str]
    line_items_json: List[Dict[str, Any]]
    confidence_scores_json: Dict[str, Any]
    source_evidence_json: Dict[str, Any]
    grounding_flags_json: List[str]
    is_duplicate: bool
    duplicate_of_record_id: Optional[str]
    is_verified: bool
    needs_review: bool
    validation_issues: List[ValidationIssueOut] = Field(default_factory=list)


class DocumentPageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    extraction_method: str
    raw_text: str
    ocr_confidence: Optional[float]
    status: str
    error_message: Optional[str]


class ProcessingHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_type: str
    actor: str
    details_json: Dict[str, Any]
    created_at: datetime


class DocumentSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    batch_id: Optional[str]
    original_filename: str
    file_type: str
    file_size_bytes: int
    page_count: int
    processed_pages: int
    status: str
    error_code: Optional[str]
    error_message: Optional[str]
    created_at: datetime
    updated_at: datetime


class DocumentDetailOut(DocumentSummaryOut):
    pages: List[DocumentPageOut] = Field(default_factory=list)
    records: List[ExtractedRecordOut] = Field(default_factory=list)
    history: List[ProcessingHistoryOut] = Field(default_factory=list)
    spreadsheet_rows_json: Optional[List[Dict[str, Any]]] = None


class ManualCorrectionRequest(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[Decimal] = None
    tax: Optional[Decimal] = None
    discount: Optional[Decimal] = None
    shipping: Optional[Decimal] = None
    rounding: Optional[Decimal] = None
    total: Optional[Decimal] = None
    currency: Optional[str] = None
    line_items: Optional[List[LineItemSchema]] = None
    actor: str = "reviewer"
    mark_verified: bool = False


class CrossVerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_document_id: str
    target_document_id: Optional[str]
    source_record_id: Optional[str]
    target_record_id: Optional[str]
    match_type: str
    match_score: float
    status: str
    discrepancies_json: List[Dict[str, Any]]
    created_at: datetime


class SearchResultItem(BaseModel):
    document_id: str
    record_id: Optional[str]
    original_filename: str
    file_type: str
    status: str
    invoice_number: Optional[str]
    invoice_date: Optional[str]
    supplier_name: Optional[str]
    customer_name: Optional[str]
    total: Optional[Decimal]
    currency: Optional[str]
    needs_review: bool
    score: float
    snippet: str
