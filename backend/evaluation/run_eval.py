"""End-to-end evaluation harness: synthetic + real public invoices, cold-cache mode, line-item F1, validation P/R, psutil RSS & OCR throughput benchmarks."""
import argparse
import hashlib
import io
import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil
import pymupdf as fitz
from PIL import Image, ImageDraw
from rapidfuzz import fuzz

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from evaluation.generate_dataset import DATASET_DIR, generate_1000_page_pdf, generate_labeled_dataset  # noqa: E402

REAL_SAMPLES_DIR = Path(__file__).resolve().parent / "real_samples"
FIELDS_TO_EVAL = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency")


def _norm_str(v: Any) -> str:
    return " ".join(str(v or "").strip().lower().split())


def _match_decimal(pred: Any, truth: Any) -> bool:
    if pred is None and truth is None:
        return True
    if pred is None or truth is None:
        return False
    try:
        return abs(Decimal(str(pred)) - Decimal(str(truth))) <= Decimal("0.02")
    except Exception:
        return False


def _score_line_items(pred_items: List[Dict[str, Any]], gt_items: List[Dict[str, Any]]) -> tuple[int, int, int]:
    """Return (tp, fp, fn) matching predicted line items against ground truth using fuzzy description + amount match."""
    if not gt_items and not pred_items:
        return 0, 0, 0
    matched_gt = set()
    tp = 0
    for p in pred_items or []:
        p_desc = _norm_str(p.get("description"))
        p_tot = p.get("total")
        found_idx = None
        for idx, g in enumerate(gt_items):
            if idx in matched_gt:
                continue
            g_desc = _norm_str(g.get("description"))
            desc_ok = (p_desc == g_desc) or (p_desc and g_desc and fuzz.token_sort_ratio(p_desc, g_desc) >= 65)
            tot_ok = _match_decimal(p_tot, g.get("total"))
            if desc_ok and tot_ok:
                found_idx = idx
                break
        if found_idx is not None:
            matched_gt.add(found_idx)
            tp += 1
    fp = max(0, len(pred_items or []) - tp)
    fn = max(0, len(gt_items) - tp)
    return tp, fp, fn


def _generate_scanned_ocr_pdf(out_path: Path, num_pages: int = 50) -> Path:
    """Create a 50-page image-only scanned PDF (no digital text layer) to measure genuine OCR throughput."""
    doc = fitz.open()
    # Pre-render 5 slightly varied invoice page rasters and reuse bytes across 50 pages
    page_pngs: List[bytes] = []
    for variant in range(1, 6):
        img = Image.new("RGB", (1100, 800), color="white")
        draw = ImageDraw.Draw(img)
        lines = [
            f"Supplier: Care Supply Vendor #{variant}",
            "TAX INVOICE",
            f"Invoice No: SCAN-BENCH-{1000 + variant}",
            "Invoice Date: 2026-11-28",
            "Customer: Care Guide BD",
            "Medical Gloves Box 4 x 120.00 480.00",
            "Subtotal: 480.00",
            "Tax: 48.00",
            "Total: 528.00 BDT",
        ]
        y = 50
        for ln in lines:
            draw.text((50, y), ln, fill="black")
            y += 36
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page_pngs.append(buf.getvalue())

    for idx in range(num_pages):
        page = doc.new_page()
        page.insert_image(fitz.Rect(20, 20, 570, 440), stream=page_pngs[idx % len(page_pngs)])
    doc.save(out_path)
    doc.close()
    return out_path


def run_evaluation(benchmark_1000: bool = False, cold_cache: bool = True) -> Dict[str, Any]:
    eval_out_dir = Path(__file__).resolve().parent / "output"
    eval_out_dir.mkdir(parents=True, exist_ok=True)
    eval_db = eval_out_dir / "eval.db"
    if eval_db.exists():
        eval_db.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{eval_db}"
    os.environ["STORAGE_DIR"] = str(eval_out_dir / "storage")
    os.environ["USE_CELERY"] = "false"
    # FastEmbed caches ONNX locally when present, otherwise embeddings.py fails fast to hash fallback
    print("[eval] Initializing evaluation database and pipelines...", file=sys.stderr, flush=True)

    from app.core.config import get_settings
    get_settings.cache_clear()
    settings = get_settings()

    # Determine whether real LLM credentials are set vs mock-heuristic offline baseline
    raw_key = (settings.LLM_API_KEY or "").strip()
    is_live_llm = bool(
        settings.LLM_PROVIDER.lower() != "mock"
        and raw_key
        and "your-llm-api-key" not in raw_key.lower()
    )
    if not is_live_llm:
        os.environ["LLM_PROVIDER"] = "mock"
        get_settings.cache_clear()
        settings = get_settings()

    from sqlalchemy import delete, select
    from app.db.database import db_session, init_db
    from app.db.models import Document, LlmCache, ProcessingHistory
    from app.core.security import validate_magic_bytes
    from app.workers.processor import process_document_pipeline

    init_db()

    # Load synthetic manifest + real public manifest
    synth_manifest = generate_labeled_dataset(DATASET_DIR)
    for item in synth_manifest:
        item["source_dataset"] = "synthetic"
        item["base_dir"] = DATASET_DIR

    real_manifest_path = REAL_SAMPLES_DIR / "real_manifest.json"
    real_manifest: List[Dict[str, Any]] = []
    if real_manifest_path.exists():
        real_manifest = json.loads(real_manifest_path.read_text(encoding="utf-8"))
        for item in real_manifest:
            item["source_dataset"] = "real_public"
            item["base_dir"] = REAL_SAMPLES_DIR

    combined_manifest = synth_manifest + real_manifest

    # Track overall & per-subset stats
    def _empty_bucket():
        return {
            "field_hits": {f: 0 for f in FIELDS_TO_EVAL},
            "field_totals": {f: 0 for f in FIELDS_TO_EVAL},
            "li_tp": 0,
            "li_fp": 0,
            "li_fn": 0,
            "val_tp": 0,
            "val_fp": 0,
            "val_fn": 0,
            "valid_total": 0,
            "valid_succeeded": 0,
            "corrupt_total": 0,
            "corrupt_caught": 0,
        }

    buckets = {
        "combined": _empty_bucket(),
        "synthetic": _empty_bucket(),
        "real_public": _empty_bucket(),
    }

    per_doc_results: List[Dict[str, Any]] = []
    failure_cases: List[Dict[str, Any]] = []
    cache_hits = 0
    cache_misses = 0
    extractor_durations: List[float] = []

    for item in combined_manifest:
        if cold_cache:
            with db_session() as db:
                db.execute(delete(LlmCache))

        fpath = Path(item["base_dir"]) / item["filename"]
        if not fpath.exists():
            continue
        ext = fpath.suffix.lower()
        file_bytes = fpath.read_bytes()
        fhash = hashlib.sha256(file_bytes).hexdigest()
        subset = item["source_dataset"]

        t0 = time.perf_counter()
        sig_ok, sig_err = validate_magic_bytes(fpath, ext)

        with db_session() as db:
            doc = Document(
                original_filename=item["filename"],
                stored_filename=f"{subset}_{item['filename']}",
                file_type=ext.lstrip("."),
                file_hash=fhash,
                file_size_bytes=len(file_bytes),
                storage_path=str(fpath),
                status="queued" if sig_ok else "failed",
                error_code=None if sig_ok else "INVALID_FILE_SIGNATURE",
                error_message=None if sig_ok else sig_err,
            )
            db.add(doc)
            db.flush()
            doc_id = doc.id

        if sig_ok:
            final_status = process_document_pipeline(doc_id)
        else:
            final_status = "failed"
        elapsed = round(time.perf_counter() - t0, 4)

        gt = item.get("ground_truth")
        cat = item["category"]
        is_corrupt = cat == "corrupted"

        for b_key in ("combined", subset):
            b = buckets[b_key]
            if is_corrupt:
                b["corrupt_total"] += 1
                if final_status == "failed":
                    b["corrupt_caught"] += 1
            else:
                b["valid_total"] += 1
                if final_status in {"completed", "needs_review"}:
                    b["valid_succeeded"] += 1

        missed_fields: List[str] = []
        pred_needs_review: Optional[bool] = None

        with db_session() as db:
            hist_rows = db.execute(
                select(ProcessingHistory).where(
                    ProcessingHistory.document_id == doc_id,
                    ProcessingHistory.event_type == "extracted_and_validated",
                )
            ).scalars().all()
            for hr in hist_rows:
                if (hr.details_json or {}).get("llm_cache_hit"):
                    cache_hits += 1
                else:
                    cache_misses += 1

            if gt is not None:
                d = db.get(Document, doc_id)
                rec = d.records[0] if d and d.records else None
                for f in FIELDS_TO_EVAL:
                    if gt.get(f) is None:
                        continue
                    pred = getattr(rec, f, None) if rec else None
                    if f in {"subtotal", "tax", "total"}:
                        hit = _match_decimal(pred, gt[f])
                    else:
                        hit = _norm_str(pred) == _norm_str(gt[f])
                    for b_key in ("combined", subset):
                        buckets[b_key]["field_totals"][f] += 1
                        if hit:
                            buckets[b_key]["field_hits"][f] += 1
                    if not hit:
                        missed_fields.append(f"{f} (expected={gt[f]!r}, got={str(pred) if pred is not None else None!r})")

                # Measure line-item F1
                gt_items = gt.get("line_items") or []
                pred_items = (rec.line_items_json if rec else []) or []
                li_tp, li_fp, li_fn = _score_line_items(pred_items, gt_items)
                for b_key in ("combined", subset):
                    buckets[b_key]["li_tp"] += li_tp
                    buckets[b_key]["li_fp"] += li_fp
                    buckets[b_key]["li_fn"] += li_fn

                # Measure validation precision / recall
                pred_needs_review = bool(rec.needs_review) if rec else True
                exp_needs_review = bool(gt.get("expected_needs_review"))
                for b_key in ("combined", subset):
                    if exp_needs_review and pred_needs_review:
                        buckets[b_key]["val_tp"] += 1
                    elif not exp_needs_review and pred_needs_review:
                        buckets[b_key]["val_fp"] += 1
                    elif exp_needs_review and not pred_needs_review:
                        buckets[b_key]["val_fn"] += 1

                if not is_corrupt and gt.get("line_items") is not None and rec:
                    extractor_durations.append(elapsed)

        if missed_fields or (not is_corrupt and final_status == "failed") or (
            gt is not None and pred_needs_review != bool(gt.get("expected_needs_review"))
        ):
            failure_cases.append(
                {
                    "filename": item["filename"],
                    "source_dataset": subset,
                    "category": cat,
                    "actual_status": final_status,
                    "expected_needs_review": gt.get("expected_needs_review") if gt else None,
                    "actual_needs_review": pred_needs_review,
                    "missed_fields": missed_fields,
                }
            )

        per_doc_results.append(
            {
                "filename": item["filename"],
                "source_dataset": subset,
                "category": cat,
                "expected_status": item["expected_status"],
                "actual_status": final_status,
                "elapsed_sec": elapsed,
                "missed_fields_count": len(missed_fields),
            }
        )

    def _summarize_bucket(b: Dict[str, Any]) -> Dict[str, Any]:
        field_acc = {
            f: round((b["field_hits"][f] / b["field_totals"][f]) * 100, 2) if b["field_totals"][f] else None
            for f in FIELDS_TO_EVAL
        }
        valid_accs = [v for v in field_acc.values() if v is not None]
        macro_acc = round(sum(valid_accs) / max(len(valid_accs), 1), 2)

        li_p = b["li_tp"] / max(b["li_tp"] + b["li_fp"], 1)
        li_r = b["li_tp"] / max(b["li_tp"] + b["li_fn"], 1)
        li_f1 = (2 * li_p * li_r / (li_p + li_r)) if (li_p + li_r) > 0 else 0.0

        val_p = b["val_tp"] / max(b["val_tp"] + b["val_fp"], 1) if (b["val_tp"] + b["val_fp"]) else 0.0
        val_r = b["val_tp"] / max(b["val_tp"] + b["val_fn"], 1) if (b["val_tp"] + b["val_fn"]) else 0.0
        val_f1 = (2 * val_p * val_r / (val_p + val_r)) if (val_p + val_r) > 0 else 0.0

        weakest = sorted(
            [(f, acc) for f, acc in field_acc.items() if acc is not None],
            key=lambda x: x[1],
        )
        return {
            "valid_document_success_rate_pct": round((b["valid_succeeded"] / max(b["valid_total"], 1)) * 100, 2),
            "corrupted_file_graceful_rejection_rate_pct": (
                round((b["corrupt_caught"] / b["corrupt_total"]) * 100, 2) if b["corrupt_total"] else None
            ),
            "unexpected_failure_rate_pct": round(((b["valid_total"] - b["valid_succeeded"]) / max(b["valid_total"], 1)) * 100, 2),
            "field_accuracy_pct": field_acc,
            "macro_extraction_accuracy_pct": macro_acc,
            "weakest_fields": [{"field": f, "accuracy_pct": acc} for f, acc in weakest[:3]],
            "line_items": {
                "tp": b["li_tp"],
                "fp": b["li_fp"],
                "fn": b["li_fn"],
                "precision_pct": round(li_p * 100, 2),
                "recall_pct": round(li_r * 100, 2),
                "f1_pct": round(li_f1 * 100, 2),
            },
            "validation": {
                "tp": b["val_tp"],
                "fp": b["val_fp"],
                "fn": b["val_fn"],
                "precision_pct": round(val_p * 100, 2),
                "recall_pct": round(val_r * 100, 2),
                "f1_pct": round(val_f1 * 100, 2),
            },
        }

    # Measure LLM / Extractor isolated per-invoice latency
    from app.ai.extractor import extract_invoice_with_cache
    sample_seg_text = (
        "Supplier: Care Supply Co\nInvoice No: BENCH-01\nInvoice Date: 2026-11-28\n"
        "Subtotal: 500.00\nTax: 50.00\nTotal: 550.00 USD\n"
    )
    t_ext_0 = time.perf_counter()
    n_ext_runs = 10
    with db_session() as db:
        for i in range(n_ext_runs):
            if cold_cache:
                db.execute(delete(LlmCache))
            extract_invoice_with_cache(db, f"{sample_seg_text}\nRef: {i}")
    avg_extractor_ms = round(((time.perf_counter() - t_ext_0) / n_ext_runs) * 1000, 3)

    benchmark_metrics = None
    ocr_benchmark = None
    if benchmark_1000:
        proc = psutil.Process(os.getpid())

        print("[eval] Running 1,000-page parse+segmentation benchmark...", file=sys.stderr, flush=True)
        big_pdf = eval_out_dir / "benchmark_1000p.pdf"
        generate_1000_page_pdf(big_pdf, num_pages=1000)
        from app.pipelines.pdf_parser import inspect_pdf_metadata, segment_pages_into_invoices, stream_pdf_pages

        rss_before_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
        peak_rss_bytes = proc.memory_info().rss
        t_start = time.perf_counter()
        page_count = inspect_pdf_metadata(big_pdf)
        pages = []
        for idx, p in enumerate(stream_pdf_pages(big_pdf), start=1):
            pages.append(p)
            if idx % 25 == 0:
                peak_rss_bytes = max(peak_rss_bytes, proc.memory_info().rss)
        segments = segment_pages_into_invoices(pages)
        peak_rss_bytes = max(peak_rss_bytes, proc.memory_info().rss)
        t_total = round(time.perf_counter() - t_start, 3)
        peak_rss_mb = round(peak_rss_bytes / (1024 * 1024), 2)

        benchmark_metrics = {
            "scope_label": "parse + segmentation only (digital text pages, no OCR, no LLM)",
            "pages": page_count,
            "detected_invoice_segments": len(segments),
            "parse_and_segment_seconds": t_total,
            "pages_per_second": round(page_count / max(t_total, 0.001), 2),
            "baseline_rss_mb": rss_before_mb,
            "peak_rss_mb": peak_rss_mb,
            "rss_delta_mb": round(peak_rss_mb - rss_before_mb, 2),
        }

        print("[eval] Running 50-page scanned PDF OCR throughput benchmark...", file=sys.stderr, flush=True)
        scanned_pdf = eval_out_dir / "benchmark_50p_scanned.pdf"
        _generate_scanned_ocr_pdf(scanned_pdf, num_pages=50)
        import shutil
        ocr_engine_label = "tesseract" if (settings.OCR_ENGINE in {"auto", "tesseract"} and shutil.which("tesseract")) else "rapidocr_onnxruntime"

        ocr_rss_before = round(proc.memory_info().rss / (1024 * 1024), 2)
        ocr_peak_bytes = proc.memory_info().rss
        t_ocr_start = time.perf_counter()
        ocr_pages = []
        for idx, p in enumerate(stream_pdf_pages(scanned_pdf), start=1):
            ocr_pages.append(p)
            if idx % 5 == 0:
                ocr_peak_bytes = max(ocr_peak_bytes, proc.memory_info().rss)
        t_ocr_total = round(time.perf_counter() - t_ocr_start, 3)
        ocr_peak_mb = round(ocr_peak_bytes / (1024 * 1024), 2)
        ocr_pps = round(len(ocr_pages) / max(t_ocr_total, 0.001), 3)

        ocr_benchmark = {
            "scope_label": "50-page scanned PDF OCR throughput (OpenCV preprocessing + OCR, no LLM)",
            "pages": len(ocr_pages),
            "ocr_engine_used": ocr_engine_label,
            "total_ocr_seconds": t_ocr_total,
            "ocr_pages_per_second": ocr_pps,
            "avg_sec_per_scanned_page": round(t_ocr_total / max(len(ocr_pages), 1), 3),
            "baseline_rss_mb": ocr_rss_before,
            "peak_rss_mb": ocr_peak_mb,
            "extrapolated_1000_page_scanned_ocr_minutes": round((1000.0 / max(ocr_pps, 0.001)) / 60.0, 2),
            "is_1000_page_ocr_extrapolated": True,
        }

    total_calls = cache_hits + cache_misses
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "mode_label": (
            f"LIVE_LLM ({settings.LLM_PROVIDER}:{settings.LLM_MODEL})"
            if is_live_llm
            else "OFFLINE_HEURISTIC_BASELINE_NOT_SYSTEM_ACCURACY"
        ),
        "is_live_llm": is_live_llm,
        "llm_provider": settings.LLM_PROVIDER if is_live_llm else "mock-heuristic",
        "llm_model": settings.LLM_MODEL if is_live_llm else "mock-heuristic",
        "prompt_version": settings.LLM_PROMPT_VERSION,
        "cold_cache": cold_cache,
        "cache_stats": {
            "hits": cache_hits,
            "misses": cache_misses,
            "hit_rate_pct": round((cache_hits / max(total_calls, 1)) * 100, 2),
        },
        "dataset_summary": {
            "total_files": len(combined_manifest),
            "synthetic_files": len(synth_manifest),
            "real_public_files": len(real_manifest),
        },
        "metrics_combined": _summarize_bucket(buckets["combined"]),
        "metrics_synthetic": _summarize_bucket(buckets["synthetic"]),
        "metrics_real_public": _summarize_bucket(buckets["real_public"]),
        "latency": {
            "avg_digital_pdf_sec": round(
                sum(r["elapsed_sec"] for r in per_doc_results if "digital" in r["category"])
                / max(sum(1 for r in per_doc_results if "digital" in r["category"]), 1),
                4,
            ),
            "avg_scanned_image_sec": round(
                sum(r["elapsed_sec"] for r in per_doc_results if "scanned" in r["category"])
                / max(sum(1 for r in per_doc_results if "scanned" in r["category"]), 1),
                4,
            ),
            "avg_extractor_ms_per_invoice": avg_extractor_ms,
            "extractor_timing_note": (
                "Live LLM network latency" if is_live_llm else "Offline regex heuristic only (no LLM network call)"
            ),
        },
        "benchmark_1000_page_parse_segment": benchmark_metrics,
        "benchmark_50_page_scanned_ocr": ocr_benchmark,
        "failure_cases": failure_cases,
        "per_document": per_doc_results,
    }

    (eval_out_dir / "eval_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmark-1000", action="store_true", help="Run 1,000-page parse/segment + 50-page OCR benchmarks")
    parser.add_argument("--warm-cache", action="store_true", help="Allow reusing LLM cache entries across evaluation items")
    args = parser.parse_args()
    run_evaluation(benchmark_1000=args.benchmark_1000, cold_cache=not args.warm_cache)
