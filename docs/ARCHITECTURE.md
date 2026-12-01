# Architecture & Database Schema

## 1. System Architecture

```mermaid
flowchart LR
    U[Next.js Browser UI] -->|Same-Origin Request| PROXY[Next.js Server Proxy /api/backend]
    PROXY -->|Server-Side X-API-Key| API[FastAPI API Gateway]
    API -->|Stream UUID Files| DISK[(Disk Storage)]
    API -->|Metadata & Checkpoints| PG[(PostgreSQL 16 + pgvector)]
    API -->|Enqueue Job| REDIS[(Redis Broker)]
    REDIS -->|acks_late Task| W[Celery Worker]

    W -->|Page Stream| PDF[PyMuPDF Digital Extractor]
    W -->|Image / Low-Text Page| OCR[OpenCV + Tesseract eng+ben / RapidOCR]
    W -->|XLSX / XLS / CSV| XLS[pandas + openpyxl + xlrd + Fuzzy Mapper]

    PDF --> SEG[Invoice Boundary Segmenter]
    OCR --> SEG
    SEG -->|Cache + Untrusted Text + Retries| LLM[LLM Extractor + Grounding Check]
    LLM --> VAL[Decimal Validation + Dedupe + Cross-Verify]
    VAL --> PG
    VAL -->|384-dim Multilingual MiniLM| PG
```

## 2. Database Schema (Entity-Relationship)

```mermaid
erDiagram
    BATCHES ||--o{ DOCUMENTS : groups
    DOCUMENTS ||--o{ DOCUMENT_PAGES : contains
    DOCUMENTS ||--o{ EXTRACTED_RECORDS : produces
    DOCUMENTS ||--o{ PROCESSING_HISTORY : logs
    DOCUMENTS ||--o{ DOCUMENT_EMBEDDINGS : embeds
    EXTRACTED_RECORDS ||--o{ VALIDATION_ISSUES : flags

    BATCHES {
        string id PK
        string name
        int total_files
        string status
        datetime created_at
    }
    DOCUMENTS {
        string id PK
        string batch_id FK
        string original_filename
        string stored_filename
        string file_type
        string file_hash
        int page_count
        int processed_pages
        string status
        json spreadsheet_rows_json
    }
    DOCUMENT_PAGES {
        string id PK
        string document_id FK
        int page_number
        string extraction_method
        text raw_text
        float ocr_confidence
        string status
        tsvector search_tsv
    }
    EXTRACTED_RECORDS {
        string id PK
        string document_id FK
        int segment_index
        string invoice_number
        string invoice_date
        string supplier_name
        numeric subtotal
        numeric tax
        numeric discount
        numeric shipping
        numeric rounding
        numeric total
        string currency
        json line_items_json
        json source_evidence_json
        json grounding_flags_json
        string dedupe_key
        boolean is_duplicate
        boolean is_verified
        boolean needs_review
    }
    VALIDATION_ISSUES {
        string id PK
        string record_id FK
        string rule_code
        string severity
        string field_name
        text message
        boolean resolved
    }
    CROSS_VERIFICATION_RESULTS {
        string id PK
        string source_document_id FK
        string target_document_id FK
        string match_type
        float match_score
        string status
        json discrepancies_json
    }
```

## 3. Key Design Decisions & Security Controls

1. **Server-Side API Key Proxy (`frontend/src/app/api/backend/[...path]/route.ts`)**: Browser UI requests target the Next.js server route handler, which injects the server-only `API_KEY` env var before forwarding to FastAPI. No API secret is stored in `NEXT_PUBLIC_*` variables or client bundles.
2. **Per-Page Text Storage (`document_pages`)**: Storing text per page rather than a single blob on `documents` keeps row sizes bounded for ~1,000-page PDFs, enables GIN `tsvector` full-text search per page, and supports page-level DB checkpointing so crashed tasks resume from the last completed page.
3. **Programmatic Grounding Check + Bounded LLM Retries**: LLM calls retry transient timeouts and invalid JSON (`LLM_MAX_RETRIES`, default `2`). Every extracted field requires a verbatim `source_evidence` snippet verified against normalized page text (Bangla digits, lakh commas, and `rapidfuzz >= 88%` fuzzy tolerance on noisy OCR labels while enforcing strict numeric matching). Ungrounded fields are nulled and flagged `GROUNDING_FAILED`.
4. **PostgreSQL + `pgvector` Unified Store**: Combines ACID transactions (`NUMERIC(14,2)` Decimal precision), `tsvector` GIN full-text search, and HNSW 384-dim cosine similarity search (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` via FastEmbed ONNX, pre-cached at Docker build time, with deterministic offline hash fallback).
5. **Duplicate Flagging & Race Safety**: `UNIQUE (document_id, segment_index)` prevents worker race duplicates per segment, while indexed `dedupe_key` (`supplier_normalized::invoice_number_norm`) and `file_hash` flag duplicate invoices for human review.
