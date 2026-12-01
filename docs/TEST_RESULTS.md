# Automated Test Results

- **Latest Local Verification Date:** `2026-12-01`
- **Latest CI Verification Date:** `2026-11-30T19:15:20Z` (GitHub Actions Run `46493195716`, commit `9ab9957`)
- **Host Environment:** Windows 11 (`win32`), Python `3.12.10`, Node `v22+` / Next.js `15.5.29`
- **Database Backend:** SQLite per-test DB locally; live `pgvector/pgvector:pg16` PostgreSQL + Redis in GitHub Actions CI
- **OCR Engine:** `rapidocr_onnxruntime` fallback on Windows; `tesseract-ocr` (`eng` + `ben`) + `rapidocr_onnxruntime` in Linux CI

---

## 1. GitHub Actions CI Run (`46493195716` — `ubuntu-latest`)

All 3 CI jobs passed automatically on push (`commit 9ab9957`):

1. **`test` Job (Live PostgreSQL 16 `pgvector` + Redis + `tesseract-ocr` `eng` & `ben`):**
   - **Result:** **`48 passed, 0 skipped, 0 failed` in `16.21s`**
   - **Coverage:** **`83%`** (`2030` statements, `343` missed)
   - Verified real PostgreSQL `tsvector` keyword search, `pgvector` HNSW cosine search, `Decimal` roundtrip, `Tesseract eng+ben` OCR, `.webp` upload/OCR, BYOK `/api/llm/verify` prefix auto-detection, retry/grounding logic, validation rules, PDF/Excel cross-verification, and security/failure guards.
2. **`frontend-build` Job (`npm ci && npm run build`):**
   - Compiled cleanly in **`5.5s`** with zero TypeScript or lint errors.
3. **`docker-build` Job (`docker compose build`):**
   - Built backend, worker (with pre-cached `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` and `tesseract-ocr-ben`), and frontend images cleanly.

---

## 2. Local Backend Test Suite (`pytest`)

- **Command:**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -v -rs --cov=app --cov-report=term-missing
  ```
- **Summary:** **`45 passed, 4 skipped, 0 failed`** in **`69.93s`** (`83%` statement coverage across `2030` statements).

### Skipped Tests Locally (Environment-Specific — Passed in CI)
1. `tests/test_api.py::test_postgres_tsvector_keyword_search` — Skipped locally (SQLite); **PASSED** in CI against `pgvector:pg16`.
2. `tests/test_api.py::test_postgres_pgvector_cosine_search` — Skipped locally (SQLite); **PASSED** in CI against `pgvector:pg16`.
3. `tests/test_api.py::test_postgres_decimal_roundtrip` — Skipped locally (SQLite); **PASSED** in CI against `pgvector:pg16`.
4. `tests/test_pipelines.py::test_tesseract_ocr_eng_and_ben` — Skipped locally (Tesseract binary not installed on Windows); **PASSED** in Linux CI with `tesseract-ocr` + `tesseract-ocr-ben`.

---

## 3. Local Frontend Production Build (`Next.js`)

- **Command:** `cd frontend && npm run build`
- **Result:** Compiled successfully in **`10.7s`**, zero TypeScript or lint errors.
- **Routes Built:**
  - `○ /` (`11.7 kB`, First Load JS `115 kB`)
  - `ƒ /api/backend/[...path]` (`123 B`, dynamic server-side proxy injecting `API_KEY`)
