"""Weekly results archiving and backfill utility (Asia/Kolkata weeks)."""

import argparse
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.analytics import (
    _get_weekly_recent_ac_map,
    _get_weekly_submission_map,
    _rank_students_for_week,
    ensure_utc,
    get_week_bounds,
)
from app.config import IST
from app.database import SessionLocal, init_db
from app.models import Snapshot, Student, WeeklyResult, WeeklySummary

logger = logging.getLogger("leetcode_tracker.freeze")

YEARS = (1, 2, 3)


def is_week_frozen(db: Session, week_start: date, year: Optional[int] = None) -> bool:
    """Return True if weekly_summaries (or weekly_results) already exist for week_start."""
    q = db.query(WeeklySummary.id).filter(WeeklySummary.week_start == week_start)
    if year is not None:
        q = q.filter(WeeklySummary.year == year)
    if q.first() is not None:
        return True
    rq = db.query(WeeklyResult.id).filter(WeeklyResult.week_start == week_start)
    if year is not None:
        rq = rq.filter(WeeklyResult.year == year)
    return rq.first() is not None


def freeze_week(
    db: Session,
    ref_date: date,
    force: bool = False,
) -> Dict[str, Any]:
    """Freeze a completed IST week into weekly_results and weekly_summaries.

    Never overwrites an already-frozen week unless force=True.
    """
    monday_date, sunday_date, week_start_utc, week_end_utc = get_week_bounds(ref_date)

    if is_week_frozen(db, monday_date) and not force:
        return {
            "week_start": monday_date.isoformat(),
            "week_end": sunday_date.isoformat(),
            "status": "skipped",
            "reason": "already_frozen",
        }

    if force:
        db.query(WeeklyResult).filter(WeeklyResult.week_start == monday_date).delete(synchronize_session=False)
        db.query(WeeklySummary).filter(WeeklySummary.week_start == monday_date).delete(synchronize_session=False)

    sub_map = _get_weekly_submission_map(db, monday_date, sunday_date)
    recent_ac_map = _get_weekly_recent_ac_map(db, week_start_utc, week_end_utc)
    now_utc = datetime.now(timezone.utc)

    results_written = 0
    summaries_written = 0

    for yr in YEARS:
        all_year_students = (
            db.query(Student)
            .options(joinedload(Student.snapshots))
            .filter(Student.is_active.is_(True), Student.is_demo.is_(False), Student.year == yr)
            .all()
        )
        ok_students = [s for s in all_year_students if s.fetch_status == "ok"]

        ranked_rows = _rank_students_for_week(
            ok_students, sub_map, recent_ac_map, week_start_utc, week_end_utc
        )

        non_zero = [r for r in ranked_rows if r["newly_solved"] > 0]
        if len(non_zero) == 0:
            selected: List[Dict[str, Any]] = []
        elif len(non_zero) >= 10:
            selected = non_zero[:10]
        else:
            selected = ranked_rows[:10]

        for rank_idx, row in enumerate(selected, start=1):
            db.add(
                WeeklyResult(
                    week_start=monday_date,
                    week_end=sunday_date,
                    year=yr,
                    section=row["section"],
                    student_id=row["id"],
                    rank_in_year=rank_idx,
                    solved_this_week=row["newly_solved"],
                    easy=row["easy_solved"],
                    medium=row["medium_solved"],
                    hard=row["hard_solved"],
                    submissions_this_week=row["submissions"],
                    baseline_type=row["baseline"],
                    frozen_at=now_utc,
                )
            )
            results_written += 1

        total_solved = sum(r["newly_solved"] for r in ranked_rows)
        total_submissions = sum(sub_map.get(s.id, 0) for s in ok_students)
        active_students = sum(
            1 for r in ranked_rows if r["newly_solved"] > 0 or r["submissions"] > 0
        )

        db.add(
            WeeklySummary(
                week_start=monday_date,
                year=yr,
                students_count=len(all_year_students),
                total_solved=total_solved,
                total_submissions=total_submissions,
                active_students=active_students,
                frozen_at=now_utc,
            )
        )
        summaries_written += 1

    db.commit()
    logger.info(
        "Frozen week %s..%s (results=%d, summaries=%d, force=%s)",
        monday_date,
        sunday_date,
        results_written,
        summaries_written,
        force,
    )
    return {
        "week_start": monday_date.isoformat(),
        "week_end": sunday_date.isoformat(),
        "status": "frozen",
        "results_written": results_written,
        "summaries_written": summaries_written,
    }


def backfill_frozen_weeks(db: Session, force: bool = False) -> List[Dict[str, Any]]:
    """Freeze all past completed weeks that have snapshot data up to their week_end."""
    earliest_snap = (
        db.query(func.min(Snapshot.fetched_at))
        .join(Student, Student.id == Snapshot.student_id)
        .filter(Student.is_demo.is_(False), Student.is_active.is_(True))
        .scalar()
    )
    if earliest_snap is None:
        return []

    earliest_ist_date = ensure_utc(earliest_snap).astimezone(IST).date()
    first_monday, _, _, _ = get_week_bounds(earliest_ist_date)
    current_monday, _, _, _ = get_week_bounds(datetime.now(IST).date())

    outcomes: List[Dict[str, Any]] = []
    cursor = first_monday
    while cursor < current_monday:
        _, _, _, w_end_utc = get_week_bounds(cursor)
        has_data = (
            db.query(Snapshot.id)
            .join(Student, Student.id == Snapshot.student_id)
            .filter(
                Student.is_demo.is_(False),
                Student.is_active.is_(True),
                Snapshot.fetched_at <= w_end_utc,
            )
            .first()
            is not None
        )
        if has_data:
            outcomes.append(freeze_week(db, cursor, force=force))
        cursor += timedelta(days=7)
    return outcomes


def main() -> None:
    parser = argparse.ArgumentParser(description="Freeze completed LeetCode weeks into archive.")
    parser.add_argument("--backfill", action="store_true", help="Freeze all past completed unfrozen weeks.")
    parser.add_argument("--week", type=str, default=None, help="Freeze a specific week (YYYY-MM-DD inside the week).")
    parser.add_argument("--force", action="store_true", help="Re-freeze even if already frozen.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    init_db()
    db = SessionLocal()
    try:
        if args.week:
            target = date.fromisoformat(args.week)
            res = freeze_week(db, target, force=args.force)
            print(res)
        elif args.backfill:
            res = backfill_frozen_weeks(db, force=args.force)
            print(f"Backfill processed {len(res)} weeks:")
            for item in res:
                print(" ", item)
        else:
            # Default: freeze last completed week
            last_week_date = datetime.now(IST).date() - timedelta(days=7)
            res = freeze_week(db, last_week_date, force=args.force)
            print(res)
    finally:
        db.close()


if __name__ == "__main__":
    main()
