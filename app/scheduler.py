"""APScheduler integration for periodic LeetCode data fetching."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import FETCH_ON_STARTUP_IF_EMPTY, IST, RUNTIME_SETTINGS
from app.database import SessionLocal
from app.fetcher import run_fetch_all
from app.freeze_weeks import backfill_frozen_weeks, freeze_week
from app.models import Snapshot, Student
from app.reports import auto_generate_completed_months

logger = logging.getLogger("leetcode_tracker.scheduler")

scheduler = AsyncIOScheduler(timezone=IST)
JOB_ID = "leetcode_periodic_fetch"
WEEK_CLOSE_JOB_ID = "leetcode_week_close_fetch"
FREEZE_JOB_ID = "leetcode_weekly_freeze"
REPORT_JOB_ID = "leetcode_monthly_report_daily"


async def _scheduled_fetch_job() -> None:
    logger.info("Scheduled auto fetch job triggered.")
    await run_fetch_all(trigger="auto")


async def _week_close_fetch_job() -> None:
    logger.info("Saturday 23:30 IST week-close fetch job triggered.")
    await run_fetch_all(trigger="week_close")


def _freeze_last_week_job() -> None:
    logger.info("Sunday 00:30 IST weekly freeze job triggered.")
    db = SessionLocal()
    try:
        last_week_date = datetime.now(IST).date() - timedelta(days=7)
        res = freeze_week(db, last_week_date, force=False)
        logger.info("Weekly freeze result: %s", res)
    finally:
        db.close()


def _daily_monthly_report_job() -> None:
    logger.info("Daily 01:00 IST monthly report check triggered.")
    db = SessionLocal()
    try:
        generated = auto_generate_completed_months(db)
        if generated:
            logger.info("Auto-generated monthly reports: %s", generated)
    finally:
        db.close()


def run_startup_archive_catchup() -> None:
    """Freeze any past completed unfrozen weeks and generate any completed monthly reports."""
    db = SessionLocal()
    try:
        outcomes = backfill_frozen_weeks(db, force=False)
        frozen_cnt = sum(1 for o in outcomes if o.get("status") == "frozen")
        if frozen_cnt:
            logger.info("Startup catch-up froze %d past week(s).", frozen_cnt)
        generated = auto_generate_completed_months(db)
        if generated:
            logger.info("Startup catch-up generated monthly report(s): %s", generated)
    except Exception:
        logger.exception("Error during startup archive catch-up")
    finally:
        db.close()


def start_scheduler() -> None:
    """Start APScheduler with periodic fetch, week-close, freeze, and monthly report jobs."""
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
        scheduler.add_job(
            _week_close_fetch_job,
            trigger=CronTrigger(day_of_week="sat", hour=23, minute=30, timezone=IST),
            id=WEEK_CLOSE_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            _freeze_last_week_job,
            trigger=CronTrigger(day_of_week="sun", hour=0, minute=30, timezone=IST),
            id=FREEZE_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            _daily_monthly_report_job,
            trigger=CronTrigger(hour=1, minute=0, timezone=IST),
            id=REPORT_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        logger.info("APScheduler started (interval=%d minutes + weekly freeze + monthly report jobs).", minutes)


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
