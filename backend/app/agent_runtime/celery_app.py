"""Celery app for Agent runtime workers."""

from __future__ import annotations

from celery import Celery

from app.core.config import settings


def _broker_url() -> str:
    return settings.celery_broker_url or settings.redis_url


def _result_backend() -> str:
    return settings.celery_result_backend or settings.redis_url


celery_app = Celery(
    "agent_learning_agent_runtime",
    broker=_broker_url(),
    backend=_result_backend(),
    include=[
        "app.agent_runtime.workers.resource_generation",
        "app.agent_runtime.workers.critic",
        "app.agent_runtime.workers.council",
        "app.agent_runtime.workers.revision",
    ],
)

celery_app.conf.update(
    task_track_started=True,
    task_time_limit=settings.agent_task_timeout_seconds,
    task_soft_time_limit=max(settings.agent_task_timeout_seconds - 5, 1),
    worker_prefetch_multiplier=1,
)
