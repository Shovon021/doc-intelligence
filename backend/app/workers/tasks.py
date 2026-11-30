from typing import Optional
from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.workers.celery_app import celery_app
from app.workers.processor import process_document_pipeline


@celery_app.task(
    bind=True,
    name="app.workers.tasks.process_document_task",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=3,
)
def process_document_task(self, document_id: str) -> str:
    return process_document_pipeline(document_id)


def enqueue_document_processing(
    document_id: str,
    background_tasks: Optional[BackgroundTasks] = None,
    llm_override: Optional[dict] = None,
) -> str:
    """Dispatch document job via Celery/Redis in production or FastAPI BackgroundTasks locally."""
    settings = get_settings()
    if settings.USE_CELERY and not (llm_override and llm_override.get("api_key")):
        task = process_document_task.delay(document_id)
        return str(task.id)
    if background_tasks is not None:
        background_tasks.add_task(process_document_pipeline, document_id, llm_override=llm_override)
        return "local-background"
    process_document_pipeline(document_id, llm_override=llm_override)
    return "local-sync"
