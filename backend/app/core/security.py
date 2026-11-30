import hmac
import re
import uuid
import zipfile
from pathlib import Path
from typing import Optional, Tuple

from fastapi import Header, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import get_settings

limiter = Limiter(key_func=get_remote_address)

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".xlsx", ".xls", ".csv"}

MAGIC_SIGNATURES = {
    ".pdf": [b"%PDF-"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".tif": [b"II*\x00", b"MM\x00*"],
    ".tiff": [b"II*\x00", b"MM\x00*"],
    ".xlsx": [b"PK\x03\x04", b"PK\x05\x06"],
    ".xls": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
}

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def verify_api_key(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
) -> str:
    """Authenticate requests via X-API-Key or Bearer token using constant-time comparison."""
    settings = get_settings()
    if not settings.REQUIRE_AUTH:
        return "anonymous"

    token = x_api_key
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()

    if not token or not hmac.compare_digest(token.encode("utf-8"), settings.API_KEY.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API credentials",
        )
    return "authenticated"


def sanitize_original_filename(filename: str) -> str:
    """Strip directory components and dangerous characters for display metadata only."""
    base = Path(filename or "upload").name
    cleaned = re.sub(r"[^A-Za-z0-9._\-\u0980-\u09FF ]+", "_", base).strip()
    return cleaned[:200] or "upload"


def build_uuid_storage_path(extension: str) -> Tuple[str, Path]:
    """Generate a collision-free UUID filename inside storage dir to block path traversal."""
    settings = get_settings()
    safe_ext = extension.lower() if extension.lower() in ALLOWED_EXTENSIONS else ""
    stored_name = f"{uuid.uuid4().hex}{safe_ext}"
    target = (settings.storage_path / stored_name).resolve()
    if settings.storage_path not in target.parents:
        raise ValueError("Unsafe storage path resolution")
    return stored_name, target


def validate_magic_bytes(file_path: Path, extension: str) -> Tuple[bool, Optional[str]]:
    """Validate file header magic bytes match the claimed extension."""
    ext = extension.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Unsupported file extension: {ext}"

    if not file_path.exists() or file_path.stat().st_size == 0:
        return False, "File is empty (0 bytes)"

    with open(file_path, "rb") as f:
        header = f.read(16)

    if ext == ".csv":
        # Ensure it's not a binary executable/archive pretending to be CSV
        if b"\x00" in header or header.startswith((b"PK\x03\x04", b"%PDF-", b"\x89PNG", b"\xff\xd8\xff")):
            return False, "File content does not match CSV text format"
        return True, None

    if ext == ".webp":
        if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            return True, None
        return False, "File header signature does not match WebP (RIFF/WEBP) format"

    expected = MAGIC_SIGNATURES.get(ext, [])
    if any(header.startswith(sig) for sig in expected):
        return True, None
    return False, f"File header signature does not match {ext} format"


def guard_xlsx_zip_bomb(file_path: Path) -> Tuple[bool, Optional[str]]:
    """Inspect ZIP archive entries inside .xlsx before openpyxl loads it into memory."""
    settings = get_settings()
    max_uncompressed = settings.MAX_XLSX_UNCOMPRESSED_MB * 1024 * 1024
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > settings.MAX_XLSX_ENTRIES:
                return False, f"XLSX archive has too many entries ({len(infos)})"
            total_size = sum(info.file_size for info in infos)
            if total_size > max_uncompressed:
                return False, f"XLSX uncompressed size ({total_size} bytes) exceeds safety limit"
            for info in infos:
                if ".." in info.filename or info.filename.startswith(("/", "\\")):
                    return False, "Unsafe path entry detected inside XLSX archive"
        return True, None
    except zipfile.BadZipFile:
        return False, "Corrupted XLSX archive"


def escape_spreadsheet_cell(value: object) -> str:
    """Prevent CSV/Excel formula injection (DDE/macro execution) on exported cells."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(FORMULA_PREFIXES):
        return f"'{text}"
    return text
