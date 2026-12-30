from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from backend.app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "cbam_compliance",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["backend.app.scheduler.tasks"],
)

celery_app.conf.update(
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_always_eager=settings.celery_task_always_eager,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    beat_schedule={
        # Run Tier-2 precursor chase loop during IST business hours (Mon-Sat, 09:30-19:30 IST)
        "tier2-precursor-chase-ist-morning": {
            "task": "cbam.chase_pending_precursors",
            "schedule": crontab(hour=10, minute=0, day_of_week="1-6"),
        },
        "tier2-precursor-chase-ist-afternoon": {
            "task": "cbam.chase_pending_precursors",
            "schedule": crontab(hour=15, minute=30, day_of_week="1-6"),
        },
    },
)
