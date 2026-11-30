# Evaluation Report

- **Live LLM Run Timestamp (UTC):** `2026-11-30T18:54:19.403241+00:00` (`2026-12-01` local)
- **Mode Label:** `LIVE_LLM (groq:openai/gpt-oss-120b)` (`is_live_llm: true`, `prompt_version=v1.0`)
- **Command Run:** `cd backend && .\.venv\Scripts\python.exe evaluation/run_eval.py` *(reading live Groq key from gitignored `backend/.env`)*
- **Cold-Cache Mode:** `true` (`hits=0`, `misses=31`, `cache_hit_rate=0.0%`)

---

## 1. Live LLM Results (`groq` / `openai/gpt-oss-120b`)

### Dataset Composition (`35` Files Total)
| Subset | Count | Source / Labeling |
| :--- | :--- | :--- |
| **Synthetic Dataset** | `30` | `backend/evaluation/generate_dataset.py` (`12` clean digital PDFs, `8` rotated/blurred PNG/JPG scans, `6` planted validation edge cases, `1` Excel ledger, `3` corrupted/0-byte files). |
| **Real Public Samples** | `5` | Downloaded from [`invoice-x/invoice2data`](https://github.com/invoice-x/invoice2data/tree/master/tests/compare) (MIT license) with hand-verified `backend/evaluation/real_samples/real_manifest.json`: `AmazonWebServices.pdf`, `AzureInterior.pdf`, `FlipkartInvoice.pdf`, `QualityHosting.pdf` (2-page German), and `FlipkartInvoice.png` (scanned image). |

### Live Accuracy, Line-Item F1 & Validation P/R
| Metric | Combined (`35` files) | Synthetic (`30` files) | Real Public (`5` files) |
| :--- | :---: | :---: | :---: |
| Valid Document Processing Success Rate | **100.0%** | **100.0%** | **100.0%** (`5/5`) |
| Corrupted File Graceful Rejection Rate | **100.0%** (`3/3`) | **100.0%** (`3/3`) | `N/A` |
| Unexpected Failure Rate | **0.0%** | **0.0%** | **0.0%** |
| **Macro Field Accuracy (Live Groq LLM)** | **86.50%** | **90.86%** | **63.75%** |
| `invoice_number` | `93.33%` | `100.00%` | `60.00%` |
| `invoice_date` | `90.32%` | `100.00%` | `40.00%` |
| `supplier_name` | `80.65%` | `88.46%` | `40.00%` |
| `customer_name` | `90.32%` | `88.46%` | `100.00%` |
| `subtotal` | `80.00%` | `84.62%` | `50.00%` |
| `tax` | `80.00%` | `76.92%` | `100.00%` |
| `total` | `87.10%` | `88.46%` | `80.00%` |
| `currency` | `90.32%` | `100.00%` | `40.00%` |
| **Line-Item Precision / Recall / F1** | **`88.52% / 78.26% / 83.08%`** | `88.46% / 88.46% / 88.46%` | `88.89% / 47.06% / 61.54%` |
| **Validation Precision / Recall / F1** | **`53.33% / 100.0% / 69.57%`** | `50.00% / 100.0% / 66.67%` | `66.67% / 100.0% / 80.00%` |

- **Validation Confusion (Combined Live LLM):** `TP = 8`, `FP = 7`, `FN = 0` (`100.0%` recall on all planted errors + Flipkart tax-inclusive mismatch; `7` false positives are noisy scans and German `QualityHosting.pdf` conservatively flagged `needs_review`).

---

## 2. Offline Heuristic Baseline Comparison (`mock-heuristic` — Not System Accuracy)

Executed earlier on `2026-11-28T19:55:28Z` with `LLM_PROVIDER=mock` (`cold_cache=true`) as an offline regression baseline:

| Metric | Offline Heuristic Baseline | Live Groq (`openai/gpt-oss-120b`) | Delta |
| :--- | :---: | :---: | :---: |
| Combined Macro Field Accuracy | `71.81%` | **`86.50%`** | **`+14.69 pts`** |
| Synthetic Macro Accuracy | `83.15%` | **`90.86%`** | **`+7.71 pts`** |
| Real Public Invoices Macro Accuracy | `10.00%` | **`63.75%`** | **`+53.75 pts`** |
| Combined Line-Item F1 | `66.14%` | **`83.08%`** | **`+16.94 pts`** |
| Combined Validation Precision / Recall | `42.11% / 100.0%` | **`53.33% / 100.0%`** | **`+11.22 pts P`** |

---

## 3. Weakest Fields & Complete Failure / Partial Cases (Live LLM Run)

### Weakest Fields (`openai/gpt-oss-120b` Combined)
1. **`subtotal` (`80.00%`)** and **`tax` (`80.00%`)** — Small-bitmap noisy scans (`scanned_noisy_14..19`) and Flipkart tax-inclusive row totals occasionally omit subtotal/tax under RapidOCR blur.
2. **`supplier_name` (`80.65%`)** — Minor punctuation/spacing OCR typos (`Flowers Martinand Kelly Supplies` vs `Flowers, Martin and Kelly Supplies`) or footer label ambiguity (`AzureInterior.pdf` picked `Global Wholesaler`).

### All Partial-Extraction / Review Cases (`13` files)
- `scanned_noisy_13.jpg`: missed `customer_name` (`None`)
- `scanned_noisy_14.png`: missed `tax` (`None`) → `needs_review` (FP)
- `scanned_noisy_15.jpg`: missed `subtotal`, `tax`, `total` → `needs_review` (FP)
- `scanned_noisy_16.png`: missed `subtotal`, `tax`
- `scanned_noisy_17.jpg`: missed `customer_name`, `subtotal`, `tax`, `total` → `needs_review` (FP)
- `scanned_noisy_18.png`: OCR typo in `supplier_name` → `needs_review` (FP)
- `scanned_noisy_19.jpg`: OCR typo in `supplier_name`, missed `customer_name`, `subtotal`, `tax`, `total` → `needs_review` (FP)
- `scanned_noisy_20.png`: OCR typo in `supplier_name`, missed `tax` → `needs_review` (FP)
- `AmazonWebServices.pdf`: extracted `"August 3 , 2014"` (space before comma) and `"US DOLLARS"` vs normalized `"2014-08-03"` / `"USD"`
- `AzureInterior.pdf`: extracted `supplier_name="Global Wholesaler"` instead of `"Azure Interior"`
- `FlipkartInvoice.pdf`: missed `invoice_date` (`29670869006` VAT/TIN confusion), minor `Pvt. Ltd` dot, `subtotal=None`, `currency="RS"` → `needs_review` (TP)
- `QualityHosting.pdf` (2-page German): `invoice_number='47774'` (Kundennr vs Rechnungsnr), `"7. Mai 2014"`, European comma decimal `34,73` parsed as `3473.00` → `needs_review` (FP)
- `FlipkartInvoice.png`: `invoice_number="#BLR_WFLD20151000982590"` (leading `#`), `Pvt.Ltd`, `subtotal=None`, `currency=None` → `needs_review` (TP)

*(All `12` clean digital PDFs and all `6` planted validation edge cases scored `0` missed fields with `100%` accuracy and `100%` error detection; all `3` corrupted/0-byte inputs failed gracefully.)*

---

## 4. Measured Latency & Scale Benchmarks (`psutil` RSS)

### Live LLM End-to-End Latency (`2026-11-30T18:54:19Z`)
- **Average Digital PDF End-to-End Time (Live Groq):** **`11.2141 sec/doc`**
- **Average Scanned Image End-to-End Time (OpenCV + RapidOCR + Live Groq):** **`13.6588 sec/doc`**
- **Isolated Live LLM Extractor Call (`openai/gpt-oss-120b`, cold cache):** **`9,336.70 ms/invoice`** (`9.34s`, includes Groq free-tier rate-limit pacing)

### 1,000-Page Multi-Invoice PDF — **Parse + Segmentation Only** (`2026-11-28T19:55:28Z`)
- **Command:** `python evaluation/run_eval.py --benchmark-1000`
- **Scope:** Digital PDF page streaming + boundary segmentation (`benchmark_1000p.pdf`, 500 two-page invoices; **no OCR, no LLM**).
- **Detected Invoice Segments:** **`500 / 500`** (`100%` boundary recall)
- **Measured Time & Throughput:** **`0.197 seconds`** (**`5,076.14 pages/sec`**)
- **Measured `psutil` Process RSS Memory:** Baseline **`248.43 MB`** → Peak **`248.68 MB`** (**`+0.25 MB`** RSS delta)

### 50-Page Scanned PDF OCR Throughput (`2026-11-28T19:55:28Z`)
- **Scope:** 50-page raster-only scanned PDF rendered at `200 DPI` through OpenCV preprocessing + `rapidocr_onnxruntime` (**no LLM**).
- **Measured Time & Throughput:** **`245.024 seconds`** (**`0.204 pages/sec`**, **`4.90 sec/page`**)
- **Measured `psutil` Process RSS Memory:** Baseline **`248.79 MB`** → Peak **`286.36 MB`**
- **Extrapolated 1,000-Page Scanned OCR Time *(Extrapolation — single-worker CPU)*:** `1000 / 0.204 ≈` **`81.7 minutes`** *(scales linearly with Celery worker concurrency)*.
