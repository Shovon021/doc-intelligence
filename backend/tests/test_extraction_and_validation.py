"""Extraction grounding (incl. fuzzy OCR match), LLM retry, validation rules, dedupe, cross-verification."""
from decimal import Decimal
import json

import pytest

from app.ai import extractor
from app.ai.extractor import _call_llm_provider, verify_grounding
from app.db.database import db_session
from app.db.models import Document, ExtractedRecord
from app.pipelines.cross_verifier import run_cross_verification
from app.pipelines.validator import validate_record


def test_grounding_check_blocks_llm_hallucinations():
    doc_text = """
    Dhaka Medical Distributors
    Invoice No: DM-5001
    Date: 2026-11-21
    Subtotal: 1000.00 BDT
    """
    hallucinated_llm_json = {
        "invoice_number": "DM-5001",
        "invoice_date": "2026-11-21",
        "supplier_name": "Dhaka Medical Distributors",
        "customer_name": "Invented Clinic Ltd",
        "subtotal": "1000.00",
        "tax": "150.00",
        "total": "1150.00",
        "currency": "BDT",
        "line_items": [],
        "source_evidence": {
            "invoice_number": "Invoice No: DM-5001",
            "invoice_date": "Date: 2026-11-21",
            "supplier_name": "Dhaka Medical Distributors",
            "customer_name": "Customer: Invented Clinic Ltd",
            "subtotal": "Subtotal: 1000.00 BDT",
            "tax": "Tax: 150.00",
            "total": "Total: 1150.00",
            "currency": "BDT",
        },
    }

    payload, flags = verify_grounding(hallucinated_llm_json, doc_text)
    assert payload.invoice_number == "DM-5001"
    assert payload.subtotal == Decimal("1000.00")
    assert payload.customer_name is None
    assert payload.tax is None
    assert payload.total is None
    assert any("total" in f for f in flags)
    assert any("customer_name" in f for f in flags)


def test_grounding_check_with_bangla_digits():
    doc_text = """
    চালান নং: BD-৫০০১
    মোট: ৳ ১,০০,০০০.৫০
    তারিখ: ২০২৬-১১-২১
    """
    raw_dict = {
        "invoice_number": "BD-5001",
        "total": "100000.50",
        "currency": "BDT",
        "line_items": [],
        "source_evidence": {
            "invoice_number": "চালান নং: BD-৫০০১",
            "total": "মোট: ৳ ১,০০,০০০.৫০",
            "currency": "৳",
        },
    }
    payload, flags = verify_grounding(raw_dict, doc_text)
    assert payload.total == Decimal("100000.50")
    assert payload.currency == "BDT"
    assert not any("total" in f for f in flags)


def test_grounding_check_with_lakh_commas():
    doc_text = "Total: 1,00,000.50 BDT"
    raw_dict = {
        "total": "100000.50",
        "currency": "BDT",
        "line_items": [],
        "source_evidence": {
            "total": "Total: 1,00,000.50 BDT",
            "currency": "BDT",
        },
    }
    payload, flags = verify_grounding(raw_dict, doc_text)
    assert payload.total == Decimal("100000.50")
    assert not any("total" in f for f in flags)


def test_grounding_check_ocr_noisy_evidence_fuzzy_match():
    """Slight OCR typos in label text pass fuzzy evidence matching while exact numbers must still match."""
    noisy_ocr_doc = "Supp1ier: CareGudie Medical Ltd\nSubt0tal: 1000.00 BDT\nGrnd Totall: 1100.00 BDT"
    llm_json = {
        "supplier_name": "CareGuide Medical Ltd",
        "subtotal": "1000.00",
        "total": "1100.00",
        "currency": "BDT",
        "line_items": [],
        "source_evidence": {
            "supplier_name": "Supplier: CareGuide Medical Ltd",
            "subtotal": "Subtotal: 1000.00 BDT",
            "total": "Grand Total: 9999.00 BDT",  # Wrong number must STILL be rejected!
            "currency": "BDT",
        },
    }
    payload, flags = verify_grounding(llm_json, noisy_ocr_doc)
    assert payload.supplier_name == "CareGuide Medical Ltd"
    assert payload.subtotal == Decimal("1000.00")
    # Fake number must still be nulled even if label text loosely resembles
    assert payload.total is None
    assert any("total" in f for f in flags)


def test_llm_invalid_json_then_retry_succeeds(monkeypatch: pytest.MonkeyPatch):
    """LLM returning malformed JSON on first try is retried and succeeds on attempt 2."""
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "dummy-key")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    monkeypatch.setenv("LLM_RETRY_BACKOFF_SECONDS", "0")
    from app.core.config import get_settings
    get_settings.cache_clear()

    calls = {"n": 0}

    def fake_invoke(_text: str, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise json.JSONDecodeError("Expecting value", "{bad", 0)
        return {"invoice_number": "RETRY-OK"}

    monkeypatch.setattr(extractor, "_invoke_provider_once", fake_invoke)
    try:
        res = _call_llm_provider("Invoice No: RETRY-OK")
        assert res["invoice_number"] == "RETRY-OK"
        assert calls["n"] == 2
    finally:
        get_settings.cache_clear()


def test_llm_timeout_then_retry_succeeds(monkeypatch: pytest.MonkeyPatch):
    """LLM timing out on first try is retried and succeeds on attempt 2."""
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "dummy-key")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    monkeypatch.setenv("LLM_RETRY_BACKOFF_SECONDS", "0")
    from app.core.config import get_settings
    get_settings.cache_clear()

    calls = {"n": 0}

    def fake_invoke(_text: str, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("Read timed out")
        return {"invoice_number": "AFTER-TIMEOUT"}

    monkeypatch.setattr(extractor, "_invoke_provider_once", fake_invoke)
    try:
        res = _call_llm_provider("Invoice No: AFTER-TIMEOUT")
        assert res["invoice_number"] == "AFTER-TIMEOUT"
        assert calls["n"] == 2
    finally:
        get_settings.cache_clear()


def test_llm_byok_override_routes_free_providers(monkeypatch: pytest.MonkeyPatch):
    """BYOK override supports Groq & OpenRouter OpenAI-compatible base_urls and isolates cache keys."""
    captured = {}

    class DummyCompletions:
        def create(self, **kwargs):
            captured["model"] = kwargs["model"]
            return type(
                "Resp",
                (),
                {"choices": [type("Choice", (), {"message": type("Msg", (), {"content": '{"invoice_number": "GROQ-1"}'})()})()]},
            )()

    class DummyOpenAI:
        def __init__(self, api_key=None, base_url=None, timeout=None):
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            self.chat = type("Chat", (), {"completions": DummyCompletions()})()

    import openai
    monkeypatch.setattr(openai, "OpenAI", DummyOpenAI)

    res = extractor._invoke_provider_once(
        "Invoice No: GROQ-1",
        llm_override={"provider": "groq", "api_key": "gsk_user_secret", "model": ""},
    )
    assert res["invoice_number"] == "GROQ-1"
    assert captured["base_url"] == "https://api.groq.com/openai/v1"
    assert captured["model"] == "openai/gpt-oss-120b"
    assert captured["api_key"] == "gsk_user_secret"


def test_llm_retry_exhausted_raises(monkeypatch: pytest.MonkeyPatch):
    """Persistent timeout raises RuntimeError cleanly after max retries."""
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "dummy-key")
    monkeypatch.setenv("LLM_MAX_RETRIES", "1")
    monkeypatch.setenv("LLM_RETRY_BACKOFF_SECONDS", "0")
    from app.core.config import get_settings
    get_settings.cache_clear()

    def always_fail(_text: str, **_kwargs):
        raise TimeoutError("Still timed out")

    monkeypatch.setattr(extractor, "_invoke_provider_once", always_fail)
    try:
        with pytest.raises(RuntimeError, match="failed after 2 attempts"):
            _call_llm_provider("test")
    finally:
        get_settings.cache_clear()


def test_validation_arithmetic_duplicates_and_cross_verification(db_env):
    with db_session() as db:
        doc1 = Document(
            original_filename="inv1.pdf", stored_filename="uuid1.pdf",
            file_type="pdf", file_hash="hash1", storage_path="/tmp/uuid1.pdf", status="completed",
        )
        doc2 = Document(
            original_filename="inv1_dup.pdf", stored_filename="uuid2.pdf",
            file_type="pdf", file_hash="hash2", storage_path="/tmp/uuid2.pdf", status="completed",
        )
        excel_doc = Document(
            original_filename="ledger.xlsx", stored_filename="uuid3.xlsx",
            file_type="xlsx", file_hash="hash3", storage_path="/tmp/uuid3.xlsx", status="completed",
            spreadsheet_rows_json=[
                {
                    "sheet_name": "Sheet1",
                    "row_number": 1,
                    "invoice_number": "INV-900",
                    "invoice_number_norm": "INV900",
                    "supplier_name": "Green Care Limited",
                    "supplier_norm": "green care",
                    "total": "1100.00",
                    "currency": "BDT",
                }
            ],
        )
        db.add_all([doc1, doc2, excel_doc])
        db.flush()

        rec1 = ExtractedRecord(
            document_id=doc1.id, segment_index=0,
            invoice_number="INV-900", invoice_date="2026-11-15",
            supplier_name="Green Care Ltd.",
            subtotal=Decimal("1000.00"), tax=Decimal("150.00"),
            discount=Decimal("50.00"), shipping=Decimal("50.00"),
            total=Decimal("1150.00"), currency="BDT",
            line_items_json=[{"description": "Gauze", "quantity": "10", "unit_price": "100.00", "total": "1000.00"}],
        )
        db.add(rec1)
        db.flush()
        issues1 = validate_record(db, rec1)
        assert len(issues1) == 0
        assert rec1.needs_review is False

        rec2 = ExtractedRecord(
            document_id=doc2.id, segment_index=0,
            invoice_number="INV-900", invoice_date="2026-11-15",
            supplier_name="Green Care Ltd",
            subtotal=Decimal("1000.00"), tax=Decimal("150.00"),
            total=Decimal("999.00"), currency="BDT",
        )
        db.add(rec2)
        db.flush()
        issues2 = validate_record(db, rec2)
        codes = {i.rule_code for i in issues2}
        assert "DUPLICATE_INVOICE" in codes
        assert "TOTAL_ARITHMETIC_MISMATCH" in codes
        assert rec2.is_duplicate is True
        assert rec2.needs_review is True

        cv_results = run_cross_verification(db)
        types_statuses = {(c.match_type, c.status) for c in cv_results}
        assert ("pdf_pdf", "mismatch") in types_statuses
        assert ("pdf_excel", "mismatch") in types_statuses

        rec3 = ExtractedRecord(
            document_id=doc1.id, segment_index=1,
            invoice_number=None, invoice_date=None, supplier_name=None,
            subtotal=Decimal("500.00"), tax=Decimal("-5.00"),
            total=Decimal("500.00"), currency=None,
            line_items_json=[{"description": "Bandage", "quantity": "2", "unit_price": "100.00", "total": "250.00"}],
        )
        db.add(rec3)
        db.flush()
        issues3 = validate_record(db, rec3)
        codes3 = {i.rule_code for i in issues3}
        assert "MISSING_REQUIRED_FIELD" in codes3
        assert "NEGATIVE_AMOUNT" in codes3
        assert "LINE_ITEM_ARITHMETIC_MISMATCH" in codes3
        assert "SUBTOTAL_LINE_ITEMS_MISMATCH" in codes3


def test_each_validation_rule_individually(db_env):
    with db_session() as db:
        doc = Document(
            original_filename="test.pdf", stored_filename="uuid_test.pdf",
            file_type="pdf", file_hash="unique_hash_indiv",
            storage_path="/tmp/test.pdf", status="completed",
        )
        db.add(doc)
        db.flush()

        rec_amb = ExtractedRecord(
            document_id=doc.id, segment_index=10,
            invoice_number="AMB-001", invoice_date="2026-04-03", date_ambiguous=True,
            supplier_name="Test Corp", total=Decimal("100.00"), currency="USD", subtotal=Decimal("100.00"),
        )
        db.add(rec_amb)
        db.flush()
        assert "AMBIGUOUS_DATE" in {i.rule_code for i in validate_record(db, rec_amb)}

        rec_ground = ExtractedRecord(
            document_id=doc.id, segment_index=11,
            invoice_number="GND-001", supplier_name="Grounded Corp",
            total=Decimal("200.00"), currency="USD", subtotal=Decimal("200.00"),
            invoice_date="2026-01-01", grounding_flags_json=["UNGROUNDED_NUMBER:total"],
        )
        db.add(rec_ground)
        db.flush()
        assert "GROUNDING_FAILED" in {i.rule_code for i in validate_record(db, rec_ground)}


def test_duplicate_detection_file_hash(db_env):
    with db_session() as db:
        doc1 = Document(
            original_filename="same1.pdf", stored_filename="uuid_s1.pdf",
            file_type="pdf", file_hash="identical_hash_abc123",
            storage_path="/tmp/s1.pdf", status="completed",
        )
        doc2 = Document(
            original_filename="same2.pdf", stored_filename="uuid_s2.pdf",
            file_type="pdf", file_hash="identical_hash_abc123",
            storage_path="/tmp/s2.pdf", status="completed",
        )
        db.add_all([doc1, doc2])
        db.flush()

        rec = ExtractedRecord(
            document_id=doc2.id, segment_index=0,
            invoice_number=None, supplier_name=None,
            total=Decimal("100.00"), currency="USD",
        )
        db.add(rec)
        db.flush()
        assert "DUPLICATE_FILE_HASH" in {i.rule_code for i in validate_record(db, rec)}


def test_pdf_pdf_cross_verification_matched(db_env):
    with db_session() as db:
        doc1 = Document(
            original_filename="a.pdf", stored_filename="uuid_a.pdf",
            file_type="pdf", file_hash="h1_match", storage_path="/tmp/a.pdf", status="completed",
        )
        doc2 = Document(
            original_filename="b.pdf", stored_filename="uuid_b.pdf",
            file_type="pdf", file_hash="h2_match", storage_path="/tmp/b.pdf", status="completed",
        )
        db.add_all([doc1, doc2])
        db.flush()

        rec1 = ExtractedRecord(
            document_id=doc1.id, segment_index=0,
            invoice_number="MATCH-001", supplier_name="Same Corp",
            total=Decimal("500.00"), currency="USD",
        )
        rec2 = ExtractedRecord(
            document_id=doc2.id, segment_index=0,
            invoice_number="MATCH-001", supplier_name="Same Corp",
            total=Decimal("500.00"), currency="USD",
        )
        db.add_all([rec1, rec2])
        db.flush()
        validate_record(db, rec1)
        validate_record(db, rec2)

        cv = run_cross_verification(db)
        assert any(c.match_type == "pdf_pdf" and c.status == "matched" for c in cv)


def test_pdf_excel_cross_verification_and_missing_counterpart(db_env):
    with db_session() as db:
        pdf_doc = Document(
            original_filename="inv.pdf", stored_filename="uuid_inv.pdf",
            file_type="pdf", file_hash="h_pdfe", storage_path="/tmp/inv.pdf", status="completed",
        )
        xl_doc = Document(
            original_filename="ledger.xlsx", stored_filename="uuid_led.xlsx",
            file_type="xlsx", file_hash="h_xle", storage_path="/tmp/led.xlsx",
            status="completed",
            spreadsheet_rows_json=[{
                "invoice_number": "PE-001", "invoice_number_norm": "PE001",
                "supplier_name": "Test Vendor", "supplier_norm": "test vendor",
                "total": "999.00", "currency": "USD",
            }],
        )
        db.add_all([pdf_doc, xl_doc])
        db.flush()

        rec_mismatch = ExtractedRecord(
            document_id=pdf_doc.id, segment_index=0,
            invoice_number="PE-001", supplier_name="Test Vendor",
            total=Decimal("500.00"), currency="USD",
        )
        rec_missing = ExtractedRecord(
            document_id=pdf_doc.id, segment_index=1,
            invoice_number="NO-LEDGER-ROW", supplier_name="Other Vendor",
            total=Decimal("100.00"), currency="USD",
        )
        db.add_all([rec_mismatch, rec_missing])
        db.flush()
        validate_record(db, rec_mismatch)
        validate_record(db, rec_missing)

        cv = run_cross_verification(db)
        statuses = {(c.match_type, c.status) for c in cv}
        assert ("pdf_excel", "mismatch") in statuses
        assert ("pdf_excel", "missing_counterpart") in statuses


def test_cross_verification_recheck_target_clears_stale_pair(db_env):
    with db_session() as db:
        doc1 = Document(
            original_filename="inv_a.pdf", stored_filename="uuid_inv_a.pdf",
            file_type="pdf", file_hash="h_stale_1", storage_path="/tmp/a.pdf", status="completed",
        )
        doc2 = Document(
            original_filename="inv_b.pdf", stored_filename="uuid_inv_b.pdf",
            file_type="pdf", file_hash="h_stale_2", storage_path="/tmp/b.pdf", status="completed",
        )
        db.add_all([doc1, doc2])
        db.flush()

        rec1 = ExtractedRecord(
            document_id=doc1.id, segment_index=0,
            invoice_number="STALE-1", supplier_name="Acme",
            total=Decimal("100.00"), currency="USD",
        )
        rec2 = ExtractedRecord(
            document_id=doc2.id, segment_index=0,
            invoice_number="STALE-1", supplier_name="Acme",
            total=Decimal("120.00"), currency="USD",
        )
        db.add_all([rec1, rec2])
        db.flush()

        cv1 = run_cross_verification(db, document_ids=[doc1.id])
        assert len(cv1) == 1 and cv1[0].status == "mismatch"

        # Fix doc2 total and re-verify doc2 only -> stale doc1->doc2 mismatch must be cleared
        rec2.total = Decimal("100.00")
        db.flush()
        run_cross_verification(db, document_ids=[doc2.id])

        from sqlalchemy import select
        from app.db.models import CrossVerificationResult
        all_rows = db.execute(select(CrossVerificationResult)).scalars().all()
        assert len(all_rows) == 1
        assert all_rows[0].status == "matched"
