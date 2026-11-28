import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Database fixture: uses PostgreSQL when DATABASE_URL env var points to Postgres (e.g. CI),
    and falls back to an isolated per-test SQLite DB locally.
    """
    env_db_url = os.environ.get("DATABASE_URL", "")
    use_pg = env_db_url.startswith("postgresql")

    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)

    if use_pg:
        monkeypatch.setenv("DATABASE_URL", env_db_url)
    else:
        db_file = tmp_path / "test.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")

    monkeypatch.setenv("STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("USE_CELERY", "false")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LLM_RETRY_BACKOFF_SECONDS", "0")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash_fallback")
    monkeypatch.setenv("API_KEY", "test-secret-key")
    monkeypatch.setenv("REQUIRE_AUTH", "true")

    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.db import database
    from app.db.database import Base
    from app.db import models  # noqa: F401
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import sessionmaker

    if use_pg:
        engine = create_engine(env_db_url, pool_pre_ping=True, future=True)
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.drop_all(bind=engine)
    else:
        db_file = tmp_path / "test.db"
        engine = create_engine(
            f"sqlite:///{db_file}",
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    database.engine = engine
    database.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    database.init_db()

    yield tmp_path

    if use_pg:
        engine.dispose()
    get_settings.cache_clear()


@pytest.fixture()
def test_env(db_env: Path):
    """Full API fixture providing TestClient + auth headers + tmp_path with clean rate limiter."""
    from app.core.security import limiter
    from app.main import create_app

    limiter._storage.reset()
    app = create_app()
    with TestClient(app) as client:
        yield client, {"X-API-Key": "test-secret-key"}, db_env
    limiter._storage.reset()


@pytest.fixture()
def pg_db_env(db_env: Path):
    """Exposes (tmp_path, is_postgres) for Postgres-specific capability tests."""
    from app.db.database import is_postgres
    yield db_env, is_postgres()
