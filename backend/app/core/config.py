from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "CareGuide Document Intelligence"
    API_KEY: str = "dev-local-api-key"
    REQUIRE_AUTH: bool = True

    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    MAX_UPLOAD_SIZE_MB: int = 100
    MAX_IMAGE_PIXELS: int = 50_000_000
    MAX_XLSX_UNCOMPRESSED_MB: int = 200
    MAX_XLSX_ENTRIES: int = 5000
    STORAGE_DIR: str = "./storage"

    DATABASE_URL: str = "sqlite:///./storage/dev.db"
    USE_CELERY: bool = False
    REDIS_URL: str = "redis://localhost:6379/0"

    LLM_PROVIDER: str = "openai"  # openai | gemini | anthropic | mock
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_PROMPT_VERSION: str = "v1.0"
    LLM_MAX_CONCURRENCY: int = 4
    LLM_TIMEOUT_SECONDS: int = 45
    LLM_MAX_RETRIES: int = 2
    LLM_RETRY_BACKOFF_SECONDS: float = 0.5

    EMBEDDING_PROVIDER: str = "local_fastembed"  # local_fastembed | openai | gemini | hash_fallback
    EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    EMBEDDING_DIM: int = 384

    OCR_ENGINE: str = "auto"  # auto | tesseract | rapidocr
    TESSERACT_LANGS: str = "eng+ben"
    PDF_CHUNK_SIZE: int = 20

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def storage_path(self) -> Path:
        p = Path(self.STORAGE_DIR).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
