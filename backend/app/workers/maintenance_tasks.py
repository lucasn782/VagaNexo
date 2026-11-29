"""Scheduled maintenance tasks for authentication data retention."""

from __future__ import annotations

import logging

from app.auth.maintenance import purge_expired_auth_data, purge_expired_mfa_data
from app.database.session import SessionLocal
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.workers.maintenance_tasks.purge_expired_auth_data",
    soft_time_limit=120,
    time_limit=150,
)
def purge_expired_auth_data_task() -> dict[str, int]:
    with SessionLocal() as session:
        counts = purge_expired_auth_data(session)
        counts.update(purge_expired_mfa_data(session))
    logger.info(
        "Authentication retention cleanup completed (sessions=%s, tokens=%s, outbox=%s)",
        counts["sessions"],
        counts["tokens"],
        counts["outbox"],
    )
    return counts
