"""Weekly and overall analytics calculations in Asia/Kolkata (IST) timezone."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.config import IST, SIRAGU_SLOGAN
from app.models import AcceptedSubmission, DailySubmission, FetchRun, Snapshot, Student, WeeklyResult, WeeklySummary


def ensure_utc(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware in UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_week_bounds(ref_date: Optional[date] = None) -> Tuple[date, date, datetime, datetime]:
    """Return (sunday_date, saturday_date, week_start_utc, week_end_utc) for Sunday-Saturday IST week."""
    if ref_date is None:
        ref_date = datetime.now(IST).date()
    days_since_sunday = (ref_date.weekday() + 1) % 7
    sunday_date = ref_date - timedelta(days=days_since_sunday)
    saturday_date = sunday_date + timedelta(days=6)
    week_start_ist = datetime.combine(sunday_date, time.min, tzinfo=IST)
    week_end_ist = datetime.combine(saturday_date, time(23, 59, 59, 999999), tzinfo=IST)
    return sunday_date, saturday_date, week_start_ist.astimezone(timezone.utc), week_end_ist.astimezone(timezone.utc)


def resolve_week_param(week_param: str = "current") -> Tuple[date, date, datetime, datetime]:
    """Resolve 'current', 'last', or 'YYYY-MM-DD' into IST week bounds."""
    today_ist = datetime.now(IST).date()
    if week_param == "current" or not week_param:
        return get_week_bounds(today_ist)
    if week_param == "last":
        return get_week_bounds(today_ist - timedelta(days=7))
    try:
        parsed = date.fromisoformat(week_param)
        return get_week_bounds(parsed)
    except ValueError as exc:
        raise ValueError("Invalid week parameter. Use 'current', 'last', or 'YYYY-MM-DD'.") from exc


@dataclass
class WeeklyDelta:
    newly_solved: int
    easy_solved: int
    medium_solved: int
    hard_solved: int
    end_total_solved: int
    baseline: str = "snapshot"


def compute_weekly_delta_from_snapshots(
    snapshots: List[Snapshot],
    week_start_utc: datetime,
    week_end_utc: datetime,
    recent_distinct_count: int = 0,
) -> WeeklyDelta:
    """Compute newly solved problems for a student in a given week.

    Uses the last snapshot on or before Monday 00:00 IST as baseline.
    If no earlier snapshot exists (first week):
      - If recent_distinct_count > 0 (from accepted_submissions), returns that with
        baseline='estimated_from_recent'.
      - Otherwise uses the student's earliest snapshot in the week with
        baseline='first_snapshot'.
    """
    if not snapshots:
        if recent_distinct_count > 0:
            return WeeklyDelta(recent_distinct_count, 0, 0, 0, 0, baseline="estimated_from_recent")
        return WeeklyDelta(0, 0, 0, 0, 0, baseline="first_snapshot")

    ordered = sorted(snapshots, key=lambda s: ensure_utc(s.fetched_at))

    in_or_before_week = [s for s in ordered if ensure_utc(s.fetched_at) <= week_end_utc]
    if not in_or_before_week:
        return WeeklyDelta(0, 0, 0, 0, 0, baseline="first_snapshot")

    end_snap = in_or_before_week[-1]

    before_start = [s for s in ordered if ensure_utc(s.fetched_at) <= week_start_utc]
    if before_start:
        baseline_snap = before_start[-1]
        return WeeklyDelta(
            newly_solved=max(0, end_snap.total_solved - baseline_snap.total_solved),
            easy_solved=max(0, end_snap.easy_solved - baseline_snap.easy_solved),
            medium_solved=max(0, end_snap.medium_solved - baseline_snap.medium_solved),
            hard_solved=max(0, end_snap.hard_solved - baseline_snap.hard_solved),
            end_total_solved=end_snap.total_solved,
            baseline="snapshot",
        )

    # No snapshot on or before Monday 00:00 IST (first week of tracking)
    if recent_distinct_count > 0:
        return WeeklyDelta(
            newly_solved=recent_distinct_count,
            easy_solved=0,
            medium_solved=0,
            hard_solved=0,
            end_total_solved=end_snap.total_solved,
            baseline="estimated_from_recent",
        )

    first_snap = in_or_before_week[0]
    return WeeklyDelta(
        newly_solved=max(0, end_snap.total_solved - first_snap.total_solved),
        easy_solved=max(0, end_snap.easy_solved - first_snap.easy_solved),
        medium_solved=max(0, end_snap.medium_solved - first_snap.medium_solved),
        hard_solved=max(0, end_snap.hard_solved - first_snap.hard_solved),
        end_total_solved=end_snap.total_solved,
        baseline="first_snapshot",
    )


def _get_weekly_submission_map(
    db: Session,
    monday_date: date,
    sunday_date: date,
) -> Dict[int, int]:
    rows = (
        db.query(DailySubmission.student_id, func.coalesce(func.sum(DailySubmission.submission_count), 0))
        .filter(DailySubmission.date >= monday_date, DailySubmission.date <= sunday_date)
        .group_by(DailySubmission.student_id)
        .all()
    )
    return {student_id: int(total) for student_id, total in rows}


def _get_weekly_recent_ac_map(
    db: Session,
    week_start_utc: datetime,
    week_end_utc: datetime,
) -> Dict[int, int]:
    """Count distinct title_slug accepted within the week per student."""
    rows = (
        db.query(
            AcceptedSubmission.student_id,
            func.count(func.distinct(AcceptedSubmission.title_slug)),
        )
        .filter(
            AcceptedSubmission.accepted_at >= week_start_utc,
            AcceptedSubmission.accepted_at <= week_end_utc,
        )
        .group_by(AcceptedSubmission.student_id)
        .all()
    )
    return {student_id: int(cnt) for student_id, cnt in rows}


def _rank_students_for_week(
    students: List[Student],
    sub_map: Dict[int, int],
    recent_ac_map: Dict[int, int],
    week_start_utc: datetime,
    week_end_utc: datetime,
) -> List[Dict[str, Any]]:
    ranked_rows = []
    for s in students:
        delta = compute_weekly_delta_from_snapshots(
            s.snapshots,
            week_start_utc,
            week_end_utc,
            recent_distinct_count=recent_ac_map.get(s.id, 0),
        )
        subs = sub_map.get(s.id, 0)
        ranked_rows.append(
            {
                "id": s.id,
                "name": s.name,
                "register_number": s.register_number,
                "year": s.year,
                "section": s.section,
                "leetcode_username": s.leetcode_username,
                "newly_solved": delta.newly_solved,
                "submissions": subs,
                "easy_solved": delta.easy_solved,
                "medium_solved": delta.medium_solved,
                "hard_solved": delta.hard_solved,
                "total_solved": delta.end_total_solved,
                "baseline": delta.baseline,
            }
        )

    ranked_rows.sort(
        key=lambda r: (
            -r["newly_solved"],
            -r["hard_solved"],
            -r["medium_solved"],
            -r["easy_solved"],
            -r["submissions"],
            r["name"].lower(),
        )
    )
    return ranked_rows


def get_weekly_leaderboard(
    db: Session,
    week_param: str = "current",
    limit: int = 10,
    year: Optional[int] = None,
    section: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute Top N performers for the requested week (only fetch_status == 'ok').

    For past completed weeks that have been frozen in weekly_results, reads directly
    from the frozen archive so historical rankings never change.
    """
    monday_date, sunday_date, week_start_utc, week_end_utc = resolve_week_param(week_param)
    prev_mon, prev_sun, prev_start_utc, prev_end_utc = get_week_bounds(monday_date - timedelta(days=7))
    current_monday, _, _, _ = get_week_bounds(datetime.now(IST).date())

    # Serve frozen archive for completed past weeks when year is specified
    if monday_date < current_monday and year is not None:
        is_frozen = (
            db.query(WeeklySummary.id)
            .filter(WeeklySummary.week_start == monday_date, WeeklySummary.year == year)
            .first()
            is not None
        )
        if is_frozen:
            fq = (
                db.query(WeeklyResult)
                .options(joinedload(WeeklyResult.student))
                .filter(WeeklyResult.week_start == monday_date, WeeklyResult.year == year)
                .order_by(WeeklyResult.rank_in_year.asc())
            )
            if section and section.strip().lower() != "all":
                fq = fq.filter(func.upper(WeeklyResult.section) == section.strip().upper())
            frozen_rows = fq.limit(limit).all()

            # Previous week ranks for rank_change badge
            prev_frozen = (
                db.query(WeeklyResult)
                .filter(WeeklyResult.week_start == prev_mon, WeeklyResult.year == year)
                .all()
            )
            prev_rank_by_id = {r.student_id: r.rank_in_year for r in prev_frozen}

            entries = []
            for idx, wr in enumerate(frozen_rows, start=1):
                st = wr.student
                rank_val = wr.rank_in_year if not (section and section.strip().lower() != "all") else idx
                prev_rank = prev_rank_by_id.get(wr.student_id)
                rank_change: Any = "NEW" if prev_rank is None else (prev_rank - rank_val)
                latest_total = st.snapshots[-1].total_solved if (st and st.snapshots) else 0
                entries.append(
                    {
                        "rank": rank_val,
                        "rank_change": rank_change,
                        "id": wr.student_id,
                        "name": st.name if st else f"Student #{wr.student_id}",
                        "register_number": st.register_number if st else "",
                        "year": wr.year,
                        "section": wr.section,
                        "leetcode_username": st.leetcode_username if st else "",
                        "newly_solved": wr.solved_this_week,
                        "submissions": wr.submissions_this_week,
                        "easy_solved": wr.easy,
                        "medium_solved": wr.medium,
                        "hard_solved": wr.hard,
                        "total_solved": latest_total,
                        "baseline": wr.baseline_type,
                    }
                )
            has_estimated = any(e["baseline"] == "estimated_from_recent" for e in entries)
            return {
                "week_start": monday_date.isoformat(),
                "week_end": sunday_date.isoformat(),
                "has_estimated": has_estimated,
                "is_frozen": True,
                "entries": entries,
            }

    query = (
        db.query(Student)
        .options(joinedload(Student.snapshots))
        .filter(Student.is_active.is_(True), Student.fetch_status == "ok")
    )
    if year is not None:
        query = query.filter(Student.year == year)
    if section and section.strip().lower() != "all":
        query = query.filter(func.upper(Student.section) == section.strip().upper())

    students = query.all()
    sub_map = _get_weekly_submission_map(db, monday_date, sunday_date)
    recent_ac_map = _get_weekly_recent_ac_map(db, week_start_utc, week_end_utc)
    prev_sub_map = _get_weekly_submission_map(db, prev_mon, prev_sun)
    prev_recent_ac_map = _get_weekly_recent_ac_map(db, prev_start_utc, prev_end_utc)

    ranked_rows = _rank_students_for_week(students, sub_map, recent_ac_map, week_start_utc, week_end_utc)
    prev_ranked_rows = _rank_students_for_week(students, prev_sub_map, prev_recent_ac_map, prev_start_utc, prev_end_utc)
    prev_rank_by_id = {
        r["id"]: idx
        for idx, r in enumerate(prev_ranked_rows, start=1)
        if r["newly_solved"] > 0
    }

    non_zero = [r for r in ranked_rows if r["newly_solved"] > 0]
    if len(non_zero) == 0:
        selected: List[Dict[str, Any]] = []
    elif len(non_zero) >= limit:
        selected = non_zero[:limit]
    else:
        selected = ranked_rows[:limit]

    entries = []
    for idx, row in enumerate(selected, start=1):
        prev_rank = prev_rank_by_id.get(row["id"])
        rank_change: Any = "NEW" if prev_rank is None else (prev_rank - idx)
        entries.append({"rank": idx, "rank_change": rank_change, **row})

    has_estimated = any(e["baseline"] == "estimated_from_recent" for e in entries)

    return {
        "week_start": monday_date.isoformat(),
        "week_end": sunday_date.isoformat(),
        "has_estimated": has_estimated,
        "is_frozen": False,
        "entries": entries,
    }


def get_overall_leaderboard(db: Session, limit: int = 10) -> List[Dict[str, Any]]:
    """Top N students by latest total_solved (only fetch_status == 'ok')."""
    students = (
        db.query(Student)
        .options(joinedload(Student.snapshots))
        .filter(Student.is_active.is_(True), Student.fetch_status == "ok")
        .all()
    )

    rows = []
    for s in students:
        if not s.snapshots:
            continue
        latest = max(s.snapshots, key=lambda snap: ensure_utc(snap.fetched_at))
        rows.append(
            {
                "id": s.id,
                "name": s.name,
                "register_number": s.register_number,
                "year": s.year,
                "section": s.section,
                "leetcode_username": s.leetcode_username,
                "total_solved": latest.total_solved,
                "easy_solved": latest.easy_solved,
                "medium_solved": latest.medium_solved,
                "hard_solved": latest.hard_solved,
                "ranking": latest.ranking,
                "streak": latest.streak,
            }
        )

    rows.sort(
        key=lambda r: (r["total_solved"], r["hard_solved"], r["medium_solved"], r["easy_solved"]),
        reverse=True,
    )

    return [{"rank": idx, **row} for idx, row in enumerate(rows[:limit], start=1)]


def get_last_updated_time(db: Session) -> Optional[str]:
    """Determine the most recent fetch/snapshot timestamp in ISO format."""
    last_run = (
        db.query(FetchRun)
        .filter(FetchRun.finished_at.isnot(None))
        .order_by(FetchRun.finished_at.desc())
        .first()
    )
    if last_run and last_run.finished_at:
        return ensure_utc(last_run.finished_at).astimezone(IST).isoformat()

    latest_snap = db.query(func.max(Snapshot.fetched_at)).scalar()
    if latest_snap:
        return ensure_utc(latest_snap).astimezone(IST).isoformat()
    return None


def get_last_refresh_meta(db: Session) -> Dict[str, Any]:
    """Return last updated ISO timestamp, trigger source, and staleness (>24h)."""
    last_run = (
        db.query(FetchRun)
        .filter(FetchRun.finished_at.isnot(None))
        .order_by(FetchRun.finished_at.desc())
        .first()
    )
    dt_utc: Optional[datetime] = None
    trigger = "seed"
    if last_run and last_run.finished_at:
        dt_utc = ensure_utc(last_run.finished_at)
        trigger = last_run.trigger
    else:
        latest_snap = db.query(func.max(Snapshot.fetched_at)).scalar()
        if latest_snap:
            dt_utc = ensure_utc(latest_snap)

    is_stale = False
    if dt_utc is not None:
        is_stale = (datetime.now(timezone.utc) - dt_utc).total_seconds() > 24 * 3600

    return {
        "last_updated": dt_utc.astimezone(IST).isoformat() if dt_utc else None,
        "last_refreshed_by": trigger,
        "is_stale": is_stale,
    }


def get_overview(db: Session, year: Optional[int] = None, week_param: str = "current") -> Dict[str, Any]:
    """Department or year-filtered summary metrics."""
    monday_date, sunday_date, week_start_utc, week_end_utc = resolve_week_param(week_param)
    current_monday, _, _, _ = get_week_bounds(datetime.now(IST).date())

    if monday_date < current_monday:
        sq = db.query(WeeklySummary).filter(WeeklySummary.week_start == monday_date)
        if year is not None:
            sq = sq.filter(WeeklySummary.year == year)
        frozen_sums = sq.all()
        if frozen_sums:
            refresh_meta = get_last_refresh_meta(db)
            return {
                "total_students": sum(ws.students_count for ws in frozen_sums),
                "total_solved_this_week": sum(ws.total_solved for ws in frozen_sums),
                "total_submissions_this_week": sum(ws.total_submissions for ws in frozen_sums),
                "active_students_this_week": sum(ws.active_students for ws in frozen_sums),
                "is_frozen": True,
                "week_start": monday_date.isoformat(),
                "week_end": sunday_date.isoformat(),
                "last_updated": refresh_meta["last_updated"],
                "last_refreshed_by": refresh_meta["last_refreshed_by"],
                "is_stale": refresh_meta["is_stale"],
                "siragu_slogan": SIRAGU_SLOGAN,
            }

    query = (
        db.query(Student)
        .options(joinedload(Student.snapshots))
        .filter(Student.is_active.is_(True))
    )
    if year is not None:
        query = query.filter(Student.year == year)
    students = query.all()

    prev_mon, prev_sun, prev_start_utc, prev_end_utc = get_week_bounds(monday_date - timedelta(days=7))
    sub_map = _get_weekly_submission_map(db, monday_date, sunday_date)
    prev_sub_map = _get_weekly_submission_map(db, prev_mon, prev_sun)
    recent_ac_map = _get_weekly_recent_ac_map(db, week_start_utc, week_end_utc)
    prev_recent_ac_map = _get_weekly_recent_ac_map(db, prev_start_utc, prev_end_utc)

    total_students = len(students)
    total_solved_dept = 0
    total_easy = 0
    total_medium = 0
    total_hard = 0
    total_solved_this_week = 0
    total_submissions_this_week = 0
    active_students_this_week = 0
    last_week_solved = 0
    last_week_submissions = 0
    last_week_active_students = 0
    ok_students_count = 0

    most_improved = []
    on_a_streak = []
    needs_attention = []

    for s in students:
        latest = max(s.snapshots, key=lambda snap: ensure_utc(snap.fetched_at)) if s.snapshots else None
        if latest:
            total_solved_dept += latest.total_solved
            total_easy += latest.easy_solved
            total_medium += latest.medium_solved
            total_hard += latest.hard_solved
            ok_students_count += 1

        delta = compute_weekly_delta_from_snapshots(
            s.snapshots,
            week_start_utc,
            week_end_utc,
            recent_distinct_count=recent_ac_map.get(s.id, 0),
        )
        prev_delta = compute_weekly_delta_from_snapshots(
            s.snapshots,
            prev_start_utc,
            prev_end_utc,
            recent_distinct_count=prev_recent_ac_map.get(s.id, 0),
        )
        subs = sub_map.get(s.id, 0)
        prev_subs = prev_sub_map.get(s.id, 0)

        total_solved_this_week += delta.newly_solved
        total_submissions_this_week += subs
        if delta.newly_solved > 0 or subs > 0:
            active_students_this_week += 1

        last_week_solved += prev_delta.newly_solved
        last_week_submissions += prev_subs
        if prev_delta.newly_solved > 0 or prev_subs > 0:
            last_week_active_students += 1

        if s.fetch_status == "ok":
            if delta.newly_solved > 0:
                most_improved.append(
                    {
                        "id": s.id,
                        "name": s.name,
                        "year": s.year,
                        "section": s.section,
                        "newly_solved": delta.newly_solved,
                        "delta_vs_last_week": delta.newly_solved - prev_delta.newly_solved,
                    }
                )
            if latest and latest.streak > 0:
                on_a_streak.append(
                    {
                        "id": s.id,
                        "name": s.name,
                        "year": s.year,
                        "section": s.section,
                        "streak": latest.streak,
                        "total_solved": latest.total_solved,
                    }
                )
            if s.snapshots and delta.newly_solved == 0 and prev_delta.newly_solved == 0:
                needs_attention.append(
                    {
                        "id": s.id,
                        "name": s.name,
                        "register_number": s.register_number,
                        "year": s.year,
                        "section": s.section,
                        "total_solved": latest.total_solved if latest else 0,
                    }
                )

    most_improved.sort(key=lambda x: (x["newly_solved"], x["delta_vs_last_week"]), reverse=True)
    on_a_streak.sort(key=lambda x: (x["streak"], x["total_solved"]), reverse=True)
    needs_attention.sort(key=lambda x: (x["total_solved"], x["name"]))

    avg_problems = round(total_solved_dept / total_students, 1) if total_students > 0 else 0.0

    # 8-week department trend (oldest -> newest)
    today_ist = datetime.now(IST).date()
    weekly_trend = []
    for weeks_ago in range(7, -1, -1):
        w_mon, w_sun, w_start_utc, w_end_utc = get_week_bounds(today_ist - timedelta(days=7 * weeks_ago))
        w_subs_map = _get_weekly_submission_map(db, w_mon, w_sun)
        w_newly = sum(
            compute_weekly_delta_from_snapshots(s.snapshots, w_start_utc, w_end_utc).newly_solved
            for s in students
        )
        w_subs = sum(w_subs_map.values())
        weekly_trend.append(
            {
                "week_start": w_mon.isoformat(),
                "week_end": w_sun.isoformat(),
                "label": w_mon.strftime("%d %b"),
                "newly_solved": w_newly,
                "submissions": w_subs,
            }
        )

    # 90-day department activity heatmap
    heatmap_start = today_ist - timedelta(days=89)
    hm_rows = (
        db.query(DailySubmission.date, func.coalesce(func.sum(DailySubmission.submission_count), 0))
        .join(Student, Student.id == DailySubmission.student_id)
        .filter(Student.is_active.is_(True), DailySubmission.date >= heatmap_start, DailySubmission.date <= today_ist)
        .group_by(DailySubmission.date)
        .all()
    )
    hm_map = {d: int(cnt) for d, cnt in hm_rows}
    department_heatmap = [
        {"date": (heatmap_start + timedelta(days=i)).isoformat(), "count": hm_map.get(heatmap_start + timedelta(days=i), 0)}
        for i in range(90)
    ]

    refresh_meta = get_last_refresh_meta(db)

    return {
        "total_students": total_students,
        "tracked_students": ok_students_count,
        "total_problems_solved": total_solved_dept,
        "avg_problems_per_student": avg_problems,
        "total_solved_this_week": total_solved_this_week,
        "total_submissions_this_week": total_submissions_this_week,
        "active_students_this_week": active_students_this_week,
        "last_week_solved": last_week_solved,
        "last_week_submissions": last_week_submissions,
        "last_week_active_students": last_week_active_students,
        "last_updated": refresh_meta["last_updated"],
        "last_refreshed_by": refresh_meta["last_refreshed_by"],
        "is_stale": refresh_meta["is_stale"],
        "siragu_slogan": SIRAGU_SLOGAN,
        "week_start": monday_date.isoformat(),
        "week_end": sunday_date.isoformat(),
        "difficulty_distribution": {
            "easy": total_easy,
            "medium": total_medium,
            "hard": total_hard,
        },
        "weekly_trend": weekly_trend,
        "department_heatmap": department_heatmap,
        "most_improved": most_improved[:5],
        "on_a_streak": on_a_streak[:5],
        "needs_attention": needs_attention[:8],
    }


def _aggregate_group_stats(
    db: Session,
    group_by: str,
) -> List[Dict[str, Any]]:
    students = (
        db.query(Student)
        .options(joinedload(Student.snapshots))
        .filter(Student.is_active.is_(True))
        .all()
    )
    monday_date, sunday_date, week_start_utc, week_end_utc = get_week_bounds()
    sub_map = _get_weekly_submission_map(db, monday_date, sunday_date)

    buckets: Dict[Any, Dict[str, Any]] = {}
    for s in students:
        key = s.year if group_by == "year" else f"Year {s.year} - {s.section}"
        if key not in buckets:
            buckets[key] = {
                "group": key,
                "year": s.year,
                "section": s.section if group_by == "section" else None,
                "student_count": 0,
                "total_solved": 0,
                "solved_this_week": 0,
                "submissions_this_week": 0,
            }
        b = buckets[key]
        b["student_count"] += 1
        if s.snapshots:
            latest = max(s.snapshots, key=lambda snap: ensure_utc(snap.fetched_at))
            b["total_solved"] += latest.total_solved
        delta = compute_weekly_delta_from_snapshots(s.snapshots, week_start_utc, week_end_utc)
        b["solved_this_week"] += delta.newly_solved
        b["submissions_this_week"] += sub_map.get(s.id, 0)

    results = []
    for b in buckets.values():
        cnt = b["student_count"]
        b["avg_solved"] = round(b["total_solved"] / cnt, 1) if cnt > 0 else 0.0
        results.append(b)

    if group_by == "year":
        results.sort(key=lambda x: x["year"])
    else:
        results.sort(key=lambda x: (x["year"], x["section"] or ""))
    return results


def get_year_wise_stats(db: Session) -> List[Dict[str, Any]]:
    return _aggregate_group_stats(db, "year")


def get_section_wise_stats(db: Session) -> List[Dict[str, Any]]:
    return _aggregate_group_stats(db, "section")


def get_paginated_students(
    db: Session,
    search: str = "",
    year: Optional[int] = None,
    section: str = "",
    sort: str = "total_solved",
    order: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> Dict[str, Any]:
    query = db.query(Student).options(joinedload(Student.snapshots)).filter(Student.is_active.is_(True))

    if year is not None:
        query = query.filter(Student.year == year)
    if section:
        query = query.filter(func.upper(Student.section) == section.strip().upper())
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            (Student.name.ilike(term))
            | (Student.register_number.ilike(term))
            | (Student.leetcode_username.ilike(term))
        )

    students = query.all()
    monday_date, sunday_date, week_start_utc, week_end_utc = get_week_bounds()
    sub_map = _get_weekly_submission_map(db, monday_date, sunday_date)
    recent_ac_map = _get_weekly_recent_ac_map(db, week_start_utc, week_end_utc)

    items = []
    for s in students:
        latest = max(s.snapshots, key=lambda snap: ensure_utc(snap.fetched_at)) if s.snapshots else None
        delta = compute_weekly_delta_from_snapshots(
            s.snapshots,
            week_start_utc,
            week_end_utc,
            recent_distinct_count=recent_ac_map.get(s.id, 0),
        )
        items.append(
            {
                "id": s.id,
                "name": s.name,
                "register_number": s.register_number,
                "year": s.year,
                "section": s.section,
                "leetcode_username": s.leetcode_username,
                "fetch_status": s.fetch_status,
                "last_fetched_at": ensure_utc(s.last_fetched_at).astimezone(IST).isoformat()
                if s.last_fetched_at
                else None,
                "total_solved": latest.total_solved if latest else 0,
                "easy_solved": latest.easy_solved if latest else 0,
                "medium_solved": latest.medium_solved if latest else 0,
                "hard_solved": latest.hard_solved if latest else 0,
                "ranking": latest.ranking if latest else None,
                "streak": latest.streak if latest else 0,
                "newly_solved_this_week": delta.newly_solved,
                "submissions_this_week": sub_map.get(s.id, 0),
            }
        )

    valid_sort_fields = {
        "name",
        "register_number",
        "year",
        "section",
        "total_solved",
        "newly_solved_this_week",
        "submissions_this_week",
        "streak",
        "ranking",
    }
    sort_key = sort if sort in valid_sort_fields else "total_solved"
    reverse = order.lower() != "asc"

    def _sort_val(row: Dict[str, Any]):
        val = row.get(sort_key)
        if sort_key == "ranking":
            # None rankings should always go last
            return (val is None, val if val is not None else 0)
        if isinstance(val, str):
            return val.lower()
        return val if val is not None else 0

    items.sort(key=_sort_val, reverse=reverse)

    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))
    start = (page - 1) * page_size
    end = start + page_size

    return {
        "items": items[start:end],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def get_student_profile(db: Session, student_id: int) -> Optional[Dict[str, Any]]:
    student = (
        db.query(Student)
        .options(joinedload(Student.snapshots), joinedload(Student.daily_submissions))
        .filter(Student.id == student_id)
        .first()
    )
    if not student:
        return None

    latest = max(student.snapshots, key=lambda snap: ensure_utc(snap.fetched_at)) if student.snapshots else None
    today_ist = datetime.now(IST).date()

    # Current week stats
    cur_mon, cur_sun, cur_start_utc, cur_end_utc = get_week_bounds(today_ist)
    cur_recent_cnt = _get_weekly_recent_ac_map(db, cur_start_utc, cur_end_utc).get(student.id, 0)
    cur_delta = compute_weekly_delta_from_snapshots(
        student.snapshots,
        cur_start_utc,
        cur_end_utc,
        recent_distinct_count=cur_recent_cnt,
    )
    sub_by_date = {d.date: d.submission_count for d in student.daily_submissions}

    cur_subs = sum(
        cnt for d, cnt in sub_by_date.items() if cur_mon <= d <= cur_sun
    )

    # 12-week progress
    weekly_progress = []
    for weeks_ago in range(11, -1, -1):
        w_mon, w_sun, w_start_utc, w_end_utc = get_week_bounds(today_ist - timedelta(days=7 * weeks_ago))
        w_delta = compute_weekly_delta_from_snapshots(student.snapshots, w_start_utc, w_end_utc)
        w_subs = sum(cnt for d, cnt in sub_by_date.items() if w_mon <= d <= w_sun)
        weekly_progress.append(
            {
                "week_start": w_mon.isoformat(),
                "week_end": w_sun.isoformat(),
                "label": w_mon.strftime("%d %b"),
                "newly_solved": w_delta.newly_solved,
                "total_solved": w_delta.end_total_solved,
                "submissions": w_subs,
            }
        )

    # 90-day daily submission heatmap
    heatmap_start = today_ist - timedelta(days=89)
    heatmap = []
    for offset in range(90):
        day = heatmap_start + timedelta(days=offset)
        heatmap.append(
            {
                "date": day.isoformat(),
                "count": sub_by_date.get(day, 0),
            }
        )

    return {
        "id": student.id,
        "name": student.name,
        "register_number": student.register_number,
        "year": student.year,
        "section": student.section,
        "leetcode_username": student.leetcode_username,
        "leetcode_url": f"https://leetcode.com/u/{student.leetcode_username}/",
        "is_active": student.is_active,
        "fetch_status": student.fetch_status,
        "fetch_error_detail": student.fetch_error_detail,
        "last_fetched_at": ensure_utc(student.last_fetched_at).astimezone(IST).isoformat()
        if student.last_fetched_at
        else None,
        "stats": {
            "total_solved": latest.total_solved if latest else 0,
            "easy_solved": latest.easy_solved if latest else 0,
            "medium_solved": latest.medium_solved if latest else 0,
            "hard_solved": latest.hard_solved if latest else 0,
            "total_submissions": latest.total_submissions if latest else 0,
            "ranking": latest.ranking if latest else None,
            "streak": latest.streak if latest else 0,
            "total_active_days": latest.total_active_days if latest else 0,
            "newly_solved_this_week": cur_delta.newly_solved,
            "submissions_this_week": cur_subs,
        },
        "weekly_progress": weekly_progress,
        "heatmap": heatmap,
    }
