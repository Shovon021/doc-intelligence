import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import chardet
import pandas as pd
from rapidfuzz import fuzz, process

from app.core.security import guard_xlsx_zip_bomb
from app.pipelines.normalization import (
    normalize_currency,
    normalize_invoice_number,
    normalize_supplier_name,
    parse_date_with_ambiguity,
    parse_decimal_amount,
)


class CorruptedSpreadsheetError(Exception):
    pass


CANONICAL_HEADER_SYNONYMS: Dict[str, List[str]] = {
    "invoice_number": ["invoice number", "invoice no", "inv no", "inv #", "invoice #", "bill no", "doc no", "voucher no"],
    "invoice_date": ["invoice date", "date", "bill date", "inv date", "issued date"],
    "supplier_name": ["supplier", "supplier name", "vendor", "vendor name", "seller", "merchant", "from"],
    "customer_name": ["customer", "customer name", "client", "buyer", "bill to"],
    "subtotal": ["subtotal", "sub total", "net amount", "amount before tax"],
    "tax": ["tax", "vat", "gst", "tax amount", "vat amount"],
    "discount": ["discount", "disc"],
    "shipping": ["shipping", "freight", "delivery"],
    "total": ["total", "grand total", "invoice total", "amount", "total amount", "net payable"],
    "currency": ["currency", "curr", "ccy"],
}


@dataclass
class ParsedSpreadsheetSheet:
    sheet_name: str
    sheet_index: int
    raw_text: str
    rows: List[Dict[str, Any]]


def map_ledger_columns(headers: List[str], threshold: int = 75) -> Dict[str, str]:
    """Fuzzy-map arbitrary Excel/CSV column headers to canonical invoice fields."""
    mapping: Dict[str, str] = {}
    used_headers = set()

    # Build flat candidate list
    candidates: List[tuple[str, str]] = []
    for canonical, syns in CANONICAL_HEADER_SYNONYMS.items():
        for syn in syns:
            candidates.append((syn, canonical))

    syn_strings = [c[0] for c in candidates]
    for raw_h in headers:
        clean_h = str(raw_h).strip().lower()
        if not clean_h:
            continue
        match = process.extractOne(clean_h, syn_strings, scorer=fuzz.token_sort_ratio)
        if match and match[1] >= threshold:
            matched_syn, _score, idx = match
            canonical = candidates[idx][1]
            if canonical not in mapping and raw_h not in used_headers:
                mapping[canonical] = str(raw_h)
                used_headers.add(raw_h)

    return mapping


def _dataframe_to_canonical_rows(df: pd.DataFrame, sheet_name: str) -> List[Dict[str, Any]]:
    df = df.dropna(how="all")
    if df.empty:
        return []
    df.columns = [str(c).strip() for c in df.columns]
    col_map = map_ledger_columns(list(df.columns))

    rows: List[Dict[str, Any]] = []
    for row_idx, (_, series) in enumerate(df.iterrows(), start=1):
        raw_dict = {str(k): (None if pd.isna(v) else str(v).strip()) for k, v in series.items()}
        canonical: Dict[str, Any] = {
            "sheet_name": sheet_name,
            "row_number": row_idx,
            "raw": raw_dict,
        }
        for field, col_name in col_map.items():
            val = raw_dict.get(col_name)
            if field in {"subtotal", "tax", "discount", "shipping", "total"}:
                dec = parse_decimal_amount(val)
                canonical[field] = str(dec) if dec is not None else None
            elif field == "invoice_date":
                iso_date, ambiguous = parse_date_with_ambiguity(val)
                canonical["invoice_date"] = iso_date
                canonical["date_ambiguous"] = ambiguous
            elif field == "currency":
                canonical["currency"] = normalize_currency(val)
            else:
                canonical[field] = val

        canonical["invoice_number_norm"] = normalize_invoice_number(canonical.get("invoice_number"))
        canonical["supplier_norm"] = normalize_supplier_name(canonical.get("supplier_name"))
        rows.append(canonical)

    return rows


def _rows_to_text(sheet_name: str, df: pd.DataFrame) -> str:
    if df.empty:
        return f"[Sheet: {sheet_name}] (empty)"
    lines = [f"[Sheet: {sheet_name}]", "Columns: " + " | ".join(str(c) for c in df.columns)]
    for idx, (_, row) in enumerate(df.iterrows(), start=1):
        vals = [f"{col}: {'' if pd.isna(val) else val}" for col, val in row.items()]
        lines.append(f"Row {idx}: " + " ; ".join(vals))
    return "\n".join(lines)


def parse_spreadsheet_file(file_path: Path) -> List[ParsedSpreadsheetSheet]:
    """Parse XLSX, XLS, and CSV files across all sheets with zip-bomb and encoding guards."""
    ext = file_path.suffix.lower()

    if ext == ".xlsx":
        ok, err = guard_xlsx_zip_bomb(file_path)
        if not ok:
            raise CorruptedSpreadsheetError(err or "Unsafe or corrupted XLSX file")
        try:
            sheets: List[ParsedSpreadsheetSheet] = []
            with pd.ExcelFile(file_path, engine="openpyxl") as excel:
                for idx, sheet_name in enumerate(excel.sheet_names, start=1):
                    df = pd.read_excel(excel, sheet_name=sheet_name, dtype=str)
                    sheets.append(
                        ParsedSpreadsheetSheet(
                            sheet_name=str(sheet_name),
                            sheet_index=idx,
                            raw_text=_rows_to_text(str(sheet_name), df),
                            rows=_dataframe_to_canonical_rows(df, str(sheet_name)),
                        )
                    )
            return sheets
        except Exception as exc:
            raise CorruptedSpreadsheetError(f"Failed to parse XLSX: {exc}") from exc

    if ext == ".xls":
        try:
            sheets = []
            with pd.ExcelFile(file_path, engine="xlrd") as excel:
                for idx, sheet_name in enumerate(excel.sheet_names, start=1):
                    df = pd.read_excel(excel, sheet_name=sheet_name, dtype=str)
                    sheets.append(
                        ParsedSpreadsheetSheet(
                            sheet_name=str(sheet_name),
                            sheet_index=idx,
                            raw_text=_rows_to_text(str(sheet_name), df),
                            rows=_dataframe_to_canonical_rows(df, str(sheet_name)),
                        )
                    )
            return sheets
        except Exception as exc:
            raise CorruptedSpreadsheetError(f"Failed to parse XLS: {exc}") from exc

    if ext == ".csv":
        raw_bytes = file_path.read_bytes()
        if not raw_bytes.strip():
            raise CorruptedSpreadsheetError("CSV file is empty")
        if b"\x00" in raw_bytes:
            raise CorruptedSpreadsheetError("CSV contains binary null bytes")
        detected = chardet.detect(raw_bytes[:65536])
        encoding = detected.get("encoding") or "utf-8"
        try:
            text_sample = raw_bytes[:8192].decode(encoding, errors="replace")
            try:
                dialect = csv.Sniffer().sniff(text_sample, delimiters=",;\t|")
                sep = dialect.delimiter
            except csv.Error:
                sep = ","
            df = pd.read_csv(file_path, encoding=encoding, sep=sep, dtype=str, on_bad_lines="error")
            if df.empty and len(df.columns) == 0:
                raise CorruptedSpreadsheetError("CSV contains no parseable columns")
            return [
                ParsedSpreadsheetSheet(
                    sheet_name="CSV",
                    sheet_index=1,
                    raw_text=_rows_to_text("CSV", df),
                    rows=_dataframe_to_canonical_rows(df, "CSV"),
                )
            ]
        except CorruptedSpreadsheetError:
            raise
        except Exception as exc:
            raise CorruptedSpreadsheetError(f"Failed to parse CSV: {exc}") from exc

    raise CorruptedSpreadsheetError(f"Unsupported spreadsheet extension: {ext}")
