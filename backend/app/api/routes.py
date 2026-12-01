import csv
import hashlib
import io
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, StreamingResponse
from pgvector.sqlalchemy import Vector
from sqlalchemy import cast, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from pydantic import BaseModel

from app.ai.embeddings import cosine_similarity, embed_text
from app.ai.extractor import detect_provider_from_key, verify_llm_credentials
from app.core.config import get_settings
from app.core.security import (
    ALLOWED_EXTENSIONS,
    build_uuid_storage_path,
    escape_spreadsheet_cell,
    limiter,
    sanitize_original_filename,
    validate_magic_bytes,
    verify_api_key,
)
from app.db.database import get_db, is_postgres
from app.db.models import (
    Batch,
    CrossVerificationResult,
    Document,
    DocumentEmbedding,
    DocumentPage,
    ExtractedRecord,
    ProcessingHistory,
)
from app.pipelines.cross_verifier import run_cross_verification
from app.pipelines.normalization import normalize_supplier_name, parse_date_with_ambiguity
from app.pipelines.validator import validate_record
from app.schemas import (
    CrossVerificationOut,
    DocumentDetailOut,
    DocumentSummaryOut,
    ExtractedRecordOut,
    ManualCorrectionRequest,
    SearchResultItem,
)
from app.workers.tasks import enqueue_document_processing

router = APIRouter()


def _extract_llm_override(request: Request) -> Optional[Dict[str, str]]:
    """Read optional BYOK LLM headers passed from the UI session (kept strictly in-memory, never persisted)."""
    api_key = (request.headers.get("x-llm-api-key") or "").strip()
    if not api_key:
        return None
    detected = detect_provider_from_key(api_key)
    req_prov = (request.headers.get("x-llm-provider") or "").strip().lower()
    provider = detected or req_prov or "gemini"
    model = "" if (detected and req_prov and detected != req_prov) else (request.headers.get("x-llm-model") or "").strip()
    return {"provider": provider, "api_key": api_key, "model": model}


class LlmVerifyRequest(BaseModel):
    provider: Optional[str] = None
    api_key: str
    model: Optional[str] = None


@router.post("/api/llm/verify", dependencies=[Depends(verify_api_key)], tags=["system"])
def verify_llm_key_endpoint(payload: LlmVerifyRequest):
    """Test a user-supplied LLM key live without storing it."""
    detected = detect_provider_from_key(payload.api_key)
    req_prov = (payload.provider or "").strip().lower()
    provider = detected or req_prov
    model = None if (detected and req_prov and detected != req_prov) else payload.model
    ok, resolved_model, msg = verify_llm_credentials(provider, payload.api_key, model)
    return {"ok": ok, "provider": provider, "model": resolved_model, "message": msg}


@router.get("/health", tags=["system"])
def health_check(db: Session = Depends(get_db)):
    settings = get_settings()
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    redis_ok: Optional[bool] = None
    if settings.USE_CELERY:
        try:
            import redis
            r = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1)
            redis_ok = bool(r.ping())
        except Exception:
            redis_ok = False

    healthy = db_ok and (redis_ok is not False)
    llm_active = bool(settings.LLM_PROVIDER.lower() != "mock" and (settings.LLM_API_KEY or "").strip())
    return {
        "status": "ok" if healthy else "degraded",
        "database": "ok" if db_ok else "error",
        "redis": "disabled" if redis_ok is None else ("ok" if redis_ok else "error"),
        "environment": settings.APP_ENV,
        "llm_active": llm_active,
        "llm_provider": settings.LLM_PROVIDER.lower() if llm_active else "mock-heuristic",
        "llm_model": settings.LLM_MODEL if llm_active else "mock-heuristic",
    }


@router.post(
    "/api/documents/upload",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
    tags=["documents"],
)
@limiter.limit("30/minute")
async def upload_documents(
    request: Request,
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    batch_name: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Stream uploaded files to disk under UUID names, validate magic bytes, and queue async processing."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    batch = Batch(name=batch_name or f"Batch ({len(files)} files)", total_files=len(files), status="queued")
    db.add(batch)
    db.flush()

    created_docs: List[Dict[str, Any]] = []

    for upload in files:
        orig_name = sanitize_original_filename(upload.filename or "upload")
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file extension '{ext}' for file '{orig_name}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
            )

        stored_name, target_path = build_uuid_storage_path(ext)
        sha256 = hashlib.sha256()
        total_size = 0

        try:
            with open(target_path, "wb") as out_f:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"File '{orig_name}' exceeds max upload size ({settings.MAX_UPLOAD_SIZE_MB} MB)",
                        )
                    sha256.update(chunk)
                    out_f.write(chunk)
        except HTTPException:
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            raise

        file_hash = sha256.hexdigest()

        # Idempotency check within the same batch
        existing_in_batch = db.execute(
            select(Document).where(Document.batch_id == batch.id, Document.file_hash == file_hash)
        ).scalars().first()
        if existing_in_batch:
            target_path.unlink(missing_ok=True)
            created_docs.append(
                {
                    "id": existing_in_batch.id,
                    "original_filename": existing_in_batch.original_filename,
                    "status": existing_in_batch.status,
                    "idempotent_skip": True,
                }
            )
            continue

        sig_ok, sig_err = validate_magic_bytes(target_path, ext)
        doc = Document(
            batch_id=batch.id,
            original_filename=orig_name,
            stored_filename=stored_name,
            file_type=ext.lstrip("."),
            mime_type=upload.content_type,
            file_hash=file_hash,
            file_size_bytes=total_size,
            storage_path=str(target_path),
            status="queued" if sig_ok else "failed",
            error_code=None if sig_ok else "INVALID_FILE_SIGNATURE",
            error_message=None if sig_ok else sig_err,
        )
        db.add(doc)
        db.flush()

        db.add(
            ProcessingHistory(
                document_id=doc.id,
                event_type="uploaded" if sig_ok else "rejected_invalid_signature",
                actor="api",
                details_json={"filename": orig_name, "size_bytes": total_size, "sha256": file_hash},
            )
        )
        db.flush()

        created_docs.append(
            {
                "id": doc.id,
                "original_filename": doc.original_filename,
                "file_type": doc.file_type,
                "status": doc.status,
                "error_message": doc.error_message,
            }
        )

    db.commit()

    # Enqueue valid queued docs after DB commit
    llm_override = _extract_llm_override(request)
    for d in created_docs:
        if d["status"] == "queued":
            enqueue_document_processing(d["id"], background_tasks=background_tasks, llm_override=llm_override)

    return {"batch_id": batch.id, "documents": created_docs}


@router.get("/api/batches/{batch_id}", dependencies=[Depends(verify_api_key)], tags=["batches"])
def get_batch_status(batch_id: str, db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    docs = db.execute(select(Document).where(Document.batch_id == batch_id)).scalars().all()
    return {
        "id": batch.id,
        "name": batch.name,
        "status": batch.status,
        "total_files": batch.total_files,
        "created_at": batch.created_at,
        "documents": [DocumentSummaryOut.model_validate(d) for d in docs],
    }


@router.get("/api/documents", response_model=List[DocumentSummaryOut], dependencies=[Depends(verify_api_key)], tags=["documents"])
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    file_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Document).order_by(Document.created_at.desc()).limit(limit).offset(offset)
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if file_type:
        stmt = stmt.where(Document.file_type == file_type.lower())
    return db.execute(stmt).scalars().all()


@router.get("/api/documents/{document_id}/status", dependencies=[Depends(verify_api_key)], tags=["documents"])
def get_document_status(document_id: str, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    pct = round((doc.processed_pages / doc.page_count) * 100, 1) if doc.page_count > 0 else 0.0
    return {
        "id": doc.id,
        "status": doc.status,
        "page_count": doc.page_count,
        "processed_pages": doc.processed_pages,
        "progress_pct": pct,
        "error_code": doc.error_code,
        "error_message": doc.error_message,
        "updated_at": doc.updated_at,
    }


@router.get("/api/documents/{document_id}", response_model=DocumentDetailOut, dependencies=[Depends(verify_api_key)], tags=["documents"])
def get_document_detail(document_id: str, db: Session = Depends(get_db)):
    stmt = (
        select(Document)
        .where(Document.id == document_id)
        .options(
            selectinload(Document.pages),
            selectinload(Document.records).selectinload(ExtractedRecord.validation_issues),
            selectinload(Document.history),
        )
    )
    doc = db.execute(stmt).scalars().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.get("/api/documents/{document_id}/file", dependencies=[Depends(verify_api_key)], tags=["documents"])
def preview_document_file(document_id: str, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(doc.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored file not found")
    media_types = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "tif": "image/tiff",
        "tiff": "image/tiff",
        "webp": "image/webp",
        "csv": "text/csv",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel",
    }
    return FileResponse(
        path=path,
        media_type=media_types.get(doc.file_type, "application/octet-stream"),
        filename=doc.original_filename,
        content_disposition_type="inline",
    )


@router.get("/api/documents/export/csv", dependencies=[Depends(verify_api_key)], tags=["documents"])
def export_records_csv(db: Session = Depends(get_db)):
    """Export extracted invoice records as formula-injection-safe CSV."""
    rows = db.execute(
        select(ExtractedRecord, Document.original_filename)
        .join(Document, Document.id == ExtractedRecord.document_id)
        .order_by(ExtractedRecord.created_at.desc())
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "document_id",
            "filename",
            "invoice_number",
            "invoice_date",
            "supplier_name",
            "customer_name",
            "subtotal",
            "tax",
            "discount",
            "shipping",
            "rounding",
            "total",
            "currency",
            "needs_review",
            "is_verified",
        ]
    )
    for rec, fname in rows:
        writer.writerow(
            [
                escape_spreadsheet_cell(rec.document_id),
                escape_spreadsheet_cell(fname),
                escape_spreadsheet_cell(rec.invoice_number),
                escape_spreadsheet_cell(rec.invoice_date),
                escape_spreadsheet_cell(rec.supplier_name),
                escape_spreadsheet_cell(rec.customer_name),
                escape_spreadsheet_cell(rec.subtotal),
                escape_spreadsheet_cell(rec.tax),
                escape_spreadsheet_cell(rec.discount),
                escape_spreadsheet_cell(rec.shipping),
                escape_spreadsheet_cell(rec.rounding),
                escape_spreadsheet_cell(rec.total),
                escape_spreadsheet_cell(rec.currency),
                escape_spreadsheet_cell(rec.needs_review),
                escape_spreadsheet_cell(rec.is_verified),
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="extracted_invoices.csv"'},
    )


@router.patch(
    "/api/documents/{document_id}/records/{record_id}",
    response_model=ExtractedRecordOut,
    dependencies=[Depends(verify_api_key)],
    tags=["documents"],
)
def apply_manual_correction(
    document_id: str,
    record_id: str,
    payload: ManualCorrectionRequest,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    rec = db.get(ExtractedRecord, record_id)
    if not doc or not rec or rec.document_id != document_id:
        raise HTTPException(status_code=404, detail="Record not found")

    changes: Dict[str, Any] = {}
    data = payload.model_dump(exclude_unset=True)

    for field in (
        "invoice_number",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "discount",
        "shipping",
        "rounding",
        "total",
        "currency",
    ):
        if field in data:
            old_val = getattr(rec, field)
            new_val = data[field]
            if str(old_val) != str(new_val):
                changes[field] = {"old": str(old_val), "new": str(new_val)}
            setattr(rec, field, new_val)

    if "invoice_date" in data:
        old_date = rec.invoice_date
        iso_date, ambiguous = parse_date_with_ambiguity(data["invoice_date"])
        rec.invoice_date = iso_date
        rec.date_ambiguous = ambiguous
        if old_date != iso_date:
            changes["invoice_date"] = {"old": old_date, "new": iso_date}

    if "line_items" in data and data["line_items"] is not None:
        changes["line_items"] = {"old_count": len(rec.line_items_json or []), "new_count": len(data["line_items"])}
        rec.line_items_json = [item.model_dump(mode="json") for item in payload.line_items]

    # Clear grounding flags for fields explicitly edited by a human reviewer
    if rec.grounding_flags_json and changes:
        edited_fields = set(changes.keys())
        rec.grounding_flags_json = [
            f for f in rec.grounding_flags_json if (f.split(":", 1)[1] if ":" in f else "") not in edited_fields
        ]

    rec.supplier_normalized = normalize_supplier_name(rec.supplier_name)
    issues = validate_record(db, rec)

    if payload.mark_verified and not issues:
        rec.is_verified = True
        rec.needs_review = False

    db.add(
        ProcessingHistory(
            document_id=doc.id,
            record_id=rec.id,
            event_type="manual_correction",
            actor=payload.actor,
            details_json={"changes": changes, "remaining_issues": len(issues)},
        )
    )

    all_doc_records = db.execute(select(ExtractedRecord).where(ExtractedRecord.document_id == doc.id)).scalars().all()
    doc.status = "needs_review" if any(r.needs_review for r in all_doc_records) else "completed"

    db.commit()
    run_cross_verification(db, document_ids=[doc.id])
    db.commit()
    db.refresh(rec)
    return rec


@router.post("/api/documents/{document_id}/reprocess", dependencies=[Depends(verify_api_key)], tags=["documents"])
def reprocess_document(
    document_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc.status = "queued"
    doc.error_code = None
    doc.error_message = None
    db.add(
        ProcessingHistory(
            document_id=doc.id,
            event_type="reprocess_requested",
            actor="api",
            details_json={},
        )
    )
    db.commit()
    task_id = enqueue_document_processing(
        doc.id,
        background_tasks=background_tasks,
        llm_override=_extract_llm_override(request),
    )
    return {"document_id": doc.id, "status": "queued", "task_id": task_id}


@router.post("/api/documents/reprocess-failed", dependencies=[Depends(verify_api_key)], tags=["documents"])
def reprocess_all_failed(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    failed_docs = db.execute(select(Document).where(Document.status == "failed")).scalars().all()
    requeued = []
    for doc in failed_docs:
        if doc.error_code == "INVALID_FILE_SIGNATURE":
            continue
        doc.status = "queued"
        doc.error_code = None
        doc.error_message = None
        db.add(ProcessingHistory(document_id=doc.id, event_type="reprocess_requested", actor="api", details_json={}))
        requeued.append(doc.id)
    db.commit()
    llm_override = _extract_llm_override(request)
    for doc_id in requeued:
        enqueue_document_processing(doc_id, background_tasks=background_tasks, llm_override=llm_override)
    return {"requeued_count": len(requeued), "document_ids": requeued}


@router.post("/api/cross-verify", response_model=List[CrossVerificationOut], dependencies=[Depends(verify_api_key)], tags=["cross-verification"])
def trigger_cross_verification(
    document_ids: Optional[List[str]] = Query(default=None),
    db: Session = Depends(get_db),
):
    results = run_cross_verification(db, document_ids=document_ids)
    db.commit()
    return results


@router.get("/api/cross-verify", response_model=List[CrossVerificationOut], dependencies=[Depends(verify_api_key)], tags=["cross-verification"])
def list_cross_verification(
    match_type: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    stmt = select(CrossVerificationResult).order_by(CrossVerificationResult.created_at.desc())
    if match_type:
        stmt = stmt.where(CrossVerificationResult.match_type == match_type)
    if status_filter:
        stmt = stmt.where(CrossVerificationResult.status == status_filter)
    return db.execute(stmt).scalars().all()


@router.get("/api/search", response_model=List[SearchResultItem], dependencies=[Depends(verify_api_key)], tags=["search"])
def search_documents(
    q: Optional[str] = Query(default=None),
    mode: str = Query(default="keyword", pattern="^(keyword|semantic)$"),
    supplier: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    needs_review: Optional[bool] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    min_total: Optional[Decimal] = Query(default=None),
    max_total: Optional[Decimal] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if mode == "semantic" and q and q.strip():
        q_vec = embed_text(q.strip(), is_query=True)
        if is_postgres():
            vec_col = cast(DocumentEmbedding.embedding, Vector(get_settings().EMBEDDING_DIM))
            rows = db.execute(
                select(
                    DocumentEmbedding,
                    Document,
                    ExtractedRecord,
                    (1 - vec_col.cosine_distance(q_vec)).label("sim"),
                )
                .join(Document, Document.id == DocumentEmbedding.document_id)
                .outerjoin(ExtractedRecord, ExtractedRecord.id == DocumentEmbedding.record_id)
                .order_by(vec_col.cosine_distance(q_vec))
                .limit(limit * 2)
            ).all()
            scored = [(emb, doc, rec, float(sim or 0.0)) for emb, doc, rec, sim in rows]
        else:
            rows = db.execute(
                select(DocumentEmbedding, Document, ExtractedRecord)
                .join(Document, Document.id == DocumentEmbedding.document_id)
                .outerjoin(ExtractedRecord, ExtractedRecord.id == DocumentEmbedding.record_id)
            ).all()
            scored = [
                (emb, doc, rec, cosine_similarity(q_vec, list(emb.embedding or [])))
                for emb, doc, rec in rows
            ]
            scored.sort(key=lambda x: x[3], reverse=True)

        results: List[SearchResultItem] = []
        seen_keys = set()
        for emb, doc, rec, sim in scored:
            if supplier and (not rec or not rec.supplier_name or supplier.lower() not in rec.supplier_name.lower()):
                continue
            if currency and (not rec or (rec.currency or "").upper() != currency.upper()):
                continue
            if status_filter and doc.status != status_filter:
                continue
            if needs_review is not None and (not rec or rec.needs_review != needs_review):
                continue
            key = (doc.id, rec.id if rec else None)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            results.append(
                SearchResultItem(
                    document_id=doc.id,
                    record_id=rec.id if rec else None,
                    original_filename=doc.original_filename,
                    file_type=doc.file_type,
                    status=doc.status,
                    invoice_number=rec.invoice_number if rec else None,
                    invoice_date=rec.invoice_date if rec else None,
                    supplier_name=rec.supplier_name if rec else None,
                    customer_name=rec.customer_name if rec else None,
                    total=rec.total if rec else None,
                    currency=rec.currency if rec else None,
                    needs_review=rec.needs_review if rec else False,
                    score=round(sim, 4),
                    snippet=emb.chunk_text[:240],
                )
            )
            if len(results) >= limit:
                break
        return results

    # Keyword + structured filter search
    stmt = (
        select(Document, ExtractedRecord)
        .outerjoin(ExtractedRecord, ExtractedRecord.document_id == Document.id)
        .order_by(Document.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if supplier:
        stmt = stmt.where(ExtractedRecord.supplier_name.ilike(f"%{supplier}%"))
    if currency:
        stmt = stmt.where(ExtractedRecord.currency == currency.upper())
    if needs_review is not None:
        stmt = stmt.where(ExtractedRecord.needs_review == needs_review)
    if date_from:
        stmt = stmt.where(ExtractedRecord.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(ExtractedRecord.invoice_date <= date_to)
    if min_total is not None:
        stmt = stmt.where(ExtractedRecord.total >= min_total)
    if max_total is not None:
        stmt = stmt.where(ExtractedRecord.total <= max_total)

    if q and q.strip():
        term = q.strip()
        if is_postgres():
            page_sub = (
                select(DocumentPage.document_id)
                .where(DocumentPage.search_tsv.op("@@")(func.plainto_tsquery("simple", term)))
            )
        else:
            page_sub = (
                select(DocumentPage.document_id)
                .where(DocumentPage.raw_text.ilike(f"%{term}%"))
            )
        stmt = stmt.where(
            or_(
                Document.original_filename.ilike(f"%{term}%"),
                ExtractedRecord.invoice_number.ilike(f"%{term}%"),
                ExtractedRecord.supplier_name.ilike(f"%{term}%"),
                ExtractedRecord.customer_name.ilike(f"%{term}%"),
                Document.id.in_(page_sub),
            )
        )

    rows = db.execute(stmt.limit(limit)).all()
    items: List[SearchResultItem] = []
    for doc, rec in rows:
        first_page = db.execute(
            select(DocumentPage.raw_text)
            .where(DocumentPage.document_id == doc.id)
            .order_by(DocumentPage.page_number.asc())
            .limit(1)
        ).scalar()
        items.append(
            SearchResultItem(
                document_id=doc.id,
                record_id=rec.id if rec else None,
                original_filename=doc.original_filename,
                file_type=doc.file_type,
                status=doc.status,
                invoice_number=rec.invoice_number if rec else None,
                invoice_date=rec.invoice_date if rec else None,
                supplier_name=rec.supplier_name if rec else None,
                customer_name=rec.customer_name if rec else None,
                total=rec.total if rec else None,
                currency=rec.currency if rec else None,
                needs_review=rec.needs_review if rec else False,
                score=1.0,
                snippet=(first_page or "")[:240],
            )
        )
    return items
