# CareGuide AI-Powered Document Intelligence System

An end-to-end document intelligence platform that ingests multi-format financial documents (`PDF`, `JPG`, `PNG`, `TIFF`, `XLSX`, `XLS`, `CSV`), extracts text digitally or via OCR (`Tesseract eng+ben` + OpenCV / `RapidOCR`), performs grounded LLM structured extraction, validates financial arithmetic and duplicates, runs **PDF-to-PDF** and **PDF-to-Excel/CSV** cross-verification, and exposes keyword & semantic search through a FastAPI backend and Next.js web UI.

## Key Capabilities

- **Multi-Format & Large-Scale Ingestion:**
  - Streams uploads to UUID filenames on disk (blocks path traversal), enforces upload size limits, validates magic-byte signatures, and guards `.xlsx` uploads against zip bombs.
  - Handles digital PDFs (`PyMuPDF`), scanned PDFs, noisy/rotated images (`OpenCV` denoise, CLAHE contrast boost, deskewing + `Tesseract eng+ben` or `RapidOCR` fallback), multi-frame `TIFF`, and multi-sheet `.xlsx`/`.xls`/`.csv` with fuzzy header mapping.
  - Supports 1,000-page digital PDFs via bounded page streaming, page-level DB checkpoints, and invoice-boundary segmentation (`0.197s` parse+segment benchmark; see [Evaluation Report](docs/EVALUATION_REPORT.md) for measured OCR throughput).
- **Grounded AI Extraction:**
  - Extracts header fields (`invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `discount`, `shipping`, `rounding`, `total`, `currency`) and `line_items` using `Decimal` precision, with bounded retries on LLM timeouts or malformed JSON (`LLM_MAX_RETRIES`).
  - **Programmatic Grounding Check:** Every field requires a verbatim `source_evidence` quote verified against normalized document text (Bangla digits `০–৯`, lakh commas `1,00,000`, and fuzzy label matching for noisy OCR while keeping numeric verification strict).
  - LLM responses are cached in `llm_cache` by `SHA-256(model + prompt_version + segment_text)`.
- **Validation & Cross-Verification:**
  - Flags missing required fields, negative numbers, ambiguous dates (`03/04/2026`), line-item math, subtotal/total arithmetic (`±0.02`), and duplicate invoices (`dedupe_key` + `file_hash`).
  - Performs **PDF ↔ PDF** and **PDF ↔ Excel/CSV** cross-verification via normalized invoice numbers and `rapidfuzz` supplier matching.
- **Security & Backend / Frontend Architecture:**
  - FastAPI REST API (`X-API-Key` / Bearer auth, strict CORS, `slowapi` rate limiting, formula-safe CSV export).
  - Next.js App Router UI routes all API traffic through a server-side proxy (`/api/backend/[...path]`) so `API_KEY` stays server-side and is never exposed in `NEXT_PUBLIC_*` client bundles.
  - PostgreSQL 16 + `pgvector` (`tsvector` GIN full-text search + HNSW 384-dim `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` cosine search, pre-cached at Docker build time).

---

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Edit .env to set a strong API_KEY and your LLM_PROVIDER / LLM_API_KEY
docker compose up --build
```

- **Frontend:** http://localhost:3000
- **Backend API & Swagger Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

---

## Local Development Setup (Without Docker)

### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate | Linux/Mac: source .venv/bin/activate
python -m pip install -r requirements.txt
# Optional: create backend/.env for local SQLite + ThreadPool mode:
#   DATABASE_URL=sqlite:///./storage/dev.db
#   USE_CELERY=false
#   API_KEY=change-me-in-production-dev-key
#   LLM_PROVIDER=mock
python -m uvicorn app.main:app --reload --port 8000
```
> Note for locked-down Windows hosts: if Application Control blocks Cython `.pyd` extensions in `sqlalchemy`, install pure-Python wheels via `pip install --force-reinstall --no-binary sqlalchemy "sqlalchemy>=2.0.35,<2.1.0"`.

### Frontend
```bash
cd frontend
npm install
# Server-side proxy forwards /api/backend/* to BACKEND_URL (defaults to http://127.0.0.1:8000)
# Set API_KEY in your shell environment to match the backend API_KEY:
# Windows PowerShell: $env:API_KEY="dev-local-api-key"
npm run dev
```

### Running Tests & Evaluation
```bash
cd backend
python -m pytest -v -s -rs --cov=app --cov-report=term-missing
python evaluation/run_eval.py --benchmark-1000
```
GitHub Actions CI (`.github/workflows/ci.yml`) runs the full `pytest` suite against live PostgreSQL 16 (`pgvector`), Redis, and `tesseract-ocr` (`eng` + `ben`), followed by `docker compose build` and `frontend` production build.

---

## Documentation
- [Architecture & Database Schema](docs/ARCHITECTURE.md)
- [AI Prompts & Disclosure](docs/PROMPTS_AND_AI_DISCLOSURE.md)
- [Automated Test Results](docs/TEST_RESULTS.md)
- [Evaluation Report](docs/EVALUATION_REPORT.md)
