import hashlib
import math
import os
from typing import List

from app.core.config import get_settings

_fastembed_model = None
_fastembed_unavailable = False


def _get_fastembed_model():
    global _fastembed_model, _fastembed_unavailable
    if _fastembed_unavailable:
        raise RuntimeError("FastEmbed model unavailable in offline mode")
    if _fastembed_model is None:
        try:
            from fastembed import TextEmbedding
            settings = get_settings()
            cache_dir = os.environ.get("FASTEMBED_CACHE_PATH") or None
            _fastembed_model = TextEmbedding(model_name=settings.EMBEDDING_MODEL, cache_dir=cache_dir)
        except Exception:
            _fastembed_unavailable = True
            raise
    return _fastembed_model


def _deterministic_hash_embedding(text: str, dim: int = 384) -> List[float]:
    """Offline fallback deterministic trigram/token projection vector when local model isn't available."""
    vec = [0.0] * dim
    tokens = text.lower().split()
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
        # Character n-grams for fuzzy/Bangla resilience
        for i in range(max(0, len(tok) - 2)):
            tri = tok[i : i + 3]
            td = hashlib.md5(tri.encode("utf-8")).digest()
            tidx = int.from_bytes(td[:4], "little") % dim
            vec[tidx] += 0.5
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def embed_text(text: str, is_query: bool = False) -> List[float]:
    """Generate a fixed 384-dim multilingual embedding using FastEmbed ONNX or safe fallback."""
    settings = get_settings()
    clean = (text or "").strip()
    if not clean:
        return [0.0] * settings.EMBEDDING_DIM

    provider = settings.EMBEDDING_PROVIDER.lower()
    if provider == "local_fastembed":
        try:
            model = _get_fastembed_model()
            if "e5" in settings.EMBEDDING_MODEL.lower():
                text_in = f"query: {clean}" if is_query else f"passage: {clean[:4000]}"
            else:
                text_in = clean[:4000]
            vectors = list(model.embed([text_in]))
            if vectors:
                return [float(x) for x in vectors[0][: settings.EMBEDDING_DIM]]
        except Exception:
            pass

    return _deterministic_hash_embedding(clean, dim=settings.EMBEDDING_DIM)


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
