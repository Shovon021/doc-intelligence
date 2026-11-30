# CareGuide AI-Powered Document Intelligence System

> **In Plain English:** Manually typing invoices, receipts, phone photos, and spreadsheets into accounting software is slow and error-prone. This web application **reads them automatically**, **checks the math and spots duplicates**, lets a human **verify or fix any flagged item side-by-side**, and exports clean spreadsheet-ready data.

---

## How It Works (For Non-Technical Reviewers)

1. **Upload Any Mix of Financial Files:** Drag and drop digital PDFs, scanned/noisy images (`JPG`, `PNG`, `TIFF`, `WEBP`), or spreadsheets (`Excel .xlsx/.xls`, `CSV`) — from a single receipt up to a **1,000-page PDF**.
2. **Automatic Reading & AI Extraction:**
   - Reads text from PDFs, runs image cleanup + OCR (English & Bangla) on scanned photos, and maps columns from Excel sheets.
   - An AI model extracts **Invoice Number, Date, Supplier, Customer, Subtotal, Tax, Discount, Shipping, Total, Currency, and individual Line Items**.
   - **No AI Guessing Rule:** Every extracted value must match real quoted text inside the document — if it is unreadable or missing, the system leaves it blank and flags it for review instead of making up numbers.
3. **Automatic Math, Duplicate & Ledger Checks:**
   - Verifies `Quantity × Unit Price = Line Total` and `Subtotal + Tax − Discount + Shipping = Grand Total`.
   - Flags duplicate invoices, suspicious negative amounts, ambiguous dates (`03/04/2026`), and mismatches between **PDF invoices and Excel master ledgers**.
4. **Visual Side-by-Side Review, Search & Safe Export:**
   - Open any file with **Inspect** to zoom in on the original image/PDF (or Excel table) on the left while editing header fields and **line items** on the right.
   - Search across all uploaded documents by **exact keywords** or **meaning (semantic search)**, check **PDF ↔ Excel Cross-Verification**, and download an Excel-safe CSV (`Safe CSV Export`).
   - **Plug-and-Play AI Key Bar:** Works out of the box with a free **Groq** key (`openai/gpt-oss-120b` default) or lets you paste any free/paid key (**Groq, Gemini, OpenRouter, xAI Grok, OpenAI, Claude**) with automatic provider detection and live verification.

---

## Live Performance & Verified Results

*(All numbers below were directly measured on the live system — see [Evaluation Report](docs/EVALUATION_REPORT.md) and [Automated Test Results](docs/TEST_RESULTS.md).)*

| What Was Measured | Real Measured Result |
| :--- | :--- |
| **Overall Field Accuracy (`groq:openai/gpt-oss-120b`, 35 files)** | **`86.50%`** (`90.86%` synthetic / `63.75%` real public invoices) |
| **Clean Digital Invoices & Edge-Case Math Tests** | **`100%`** field accuracy & **`100%`** error detection (`TP=8, FN=0`) |
| **Corrupted / 0-Byte / Unsupported Files Rejected Safely** | **`100%`** (`3/3` failed gracefully, `0` crashes) |
| **Line-Item Extraction (F1 Score)** | **`83.08%`** (`88.52%` precision) |
| **1,000-Page PDF Streaming & Splitting** | **`0.197 seconds`** (`500/500` invoice segments, `+0.25 MB` RAM) |
| **Automated Test Suite (GitHub Actions CI — PostgreSQL + Tesseract)** | **`48 passed, 0 failed`** (`83%` backend coverage + Next.js & Docker builds) |

---

## Documentation & Deliverables

| Deliverable | File |
| :--- | :--- |
| **System Architecture & Database Schema** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| **Measured Accuracy & Speed Evaluation** | [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md) |
| **Automated Tests & CI Verification** | [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) |
| **AI Prompts & AI Usage Disclosure** | [docs/PROMPTS_AND_AI_DISCLOSURE.md](docs/PROMPTS_AND_AI_DISCLOSURE.md) |

---

## Quick Start (Technical Setup)

### Option 1: One-Command Docker Start (Recommended)
```bash
cp .env.example .env
# Edit .env to set a strong API_KEY and your LLM_PROVIDER / LLM_API_KEY (e.g. Groq free key)
docker compose up --build
```
- **Web App:** `http://localhost:3000`
- **API & Interactive Swagger Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`

### Option 2: Local Development (Without Docker)

#### Backend (FastAPI + SQLite/PostgreSQL)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/Mac: source .venv/bin/activate
python -m pip install -r requirements.txt
# Configure backend/.env (see .env.example; use USE_CELERY=false and sqlite:///./storage/dev.db for local dev without Redis/Docker)
python -m uvicorn app.main:app --reload --port 8000
```

#### Frontend (Next.js App Router)
```bash
cd frontend
npm install
# Windows PowerShell: $env:API_KEY="dev-local-api-key" ; $env:BACKEND_URL="http://127.0.0.1:8000"
npm run dev
```
> All browser requests pass through Next.js (`/api/backend/[...path]`), keeping `API_KEY` strictly on the server rather than exposing it in client JavaScript bundles.

### Running Tests & Evaluation
```bash
cd backend
python -m pytest -v -rs --cov=app --cov-report=term-missing
python evaluation/run_eval.py
```

---

## Hosting as a 1-Click Public Live Link (Optional)

Because this is a full-stack AI app (Next.js UI + Python FastAPI OCR/LLM backend + database), static-only hosts like GitHub Pages cannot run the backend directly. To share a **1-click live URL** for free:
- **Recommended Free Setup:** Deploy `backend/` as a **Hugging Face Docker Space** (16 GB RAM free tier, zero credit card, `USE_CELERY=false`, `LLM_PROVIDER=groq`) and deploy `frontend/` to **Vercel** (free tier) with `BACKEND_URL` and `API_KEY` set in Vercel environment variables.
