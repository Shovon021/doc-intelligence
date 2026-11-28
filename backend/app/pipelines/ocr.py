import io
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageSequence

from app.core.config import get_settings

# Guard against decompression-bomb images
Image.MAX_IMAGE_PIXELS = get_settings().MAX_IMAGE_PIXELS

_rapidocr_instance = None


class CorruptedImageError(Exception):
    pass


@dataclass
class OcrPageResult:
    page_number: int
    text: str
    confidence: float
    engine: str


def _get_rapidocr():
    global _rapidocr_instance
    if _rapidocr_instance is None:
        from rapidocr_onnxruntime import RapidOCR
        _rapidocr_instance = RapidOCR()
    return _rapidocr_instance


def _deskew(gray: np.ndarray) -> np.ndarray:
    """Correct minor scan skew angles (-15 to +15 degrees)."""
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) < 50:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle
    if abs(angle) < 0.5 or abs(angle) > 15.0:
        return gray
    h, w = gray.shape[:2]
    center = (w // 2, h // 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def preprocess_image_for_ocr(image_bytes: bytes) -> np.ndarray:
    """Decode image safely and apply grayscale, denoise, CLAHE contrast boost, and deskewing."""
    try:
        pil_img = Image.open(io.BytesIO(image_bytes))
        pil_img.verify()
        pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Image.DecompressionBombError as exc:
        raise CorruptedImageError(f"Image exceeds maximum pixel safety limit: {exc}") from exc
    except Exception as exc:
        raise CorruptedImageError(f"Corrupted or unreadable image: {exc}") from exc

    arr = np.array(pil_img)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

    # Upscale small/low-DPI images to improve OCR readability
    h, w = gray.shape[:2]
    if max(h, w) < 1200:
        scale = 1200.0 / max(h, w)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    # Denoise + CLAHE contrast boost for poor scan quality
    denoised = cv2.fastNlMeansDenoising(gray, h=10, templateWindowSize=7, searchWindowSize=21)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    deskewed = _deskew(enhanced)
    return deskewed


def _run_tesseract(img_gray: np.ndarray, langs: str) -> Tuple[str, float]:
    data = pytesseract.image_to_data(img_gray, lang=langs, output_type=pytesseract.Output.DICT)
    words = []
    confs = []
    for text, conf in zip(data.get("text", []), data.get("conf", [])):
        t = (text or "").strip()
        if t:
            words.append(t)
        try:
            c = float(conf)
            if c >= 0:
                confs.append(c / 100.0)
        except (ValueError, TypeError):
            pass

    raw_text = pytesseract.image_to_string(img_gray, lang=langs).strip()
    mean_conf = round(sum(confs) / len(confs), 4) if confs else (0.75 if raw_text else 0.0)
    return raw_text, mean_conf


def _run_rapidocr(img_gray: np.ndarray) -> Tuple[str, float]:
    ocr = _get_rapidocr()
    rgb = cv2.cvtColor(img_gray, cv2.COLOR_GRAY2RGB)
    result, _ = ocr(rgb)
    if not result:
        return "", 0.0
    lines = []
    confs = []
    for item in result:
        # RapidOCR returns [box, text, score]
        if len(item) >= 3:
            lines.append(str(item[1]))
            confs.append(float(item[2]))
    mean_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
    return "\n".join(lines).strip(), mean_conf


def run_ocr_on_bytes(image_bytes: bytes, page_number: int = 1) -> OcrPageResult:
    """Run OCR using Tesseract (eng+ben) when available or RapidOCR fallback."""
    settings = get_settings()
    processed = preprocess_image_for_ocr(image_bytes)

    engine_pref = settings.OCR_ENGINE.lower()
    has_tesseract = shutil.which("tesseract") is not None

    if engine_pref == "tesseract" or (engine_pref == "auto" and has_tesseract):
        try:
            text, conf = _run_tesseract(processed, settings.TESSERACT_LANGS)
            return OcrPageResult(page_number=page_number, text=text, confidence=conf, engine="tesseract")
        except Exception:
            if engine_pref == "tesseract":
                raise

    text, conf = _run_rapidocr(processed)
    return OcrPageResult(page_number=page_number, text=text, confidence=conf, engine="rapidocr")


def extract_image_file(file_path: Path) -> List[OcrPageResult]:
    """Extract text from JPG, PNG, or multi-frame TIFF files."""
    ext = file_path.suffix.lower()
    if ext in {".tif", ".tiff"}:
        results: List[OcrPageResult] = []
        try:
            with Image.open(file_path) as img:
                for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
                    buf = io.BytesIO()
                    frame.convert("RGB").save(buf, format="PNG")
                    results.append(run_ocr_on_bytes(buf.getvalue(), page_number=idx))
            return results
        except Image.DecompressionBombError as exc:
            raise CorruptedImageError(f"TIFF exceeds pixel limit: {exc}") from exc
        except Exception as exc:
            raise CorruptedImageError(f"Corrupted TIFF file: {exc}") from exc

    data = file_path.read_bytes()
    return [run_ocr_on_bytes(data, page_number=1)]
