import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple

BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

CURRENCY_MAP = {
    "৳": "BDT",
    "টাকা": "BDT",
    "tk": "BDT",
    "taka": "BDT",
    "bdt": "BDT",
    "$": "USD",
    "us$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "₹": "INR",
    "inr": "INR",
}

COMPANY_SUFFIXES = re.compile(
    r"\b(ltd\.?|limited|inc\.?|incorporated|corp\.?|corporation|llc|llp|pvt\.?|private|co\.?|company)\b",
    re.IGNORECASE,
)


def bangla_to_ascii_digits(text: str) -> str:
    """Convert Bangla numerals (০-৯) to ASCII digits (0-9)."""
    return text.translate(BANGLA_DIGITS)


def normalize_currency(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip().lower()
    if cleaned in CURRENCY_MAP:
        return CURRENCY_MAP[cleaned]
    for token, code in CURRENCY_MAP.items():
        if token in cleaned:
            return code
    upper = raw.strip().upper()
    if re.fullmatch(r"[A-Z]{3}", upper):
        return upper
    return raw.strip().upper()[:16]


def parse_decimal_amount(raw: object) -> Optional[Decimal]:
    """Parse numeric amounts including Bangla digits, lakh commas (1,00,000.50), and currency symbols."""
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw.quantize(Decimal("0.01"))
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and (raw != raw):  # NaN guard
            return None
        return Decimal(str(raw)).quantize(Decimal("0.01"))

    s = bangla_to_ascii_digits(str(raw)).strip()
    if not s:
        return None

    # Handle accounting negative format: (1,250.00)
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()

    # Strip currency tokens and spaces
    s = re.sub(r"(?i)\b(bdt|usd|eur|gbp|inr|taka|tk)\b", "", s)
    s = s.replace("৳", "").replace("$", "").replace("€", "").replace("£", "").replace("₹", "")
    s = s.replace(",", "").replace(" ", "").strip()

    if not s or not re.fullmatch(r"[-+]?\d+(\.\d+)?", s):
        return None

    try:
        val = Decimal(s)
        if negative:
            val = -val
        return val.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_date_with_ambiguity(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    """
    Parse date into ISO YYYY-MM-DD and detect ambiguous DD/MM vs MM/DD dates (e.g., 03/04/2026).
    Returns (iso_date_or_raw, is_ambiguous).
    """
    if not raw:
        return None, False
    s = bangla_to_ascii_digits(raw).strip()
    if not s:
        return None, False

    # Already ISO YYYY-MM-DD
    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", s):
        parts = re.split(r"[-/]", s)
        try:
            dt = datetime(int(parts[0]), int(parts[1]), int(parts[2]))
            return dt.strftime("%Y-%m-%d"), False
        except ValueError:
            return s, False

    # Slash or dash numeric: A/B/YYYY
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})", s)
    if m:
        first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        ambiguous = (1 <= first <= 12) and (1 <= second <= 12) and (first != second)
        # Prefer DD/MM/YYYY for South Asian / international invoices when valid
        day, month = (first, second) if first <= 31 and second <= 12 else (second, first)
        if first > 12 and second <= 12:
            day, month, ambiguous = first, second, False
        elif second > 12 and first <= 12:
            month, day, ambiguous = first, second, False
        try:
            dt = datetime(year, month, day)
            return dt.strftime("%Y-%m-%d"), ambiguous
        except ValueError:
            return s, True

    # Named months: 15 Nov 2026, Nov 15, 2026, 15-Nov-2026
    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%Y-%m-%d"), False
        except ValueError:
            continue

    return s, False


def normalize_supplier_name(name: Optional[str]) -> str:
    if not name:
        return ""
    s = bangla_to_ascii_digits(name).lower()
    s = COMPANY_SUFFIXES.sub(" ", s)
    s = re.sub(r"[^a-z0-9\u0980-\u09ff]+", " ", s)
    return " ".join(s.split())


def normalize_invoice_number(inv_no: Optional[str]) -> str:
    if not inv_no:
        return ""
    s = bangla_to_ascii_digits(inv_no).upper().strip()
    return re.sub(r"[^A-Z0-9]+", "", s)


def normalize_text_for_grounding(text: str) -> str:
    """Normalize text for deterministic grounding verification (casefold, Bangla digits, whitespace, commas)."""
    s = bangla_to_ascii_digits(text).lower()
    s = re.sub(r"\s+", " ", s)
    return s.strip()
