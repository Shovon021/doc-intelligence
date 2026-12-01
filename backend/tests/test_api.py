"""API-level tests: upload, auth, rate limit, search, correction, failure handling, Postgres verification."""
import io
import zipfile
from decimal import Decimal

import pymupdf as fitz
import pytest
from PIL import Image
from sqlalchemy import func, select, text


def _make_invoice_pdf_bytes(text_body: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text_body)
    data = doc.tobytes()
    doc.close()
    return data


# ─── 1. End-to-end happy path + manual correction + export + reprocess ───

def test_end_to_end_api_upload_correct_search_and_security(test_env):
    client, headers, _ = test_env

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    unauth = client.get("/api/documents")
    assert unauth.status_code == 401

    pdf_bytes = _make_invoice_pdf_bytes(
        "Supplier: Care Supply Co\n"
        "Invoice No: INV-2026-55\n"
        "Invoice Date: 2026-11-18\n"
        "Customer: Cottage Home Care\n"
        "Medical Gloves 10 x 50.00 500.00\n"
        "Subtotal: 500.00\n"
        "Tax: 50.00\n"
        "Total: 600.00 USD\n"
    )
    fake_pdf = b"not a pdf at all"
    csv_bytes = b"Invoice #,Vendor,Total,Currency\nINV-2026-55,Care Supply Co,550.00,USD\n"

    resp = client.post(
        "/api/documents/upload",
        headers=headers,
        files=[
            ("files", ("../../evil_path/invoice.pdf", pdf_bytes, "application/pdf")),
            ("files", ("fake.pdf", fake_pdf, "application/pdf")),
            ("files", ("ledger.csv", csv_bytes, "text/csv")),
        ],
    )
    assert resp.status_code == 202
    data = resp.json()
    docs = data["documents"]
    assert len(docs) == 3

    pdf_doc = next(d for d in docs if d["original_filename"] == "invoice.pdf")
    fake_doc = next(d for d in docs if d["original_filename"] == "fake.pdf")
    assert fake_doc["status"] == "failed"

    detail = client.get(f"/api/documents/{pdf_doc['id']}", headers=headers).json()
    assert detail["status"] == "needs_review"
    rec = detail["records"][0]
    assert rec["invoice_number"] == "INV-2026-55"
    assert any(i["rule_code"] == "TOTAL_ARITHMETIC_MISMATCH" for i in rec["validation_issues"])

    patch_resp = client.patch(
        f"/api/documents/{pdf_doc['id']}/records/{rec['id']}",
        headers=headers,
        json={"total": "550.00", "mark_verified": True, "actor": "qa_tester"},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["needs_review"] is False
    assert patched["is_verified"] is True

    kw_res = client.get("/api/search?mode=keyword&q=INV-2026-55", headers=headers).json()
    assert len(kw_res) >= 1
    sem_res = client.get("/api/search?mode=semantic&q=medical gloves care supply", headers=headers).json()
    assert len(sem_res) >= 1

    cv_res = client.get("/api/cross-verify?match_type=pdf_excel", headers=headers).json()
    assert any(c["status"] == "matched" for c in cv_res)

    csv_export = client.get("/api/documents/export/csv", headers=headers)
    assert csv_export.status_code == 200
    assert "INV-2026-55" in csv_export.text

    batch_res = client.get(f"/api/batches/{data['batch_id']}", headers=headers)
    assert batch_res.status_code == 200
    assert len(batch_res.json()["documents"]) == 3

    status_res = client.get(f"/api/documents/{pdf_doc['id']}/status", headers=headers)
    assert status_res.status_code == 200
    assert status_res.json()["progress_pct"] == 100.0

    list_res = client.get("/api/documents?status=completed", headers=headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 1

    file_res = client.get(f"/api/documents/{pdf_doc['id']}/file", headers=headers)
    assert file_res.status_code == 200
    assert file_res.content.startswith(b"%PDF-")

    rep_res = client.post(f"/api/documents/{pdf_doc['id']}/reprocess", headers=headers)
    assert rep_res.status_code == 200
    assert rep_res.json()["status"] == "queued"


# ─── 2. Auth tests ───

def test_auth_rejection_without_key(test_env):
    client, _, _ = test_env
    for path in ["/api/documents", "/api/search?q=test&mode=keyword", "/api/documents/export/csv", "/api/cross-verify"]:
        r = client.get(path)
        assert r.status_code == 401, f"{path} should reject missing API key"

    bad = client.get("/api/documents", headers={"X-API-Key": "wrong-key"})
    assert bad.status_code == 401


def test_auth_via_bearer_token(test_env):
    client, _, _ = test_env
    r = client.get("/api/documents", headers={"Authorization": "Bearer test-secret-key"})
    assert r.status_code == 200


# ─── 3. Failure scenarios via API & pipeline ───

def test_upload_zero_byte_file(test_env):
    client, headers, _ = test_env
    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("empty.pdf", b"", "application/pdf"))],
    )
    assert resp.status_code == 202
    docs = resp.json()["documents"]
    assert docs[0]["status"] == "failed"
    assert "empty" in (docs[0].get("error_message") or "").lower()


def test_upload_fake_extension(test_env):
    client, headers, _ = test_env
    img = Image.new("RGB", (10, 10), color="red")
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("disguised.pdf", buf.getvalue(), "application/pdf"))],
    )
    assert resp.status_code == 202
    doc = resp.json()["documents"][0]
    assert doc["status"] == "failed"


def test_failure_corrupted_pdf_via_api(test_env):
    client, headers, _ = test_env
    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("corrupt.pdf", b"%PDF-1.4\n%%%BROKEN_STREAM", "application/pdf"))],
    )
    assert resp.status_code == 202
    doc_id = resp.json()["documents"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "CORRUPTED_PDF"


def test_failure_corrupted_jpeg_via_api(test_env):
    client, headers, _ = test_env
    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("bad.jpg", b"\xff\xd8\xff\xe0JUNK_CORRUPT_JPEG", "image/jpeg"))],
    )
    assert resp.status_code == 202
    doc_id = resp.json()["documents"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "CORRUPTED_IMAGE"


def test_failure_encrypted_pdf_via_api(test_env):
    client, headers, _ = test_env
    enc_doc = fitz.open()
    enc_doc.new_page().insert_text((72, 72), "Confidential Invoice")
    enc_bytes = enc_doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user123")
    enc_doc.close()

    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("locked.pdf", enc_bytes, "application/pdf"))],
    )
    assert resp.status_code == 202
    doc_id = resp.json()["documents"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "ENCRYPTED_PDF"


def test_failure_xlsx_zip_bomb_via_api(test_env):
    client, headers, _ = test_env
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", "x" * 50)
        for i in range(5500):
            zf.writestr(f"junk/f_{i}.xml", "y")

    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("bomb.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )
    assert resp.status_code == 202
    doc_id = resp.json()["documents"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "CORRUPTED_SPREADSHEET"


def test_failure_malformed_csv_via_api(test_env):
    client, headers, _ = test_env
    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("broken.csv", b"col1,col2\n1,2\na,b,c,d,e\n", "text/csv"))],
    )
    assert resp.status_code == 202
    doc_id = resp.json()["documents"][0]["id"]
    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "CORRUPTED_SPREADSHEET"


def test_upload_unsupported_extension(test_env):
    client, headers, _ = test_env
    resp = client.post(
        "/api/documents/upload", headers=headers,
        files=[("files", ("readme.txt", b"Hello world", "text/plain"))],
    )
    assert resp.status_code == 400


# ─── 4. Reprocess failed & Search ───

def test_reprocess_failed_documents(test_env):
    """reprocess-failed should requeue retryable failures (PROCESSING_ERROR) while skipping INVALID_FILE_SIGNATURE."""
    client, headers, _ = test_env
    from app.db.database import db_session
    from app.db.models import Document

    pdf_bytes = _make_invoice_pdf_bytes("Supplier: Recover Co\nInvoice No: REC-01\nInvoice Date: 2026-11-28\nSubtotal: 100.00\nTotal: 100.00 USD")
    r1 = client.post("/api/documents/upload", headers=headers, files=[("files", ("recover.pdf", pdf_bytes, "application/pdf"))])
    doc_id = r1.json()["documents"][0]["id"]
    r2 = client.post("/api/documents/upload", headers=headers, files=[("files", ("fake.pdf", b"not-a-pdf", "application/pdf"))])
    fake_id = r2.json()["documents"][0]["id"]

    # Simulate transient failure on recover.pdf
    with db_session() as db:
        d = db.get(Document, doc_id)
        d.status = "failed"
        d.error_code = "PROCESSING_ERROR"

    rep_res = client.post("/api/documents/reprocess-failed", headers=headers)
    assert rep_res.status_code == 200
    body = rep_res.json()
    assert doc_id in body["document_ids"]
    assert fake_id not in body["document_ids"]

    detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
    assert detail["status"] in {"completed", "needs_review"}


def test_keyword_search_returns_results(test_env):
    client, headers, _ = test_env
    pdf_bytes = _make_invoice_pdf_bytes("Supplier: Searchable Corp\nInvoice No: SRCH-001\nTotal: 777.00 USD")
    client.post("/api/documents/upload", headers=headers, files=[("files", ("search_test.pdf", pdf_bytes, "application/pdf"))])

    r = client.get("/api/search?mode=keyword&q=SRCH-001", headers=headers)
    assert r.status_code == 200
    results = r.json()
    assert len(results) >= 1
    assert results[0]["invoice_number"] == "SRCH-001"


def test_semantic_search_returns_results(test_env):
    client, headers, _ = test_env
    pdf_bytes = _make_invoice_pdf_bytes("Supplier: UniqueVendor\nInvoice No: SEM-001\nTotal: 888.00 USD")
    client.post("/api/documents/upload", headers=headers, files=[("files", ("semantic_test.pdf", pdf_bytes, "application/pdf"))])

    r = client.get("/api/search?mode=semantic&q=UniqueVendor invoice", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) >= 1


def test_llm_verify_endpoint_and_prefix_detection(test_env, monkeypatch: pytest.MonkeyPatch):
    """POST /api/llm/verify auto-detects key prefix and returns live verification status."""
    from app.api import routes
    client, headers, _ = test_env

    monkeypatch.setattr(
        routes,
        "verify_llm_credentials",
        lambda prov, key, mod: (True, mod or "openai/gpt-oss-120b", f"Active & verified ({prov})"),
    )
    r = client.post("/api/llm/verify", headers=headers, json={"api_key": "gsk_demo_test_12345"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["provider"] == "groq"

    # Pasting a gsk_ key while dropdown still had gemini + gemini-3.8-flash must switch provider & clear stale model
    r2 = client.post(
        "/api/llm/verify",
        headers=headers,
        json={"provider": "gemini", "model": "gemini-3.8-flash", "api_key": "gsk_demo_test_12345"},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["provider"] == "groq"
    assert b2["model"] == "openai/gpt-oss-120b"


def test_rate_limit_on_upload(test_env, monkeypatch: pytest.MonkeyPatch):
    from app.api import routes
    client, headers, _ = test_env
    # Stub background enqueue inside rate-limit test so 31 HTTP hits stay fast (<1s)
    monkeypatch.setattr(routes, "enqueue_document_processing", lambda *a, **kw: "noop")
    pdf_bytes = _make_invoice_pdf_bytes("Invoice No: RATE-001\nTotal: 10.00 USD")
    hit_429 = False
    for i in range(32):
        r = client.post(
            "/api/documents/upload", headers=headers,
            files=[("files", (f"inv_{i}.pdf", pdf_bytes, "application/pdf"))],
        )
        if r.status_code == 429:
            hit_429 = True
            break
    assert hit_429, "Rate limiter should return 429 after 30 uploads/minute"


# ─── 5. Postgres-specific tests (tsvector, pgvector cosine, NUMERIC(14,2) Decimal round-trip) ───

def test_postgres_tsvector_keyword_search(pg_db_env):
    _, use_pg = pg_db_env
    if not use_pg:
        pytest.skip("PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI")

    from app.db.database import db_session
    from app.db.models import Document, DocumentPage

    with db_session() as db:
        doc = Document(
            original_filename="pg_test.pdf", stored_filename="pg_uuid.pdf",
            file_type="pdf", file_hash="pg_hash_1", storage_path="/tmp/pg_test.pdf", status="completed",
        )
        db.add(doc)
        db.flush()

        page = DocumentPage(
            document_id=doc.id, page_number=1, extraction_method="digital",
            raw_text="Invoice for surgical gloves from Dhaka", status="completed",
            search_tsv=func.to_tsvector("simple", "Invoice for surgical gloves from Dhaka"),
        )
        db.add(page)
        db.flush()

        rows = db.execute(
            text("SELECT id FROM document_pages WHERE search_tsv @@ plainto_tsquery('simple', 'surgical gloves')")
        ).fetchall()
        assert len(rows) >= 1


def test_postgres_pgvector_cosine_search(pg_db_env):
    _, use_pg = pg_db_env
    if not use_pg:
        pytest.skip("PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI")

    from app.db.database import db_session
    from app.db.models import Document, DocumentEmbedding

    with db_session() as db:
        doc = Document(
            original_filename="vec_test.pdf", stored_filename="vec_uuid.pdf",
            file_type="pdf", file_hash="vec_hash_1", storage_path="/tmp/vec_test.pdf", status="completed",
        )
        db.add(doc)
        db.flush()

        vec = [0.1] * 384
        emb = DocumentEmbedding(
            document_id=doc.id, record_id=None,
            chunk_text="Medical supplies invoice from Dhaka",
            embedding=vec,
        )
        db.add(emb)
        db.flush()

        from pgvector.sqlalchemy import Vector
        from sqlalchemy import cast
        vec_col = cast(DocumentEmbedding.embedding, Vector(384))
        row = db.execute(
            select(DocumentEmbedding.id, vec_col.cosine_distance(vec).label("dist"))
            .order_by(vec_col.cosine_distance(vec))
            .limit(1)
        ).first()
        assert row is not None
        assert float(row[1]) < 0.01


def test_postgres_decimal_roundtrip(pg_db_env):
    _, use_pg = pg_db_env
    if not use_pg:
        pytest.skip("PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI")

    from app.db.database import db_session
    from app.db.models import Document, ExtractedRecord

    with db_session() as db:
        doc = Document(
            original_filename="dec_test.pdf", stored_filename="dec_uuid.pdf",
            file_type="pdf", file_hash="dec_hash_1", storage_path="/tmp/dec_test.pdf", status="completed",
        )
        db.add(doc)
        db.flush()

        rec = ExtractedRecord(
            document_id=doc.id, segment_index=0,
            subtotal=Decimal("99999999999.99"),
            tax=Decimal("0.01"),
            total=Decimal("100000000000.00"),
            currency="BDT",
        )
        db.add(rec)
        db.flush()

        loaded = db.execute(select(ExtractedRecord).where(ExtractedRecord.id == rec.id)).scalars().first()
        assert loaded.subtotal == Decimal("99999999999.99")
        assert loaded.tax == Decimal("0.01")
        assert loaded.total == Decimal("100000000000.00")
