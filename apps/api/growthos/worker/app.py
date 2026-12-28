"""Celery wiring. Work is acknowledged only after it finishes, and every job tolerates redelivery."""
import uuid

from celery import Celery
from celery.schedules import crontab

from growthos.config import get_settings
from growthos.worker.jobs import JOBS, for_every_org

celery = Celery("growthos", broker=get_settings().redis_url)
celery.conf.update(
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1, task_ignore_result=True, timezone="Asia/Kolkata",
    task_time_limit=3600, broker_transport_options={"visibility_timeout": 7200}, broker_connection_retry_on_startup=True,
    task_publish_retry_policy={"max_retries": 1},
    beat_schedule={
        "tick": {"task": "growthos.every", "schedule": 15.0, "args": ["tick"], "options": {"expires": 14}},
        "recover": {"task": "growthos.every", "schedule": 60.0, "args": ["recover"], "options": {"expires": 55}},
        "hourly": {"task": "growthos.every", "schedule": crontab(minute=7), "args": ["hourly"]},
        "retention": {"task": "growthos.every", "schedule": crontab(hour=3, minute=20), "args": ["retention"]}})


@celery.task(name="growthos.job")
def job(name: str, org_id: str, *args: str) -> None:
    JOBS[name](uuid.UUID(org_id), *(uuid.UUID(a) for a in args))


@celery.task(name="growthos.every")
def every(name: str) -> None:
    for_every_org(JOBS[name])
