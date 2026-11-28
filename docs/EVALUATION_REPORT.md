# Evaluation Report

> [!WARNING]
> **Offline Heuristic Baseline — Not the System's Accuracy:** No `LLM_API_KEY` was configured in `backend/.env` during this verification pass, so the numbers below reflect `mock-heuristic` (deterministic regex fallback) exercising the real ingestion, OCR, grounding verification, and `Decimal` validation pipeline. Live LLM results remain **pending** below until a real provider key is supplied.

- **Command Run:** `cd backend && .\.venv\Scripts\python.exe evaluation/run_eval.py --benchmark-1000`
- **Run Timestamp (UTC):** `2026-11-28T19:55:28.438393+00:00` (`2026-11-29` local)
- **Mode Label:** `OFFLINE_HEURISTIC_BASELINE_NOT_SYSTEM_ACCURACY`
- **Provider / Model:** `mock-heuristic` / `mock-heuristic` (`prompt_version=v1.0`)
- **Cold-Cache Mode:** `true` (`hits=0`, `misses=31`, `cache_hit_rate=0.0%`)

---

## Live LLM Results: Pending

Live LLM extraction evaluation has **not** been executed because `LLM_API_KEY` is not set in `backend/.env`. No synthetic or mock figures are substituted here. To populate live LLM numbers cleanly:
```bash
# Set LLM_PROVIDER, LLM_API_KEY, and LLM_MODEL in backend/.env, then run:
cd backend
python evaluation/run_eval.py --benchmark-1000
```

---

## 1. Dataset Composition (`35` Files Total)

| Subset | Count | Source / Labeling |
| :--- | :--- | :--- |
| **Synthetic Dataset** | `30` | Generated via `backend/evaluation/generate_dataset.py` (`reportlab` + `Faker` + PIL scan noise + `openpyxl`): `12` clean digital PDFs, `8` rotated/blurred PNG/JPG scans, `6` planted edge cases (`math_mismatch`, `missing_inv`, `ambiguous_date`, `duplicate`), `1` multi-column Excel ledger, `3` corrupted/0-byte files. |
| **Real Public Samples** | `5` | Downloaded from [`invoice-x/invoice2data`](https://github.com/invoice-x/invoice2data/tree/master/tests/compare) (MIT license) with hand-verified ground truth in `backend/evaluation/real_samples/real_manifest.json`: `AmazonWebServices.pdf`, `AzureInterior.pdf`, `FlipkartInvoice.pdf`, `QualityHosting.pdf` (2-page German invoice), and `FlipkartInvoice.png` (scanned image). |

---

## 2. Reliability, Field Extraction Accuracy, Line-Item F1 & Validation P/R (`mock-heuristic` Baseline)

| Metric | Combined (`35` files) | Synthetic (`30` files) | Real Public (`5` files) |
| :--- | :---: | :---: | :---: |
| Valid Document Processing Success Rate | **100.0%** | **100.0%** | **100.0%** (`5/5`) |
| Corrupted File Graceful Rejection Rate | **100.0%** (`3/3`) | **100.0%** (`3/3`) | `N/A` |
| Unexpected Failure Rate | **0.0%** | **0.0%** | **0.0%** |
| **Macro Field Accuracy (Offline Heuristic)** | **71.81%** | **83.15%** | **10.00%** |
| `invoice_number` | `80.00%` | `96.00%` | `0.00%` |
| `invoice_date` | `80.65%` | `92.31%` | `20.00%` |
| `supplier_name` | `64.52%` | `76.92%` | `0.00%` |
| `customer_name` | `74.19%` | `88.46%` | `0.00%` |
| `subtotal` | `66.67%` | `76.92%` | `0.00%` |
| `tax` | `63.33%` | `73.08%` | `0.00%` |
| `total` | `61.29%` | `73.08%` | `0.00%` |
| `currency` | `83.87%` | `88.46%` | `60.00%` |
| **Line-Item Precision / Recall / F1** | `72.41% / 60.87% / 66.14%` | `95.45% / 80.77% / 87.50%` | `0.00% / 0.00% / 0.00%` |
| **Validation Precision / Recall / F1** | `42.11% / 100.0% / 59.26%` | `42.86% / 100.0% / 60.00%` | `40.00% / 100.0% / 57.14%` |

- **Validation Confusion (Combined):** `TP = 8`, `FP = 11`, `FN = 0` (`100.0%` recall on planted errors and Flipkart tax-inclusive mismatch; `11` false positives occur because grounding/missing-field rules conservatively flag `needs_review` whenever `mock-heuristic` fails to extract a field from noisy/un-templated layouts).

---

## 3. Weakest Fields & Complete Failure-Case Log

### Weakest Fields (Combined `mock-heuristic` Baseline)
1. **`total` (`61.29%`)** — Missed on small-font noisy scans and un-templated third-party invoices where total appears on a separate line or after German/non-standard labels (`Total EUR\n34,73`, `Grand Total\n319.00`).
2. **`tax` (`63.33%`)** — Missed on noisy scans (`scanned_noisy_*`) and AWS/Flipkart multi-column tables (`Tax *\n$0.00`, `40.39`).
3. **`supplier_name` (`64.52%`)** — Segmenter prefixes `[Page 1]\n` at line 0 of `seg.text`, so when `Supplier:` header regex misses on noisy scans or un-templated real PDFs, the heuristic line-0 fallback grabs `[Page 1]`.

### Every Recorded Failure / Partial-Extraction Case (`13` files)
1. `scanned_noisy_13.jpg` (synthetic scan): missed `supplier_name`, `customer_name`, `subtotal`, `total` -> flagged `needs_review` (FP).
2. `scanned_noisy_14.png` (synthetic scan): missed `supplier_name`, `tax`, `total` -> flagged `needs_review` (FP).
3. `scanned_noisy_15.jpg` (synthetic scan): missed `invoice_number`, `invoice_date`, `subtotal`, `tax`, `total`, `currency` -> flagged `needs_review` (FP).
4. `scanned_noisy_16.png` (synthetic scan): missed `subtotal`, `tax`, `total` -> flagged `needs_review` (FP).
5. `scanned_noisy_17.jpg` (synthetic scan): missed `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency` -> flagged `needs_review` (FP).
6. `scanned_noisy_18.png` (synthetic scan): missed `invoice_date`, `supplier_name`, `subtotal`, `tax` -> flagged `needs_review` (FP).
7. `scanned_noisy_19.jpg` (synthetic scan): missed `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency` -> flagged `needs_review` (FP).
8. `scanned_noisy_20.png` (synthetic scan): missed `supplier_name`, `tax`, `total` -> flagged `needs_review` (FP).
9. `AmazonWebServices.pdf` (real public): missed 7 fields (`invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`); value labels wrap across newlines in PDF text stream -> flagged `needs_review` (FP).
10. `AzureInterior.pdf` (real public): missed 7 fields (`INV/2023/03/0008` has no `Invoice No:` label; matched intermediate section subtotal `112.00` instead of final `262.90`) -> flagged `needs_review` (FP).
11. `FlipkartInvoice.pdf` (real public): missed 8 fields due to split multi-column table ordering & omitted `₹` glyph in PDF text layer -> flagged `needs_review` (expected `true`, TP).
12. `QualityHosting.pdf` (real public, 2-page German invoice): missed 5 fields (`Rechnungsnr.`, `7. Mai 2014`, German comma decimal `34,73`, etc.) -> flagged `needs_review` (FP).
13. `FlipkartInvoice.png` (real public scan): extracted `2015-10-20` date via OCR, missed 7 other fields under heuristic regex -> flagged `needs_review` (expected `true`, TP).

> [!NOTE]
> All `13` partial-extraction cases stem from the offline `mock-heuristic` regex fallback (`LLM_API_KEY` unset) and PIL bitmap scan rendering, **not** from unhandled pipeline crashes (`0%` crash rate) or unvalidated leakage (`verify_grounding` cleanly nulled invalid numbers and routed every incomplete case to `needs_review`).

---

## 4. Measured Latency & Scale Benchmarks (`psutil` RSS)

### Per-Document & Extractor Latency (`run_eval.py`)
- **Average Digital PDF End-to-End Time:** **`0.0943 sec/doc`**
- **Average Scanned Image End-to-End Time (`RapidOCR`):** **`3.4175 sec/doc`**
- **Extractor Time per Invoice (`mock-heuristic`, cold cache):** **`1.765 ms/invoice`** *(Note: offline regex fallback only; does not include external LLM network RTT).*

### 1,000-Page Multi-Invoice PDF — **Parse + Segmentation Only**
- **Scope:** Digital PDF page streaming + boundary segmentation (`benchmark_1000p.pdf`, 500 two-page invoices; **no OCR, no LLM**).
- **Detected Invoice Segments:** **`500 / 500`** (`100%` boundary recall)
- **Measured Time & Throughput:** **`0.197 seconds`** (**`5,076.14 pages/sec`**)
- **Measured `psutil` Process RSS Memory:** Baseline **`248.43 MB`** → Peak **`248.68 MB`** (**`+0.25 MB`** RSS delta)

### 50-Page Scanned PDF OCR Throughput (Measured)
- **Scope:** 50-page raster-only scanned PDF rendered at `200 DPI` through OpenCV preprocessing + `rapidocr_onnxruntime` (**no LLM**).
- **Measured Time & Throughput:** **`245.024 seconds`** (**`0.204 pages/sec`**, **`4.90 sec/page`**)
- **Measured `psutil` Process RSS Memory:** Baseline **`248.79 MB`** → Peak **`286.36 MB`**
- **Extrapolated 1,000-Page Scanned OCR Time *(Extrapolation — single-worker CPU)*:** `1000 / 0.204 ≈` **`81.7 minutes`** *(can be reduced linearly via Celery worker horizontal concurrency)*.
