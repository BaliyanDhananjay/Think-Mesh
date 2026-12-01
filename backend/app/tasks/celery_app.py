from celery import Celery

from app.config import get_settings

settings = get_settings()
if not settings.redis_url:
    raise RuntimeError("Set REDIS_URL before starting the Celery worker.")

celery_app = Celery(
    "thinkmesh",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.research_tasks"],
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=5,
    broker_connection_timeout=5,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_soft_time_limit=840,
    task_time_limit=900,
    result_expires=3600,
    # Must exceed the longest task time limit, or Redis redelivers a run that is still going.
    broker_transport_options={"visibility_timeout": 3600},
    beat_schedule={
        "recover-research-jobs": {
            "task": "thinkmesh.reconcile_research",
            "schedule": 60.0,
        },
        "purge-expired-auth-sessions": {
            "task": "thinkmesh.purge_auth_sessions",
            "schedule": 3600.0,
        },
    },
)
