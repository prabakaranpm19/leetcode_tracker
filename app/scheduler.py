"""APScheduler integration for periodic LeetCode data fetching."""

import asyncio
import logging
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import FETCH_ON_STARTUP_IF_EMPTY, IST, RUNTIME_SETTINGS
from app.database import SessionLocal
from app.fetcher import run_fetch_all
from app.models import Snapshot, Student

logger = logging.getLogger("leetcode_tracker.scheduler")

scheduler = AsyncIOScheduler(timezone=IST)
JOB_ID = "leetcode_periodic_fetch"


async def _scheduled_fetch_job() -> None:
    logger.info("Scheduled auto fetch job triggered.")
    await run_fetch_all(trigger="auto")


def start_scheduler() -> None:
    """Start APScheduler with the configured interval in minutes."""
    minutes = max(1, int(RUNTIME_SETTINGS["fetch_interval_minutes"]))
    if not scheduler.running:
        scheduler.add_job(
            _scheduled_fetch_job,
            trigger=IntervalTrigger(minutes=minutes),
            id=JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        logger.info("APScheduler started (interval=%d minutes).", minutes)


def reschedule_fetch_interval(minutes: int) -> None:
    """Update the periodic fetch interval without restarting the app."""
    minutes = max(1, int(minutes))
    RUNTIME_SETTINGS["fetch_interval_minutes"] = minutes
    if scheduler.running:
        scheduler.reschedule_job(JOB_ID, trigger=IntervalTrigger(minutes=minutes))
        logger.info("APScheduler rescheduled (interval=%d minutes).", minutes)


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped.")


def get_next_run_iso() -> Optional[str]:
    job = scheduler.get_job(JOB_ID) if scheduler.running else None
    if job and job.next_run_time:
        return job.next_run_time.astimezone(IST).isoformat()
    return None


def maybe_trigger_startup_fetch() -> None:
    """If enabled and DB has no snapshots (but has non-demo students), fetch in background."""
    if not FETCH_ON_STARTUP_IF_EMPTY:
        return
    db = SessionLocal()
    try:
        has_snapshots = db.query(Snapshot.id).first() is not None
        has_real_students = (
            db.query(Student.id)
            .filter(Student.is_demo.is_(False), Student.is_active.is_(True))
            .first()
            is not None
        )
    finally:
        db.close()

    if not has_snapshots and has_real_students:
        logger.info("No snapshots found on startup; scheduling initial background fetch.")
        asyncio.create_task(run_fetch_all(trigger="auto"))
