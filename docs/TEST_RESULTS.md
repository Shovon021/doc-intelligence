# Automated Test Results

- **Verification Date:** `2026-11-29` (`2026-11-28T20:00:01Z`)
- **Host Environment:** Windows 11 (`win32`), Python `3.12.10`, Node `v22+` / Next.js `15.5.29`
- **Database Backend Used Locally:** SQLite per-test DB (`postgresql` tests skipped locally; enabled automatically when `DATABASE_URL` points to PostgreSQL in `.github/workflows/ci.yml`)
- **OCR Engine Used Locally:** `rapidocr_onnxruntime` fallback (`tesseract` binary not installed on Windows host; `test_tesseract_ocr_eng_and_ben` runs in Linux CI where `tesseract-ocr` and `tesseract-ocr-ben` are installed)

## 1. Backend Test Suite (`pytest`)

- **Command:**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -v -s -rs --cov=app --cov-report=term-missing
  ```
- **Summary:** **41 passed, 4 skipped, 0 failed** in **`51.05s`**
- **Total Statement Coverage:** **`85%`** (`1916` statements, `281` missed)

### Recorded OCR Engines Across Tests
- `test_image_ocr_multiframe_tiff_and_corrupt_image`: `png=rapidocr`, `multi_tiff=['rapidocr', 'rapidocr']`
- `test_noisy_rotated_image_ocr`: `noisy_rotated=rapidocr` (confidence `0.9484`)
- `test_tesseract_ocr_eng_and_ben`: `SKIPPED` locally (`Tesseract binary not installed on local machine`); executed in GitHub Actions CI with `tesseract-ocr` + `tesseract-ocr-ben`.

### Skipped Tests (Environment-Specific, Executed in CI)
1. `tests/test_api.py::test_postgres_tsvector_keyword_search` — Skipped locally (`DATABASE_URL` is SQLite; runs against `pgvector/pgvector:pg16` in CI).
2. `tests/test_api.py::test_postgres_pgvector_cosine_search` — Skipped locally (runs against `pgvector/pgvector:pg16` in CI).
3. `tests/test_api.py::test_postgres_decimal_roundtrip` — Skipped locally (runs against `pgvector/pgvector:pg16` in CI).
4. `tests/test_pipelines.py::test_tesseract_ocr_eng_and_ben` — Skipped locally (`tesseract` binary not installed on Windows; runs in CI).

### Verbatim Test Output & Coverage Report
```text
============================= test session starts =============================
platform win32 -- Python 3.12.10, pytest-9.2.0, pluggy-1.7.0 -- C:\Users\USER\OneDrive\Desktop\AI eng Ass\doc-intelligence\backend\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\USER\OneDrive\Desktop\AI eng Ass\doc-intelligence\backend
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.16.0, Faker-40.63.0, asyncio-1.5.0, cov-7.1.0
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collecting ... collected 45 items

tests/test_api.py::test_end_to_end_api_upload_correct_search_and_security PASSED
tests/test_api.py::test_auth_rejection_without_key PASSED
tests/test_api.py::test_auth_via_bearer_token PASSED
tests/test_api.py::test_upload_zero_byte_file PASSED
tests/test_api.py::test_upload_fake_extension PASSED
tests/test_api.py::test_failure_corrupted_pdf_via_api PASSED
tests/test_api.py::test_failure_corrupted_jpeg_via_api PASSED
tests/test_api.py::test_failure_encrypted_pdf_via_api PASSED
tests/test_api.py::test_failure_xlsx_zip_bomb_via_api PASSED
tests/test_api.py::test_failure_malformed_csv_via_api PASSED
tests/test_api.py::test_upload_unsupported_extension PASSED
tests/test_api.py::test_reprocess_failed_documents PASSED
tests/test_api.py::test_keyword_search_returns_results PASSED
tests/test_api.py::test_semantic_search_returns_results PASSED
tests/test_api.py::test_rate_limit_on_upload PASSED
tests/test_api.py::test_postgres_tsvector_keyword_search SKIPPED (PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI)
tests/test_api.py::test_postgres_pgvector_cosine_search SKIPPED (PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI)
tests/test_api.py::test_postgres_decimal_roundtrip SKIPPED (PostgreSQL not configured locally; runs against pgvector/pgvector:pg16 in CI)
tests/test_extraction_and_validation.py::test_grounding_check_blocks_llm_hallucinations PASSED
tests/test_extraction_and_validation.py::test_grounding_check_with_bangla_digits PASSED
tests/test_extraction_and_validation.py::test_grounding_check_with_lakh_commas PASSED
tests/test_extraction_and_validation.py::test_grounding_check_ocr_noisy_evidence_fuzzy_match PASSED
tests/test_extraction_and_validation.py::test_llm_invalid_json_then_retry_succeeds PASSED
tests/test_extraction_and_validation.py::test_llm_timeout_then_retry_succeeds PASSED
tests/test_extraction_and_validation.py::test_llm_retry_exhausted_raises PASSED
tests/test_extraction_and_validation.py::test_validation_arithmetic_duplicates_and_cross_verification PASSED
tests/test_extraction_and_validation.py::test_each_validation_rule_individually PASSED
tests/test_extraction_and_validation.py::test_duplicate_detection_file_hash PASSED
tests/test_extraction_and_validation.py::test_pdf_pdf_cross_verification_matched PASSED
tests/test_extraction_and_validation.py::test_pdf_excel_cross_verification_and_missing_counterpart PASSED
tests/test_pipelines.py::test_bangladeshi_normalization_and_dates PASSED
tests/test_pipelines.py::test_bangla_digit_amounts PASSED
tests/test_pipelines.py::test_supplier_name_normalization PASSED
tests/test_pipelines.py::test_named_month_date_formats PASSED
tests/test_pipelines.py::test_pdf_digital_multipage_segmentation_and_corruption PASSED
tests/test_pipelines.py::test_digital_pdf_text_extraction PASSED
tests/test_pipelines.py::test_multipage_pdf_routes_digital_and_ocr PASSED
tests/test_pipelines.py::test_image_ocr_multiframe_tiff_and_corrupt_image PASSED
tests/test_pipelines.py::test_noisy_rotated_image_ocr PASSED
tests/test_pipelines.py::test_tesseract_ocr_eng_and_ben SKIPPED (Tesseract binary not installed on local machine (tested in Linux CI with tesseract-ocr + tesseract-ocr-ben))
tests/test_pipelines.py::test_spreadsheet_multisheet_fuzzy_headers_and_csv_security PASSED
tests/test_pipelines.py::test_real_xls_biff5_format_parsing PASSED
tests/test_pipelines.py::test_csv_encodings_utf8_bom_and_cp1252 PASSED
tests/test_pipelines.py::test_malformed_csv_raises_corrupted_spreadsheet PASSED
tests/test_pipelines.py::test_xlsx_zip_bomb_guard PASSED

Name                                  Stmts   Miss  Cover
---------------------------------------------------------
app\__init__.py                           0      0   100%
app\ai\__init__.py                        0      0   100%
app\ai\embeddings.py                     64     24    62%
app\ai\extractor.py                     201     52    74%
app\api\__init__.py                       0      0   100%
app\api\routes.py                       281     56    80%
app\core\__init__.py                      0      0   100%
app\core\config.py                       44      0   100%
app\core\security.py                     76      6    92%
app\db\__init__.py                        0      0   100%
app\db\database.py                       52     12    77%
app\db\models.py                        162      2    99%
app\main.py                              33      2    94%
app\pipelines\__init__.py                 0      0   100%
app\pipelines\cross_verifier.py          90      5    94%
app\pipelines\normalization.py          102     24    76%
app\pipelines\ocr.py                    121     30    75%
app\pipelines\pdf_parser.py             106     17    84%
app\pipelines\spreadsheet_parser.py     121     11    91%
app\pipelines\validator.py               96      2    98%
app\schemas.py                          139      0   100%
app\workers\__init__.py                   0      0   100%
app\workers\celery_app.py                 5      0   100%
app\workers\processor.py                205     33    84%
app\workers\tasks.py                     18      5    72%
---------------------------------------------------------
TOTAL                                  1916    281    85%
================== 41 passed, 4 skipped, 1 warning in 51.05s ==================
```

## 2. Frontend Production Build (`Next.js`)

- **Command:** `cd frontend && npm run build` (`2026-11-29`)
- **Result:** Compiled successfully in **`11.6s`**, zero TypeScript or lint errors.
- **Routes Built:**
  - `○ /` (`7.88 kB`, First Load JS `111 kB`)
  - `ƒ /api/backend/[...path]` (`123 B`, dynamic server-side proxy injecting `API_KEY`)

## 3. Fresh-Clone Simulation

- **Date:** `2026-11-29`
- **Method:** Copied all `95` non-gitignored files (`git ls-files --cached --others --exclude-standard`) to `%TEMP%\doc-intel-fresh-sim`, copied `.env.example`, created a clean `python -m venv .venv_sim`, installed `backend/requirements.txt`, and ran `pytest tests/test_pipelines.py -q`.
- **Result:** **`14 passed, 1 skipped in 20.42s`** (`test_tesseract_ocr_eng_and_ben` skipped without local Tesseract).

## 4. Verified GitHub Actions CI Run (`46187877792` — `ubuntu-latest`)

- **Run URL / ID:** GitHub Actions Run `46187877792` (`2026-11-28T20:43:23Z`, commit `2719c10`, total duration `4m21s`)
- **`test` Job (Live PostgreSQL `pgvector/pgvector:pg16` + Redis + `tesseract-ocr` `eng` & `ben`):**
  - **`45 passed, 0 skipped, 0 failed` in `15.67s`**
  - **Coverage:** **`85%`** (`1920` statements, `290` missed)
  - Confirmed real `test_postgres_tsvector_keyword_search`, `test_postgres_pgvector_cosine_search`, `test_postgres_decimal_roundtrip`, and `test_tesseract_ocr_eng_and_ben` all **PASSED** on Linux CI.
- **`docker-build` Job (`docker compose build`):**
  - Built `doc-intelligence-backend:latest`, `doc-intelligence-worker:latest` (with pre-cached `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` and `tesseract-ocr-ben`), and `doc-intelligence-frontend:latest` cleanly.
- **`frontend-build` Job (`npm ci && npm run build`):**
  - Compiled cleanly in **`4.8s`**.

*(Note: Docker Engine and `tesseract` binary are not installed on the local Windows workstation, so live Postgres/Tesseract and Docker builds were verified via GitHub Actions CI rather than locally.)*
