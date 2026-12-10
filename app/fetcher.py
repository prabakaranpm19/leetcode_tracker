"""Async LeetCode GraphQL fetcher with concurrency limits, polite delays, retries, and progress tracking."""

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Set

import httpx
from sqlalchemy.orm import Session

from app.config import (
    IST,
    MAX_CONCURRENT_REQUESTS,
    MAX_RETRIES,
    REQUEST_DELAY_MAX,
    REQUEST_DELAY_MIN,
    RUNTIME_SETTINGS,
)
from app.database import SessionLocal
from app.models import AcceptedSubmission, DailySubmission, FetchRun, Snapshot, Student

logger = logging.getLogger("leetcode_tracker.fetcher")

LEETCODE_GRAPHQL_URL = "https://leetcode.com/graphql"

USER_PROFILE_QUERY = """
query userProfile($username: String!) {
  matchedUser(username: $username) {
    username
    profile { ranking realName userAvatar }
    submitStatsGlobal { acSubmissionNum { difficulty count submissions } }
    userCalendar { streak totalActiveDays submissionCalendar }
  }
  recentAcSubmissionList(username: $username, limit: 20) {
    title
    titleSlug
    timestamp
  }
}
""".strip()

DEFAULT_HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://leetcode.com",
    "Origin": "https://leetcode.com",
}

_fetch_lock = asyncio.Lock()
_run_progress: Dict[int, Dict[str, Any]] = {}
_cancel_requested: Set[int] = set()
_student_refresh_timestamps: Dict[int, float] = {}
STUDENT_REFRESH_COOLDOWN_SECONDS = 60


@dataclass
class FetchResult:
    username: str
    status: str  # ok / not_found / private / error
    error_detail: Optional[str] = None
    total_solved: int = 0
    easy_solved: int = 0
    medium_solved: int = 0
    hard_solved: int = 0
    total_submissions: int = 0
    ranking: Optional[int] = None
    streak: int = 0
    total_active_days: int = 0
    daily_counts: Optional[Dict[date, int]] = None
    recent_ac: Optional[List[Dict[str, Any]]] = None


def parse_submission_calendar(calendar_raw: Optional[str]) -> Dict[date, int]:
    """Parse LeetCode submissionCalendar JSON string into {IST date: count}."""
    if not calendar_raw:
        return {}
    try:
        parsed = json.loads(calendar_raw) if isinstance(calendar_raw, str) else calendar_raw
    except (json.JSONDecodeError, TypeError):
        return {}

    if not isinstance(parsed, dict):
        return {}

    daily: Dict[date, int] = {}
    for ts_str, count in parsed.items():
        try:
            ts = int(ts_str)
            cnt = int(count)
            ist_date = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(IST).date()
            daily[ist_date] = daily.get(ist_date, 0) + cnt
        except (ValueError, TypeError, OSError):
            continue
    return daily


def _parse_leetcode_payload(username: str, payload: Dict[str, Any]) -> FetchResult:
    """Convert raw GraphQL JSON response into a structured FetchResult."""
    errors = payload.get("errors") or []
    data = payload.get("data") or {}
    matched = data.get("matchedUser")

    if matched is None:
        err_msgs = " ".join(str(e.get("message", "")) for e in errors).lower()
        if "private" in err_msgs or "no permission" in err_msgs or "permission" in err_msgs:
            return FetchResult(username=username, status="private", error_detail="Profile or calendar is private")
        if errors and "not exist" not in err_msgs and "does not exist" not in err_msgs:
            return FetchResult(
                username=username,
                status="not_found",
                error_detail=errors[0].get("message", "User not found"),
            )
        return FetchResult(username=username, status="not_found", error_detail="User not found on LeetCode")

    submit_stats = matched.get("submitStatsGlobal")
    if not submit_stats or not submit_stats.get("acSubmissionNum"):
        return FetchResult(username=username, status="private", error_detail="Submission stats unavailable or private")

    counts: Dict[str, Dict[str, int]] = {}
    for item in submit_stats.get("acSubmissionNum", []):
        diff = item.get("difficulty")
        if diff:
            counts[diff] = {
                "count": int(item.get("count") or 0),
                "submissions": int(item.get("submissions") or 0),
            }

    all_stats = counts.get("All", {"count": 0, "submissions": 0})
    easy_stats = counts.get("Easy", {"count": 0, "submissions": 0})
    medium_stats = counts.get("Medium", {"count": 0, "submissions": 0})
    hard_stats = counts.get("Hard", {"count": 0, "submissions": 0})

    profile = matched.get("profile") or {}
    ranking_raw = profile.get("ranking")
    ranking = int(ranking_raw) if ranking_raw is not None and int(ranking_raw) > 0 else None

    calendar = matched.get("userCalendar") or {}
    streak = int(calendar.get("streak") or 0)
    total_active_days = int(calendar.get("totalActiveDays") or 0)
    daily_counts = parse_submission_calendar(calendar.get("submissionCalendar"))

    recent_ac: List[Dict[str, Any]] = []
    for item in data.get("recentAcSubmissionList") or []:
        slug = (item.get("titleSlug") or "").strip()
        title = (item.get("title") or slug).strip()
        ts_raw = item.get("timestamp")
        if not slug or ts_raw is None:
            continue
        try:
            accepted_at = datetime.fromtimestamp(int(ts_raw), tz=timezone.utc)
            recent_ac.append({"title_slug": slug, "title": title, "accepted_at": accepted_at})
        except (ValueError, TypeError, OSError):
            continue

    return FetchResult(
        username=username,
        status="ok",
        total_solved=all_stats["count"],
        easy_solved=easy_stats["count"],
        medium_solved=medium_stats["count"],
        hard_solved=hard_stats["count"],
        total_submissions=all_stats["submissions"],
        ranking=ranking,
        streak=streak,
        total_active_days=total_active_days,
        daily_counts=daily_counts,
        recent_ac=recent_ac,
    )


async def fetch_leetcode_user(
    client: httpx.AsyncClient,
    username: str,
    semaphore: asyncio.Semaphore,
) -> FetchResult:
    """Fetch a single LeetCode user's profile with polite delay and exponential backoff."""
    async with semaphore:
        delay = random.uniform(REQUEST_DELAY_MIN, REQUEST_DELAY_MAX)
        await asyncio.sleep(delay)

        body = {
            "query": USER_PROFILE_QUERY,
            "variables": {"username": username},
        }

        last_error: Optional[str] = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = await client.post(LEETCODE_GRAPHQL_URL, json=body, headers=DEFAULT_HEADERS)

                if resp.status_code == 429 or resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                    if attempt < MAX_RETRIES:
                        backoff = (2 ** attempt) + random.uniform(0.2, 0.8)
                        logger.warning(
                            "Retry %d/%d for %s due to %s (sleeping %.2fs)",
                            attempt + 1,
                            MAX_RETRIES,
                            username,
                            last_error,
                            backoff,
                        )
                        await asyncio.sleep(backoff)
                        continue
                    return FetchResult(username=username, status="error", error_detail=last_error)

                if resp.status_code != 200:
                    return FetchResult(
                        username=username,
                        status="error",
                        error_detail=f"Unexpected HTTP {resp.status_code}",
                    )

                payload = resp.json()
                return _parse_leetcode_payload(username, payload)

            except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < MAX_RETRIES:
                    backoff = (2 ** attempt) + random.uniform(0.2, 0.8)
                    logger.warning(
                        "Retry %d/%d for %s due to %s (sleeping %.2fs)",
                        attempt + 1,
                        MAX_RETRIES,
                        username,
                        last_error,
                        backoff,
                    )
                    await asyncio.sleep(backoff)
                    continue
            except Exception as exc:  # pragma: no cover - defensive guard
                return FetchResult(username=username, status="error", error_detail=str(exc)[:250])

        return FetchResult(username=username, status="error", error_detail=last_error or "Max retries exceeded")


def _upsert_daily_submissions(db: Session, student_id: int, daily_counts: Dict[date, int]) -> None:
    if not daily_counts:
        return
    existing_rows = (
        db.query(DailySubmission)
        .filter(
            DailySubmission.student_id == student_id,
            DailySubmission.date.in_(list(daily_counts.keys())),
        )
        .all()
    )
    existing_map = {row.date: row for row in existing_rows}

    for day, count in daily_counts.items():
        if day in existing_map:
            existing_map[day].submission_count = count
        else:
            db.add(DailySubmission(student_id=student_id, date=day, submission_count=count))


def _upsert_accepted_submissions(db: Session, student_id: int, recent_ac: List[Dict[str, Any]]) -> None:
    if not recent_ac:
        return
    # Deduplicate in memory first
    seen = set()
    unique_items = []
    for item in recent_ac:
        key = (item["title_slug"], item["accepted_at"])
        if key not in seen:
            seen.add(key)
            unique_items.append(item)

    existing_rows = (
        db.query(AcceptedSubmission.title_slug, AcceptedSubmission.accepted_at)
        .filter(AcceptedSubmission.student_id == student_id)
        .all()
    )
    existing_keys = {
        (slug, dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc))
        for slug, dt in existing_rows
    }

    for item in unique_items:
        key = (item["title_slug"], item["accepted_at"])
        if key not in existing_keys:
            db.add(
                AcceptedSubmission(
                    student_id=student_id,
                    title_slug=item["title_slug"],
                    title=item["title"],
                    accepted_at=item["accepted_at"],
                )
            )


def _apply_fetch_result(db: Session, student: Student, res: FetchResult, now: datetime) -> bool:
    student.fetch_status = res.status
    student.fetch_error_detail = res.error_detail
    student.last_fetched_at = now

    if res.status == "ok":
        db.add(
            Snapshot(
                student_id=student.id,
                fetched_at=now,
                total_solved=res.total_solved,
                easy_solved=res.easy_solved,
                medium_solved=res.medium_solved,
                hard_solved=res.hard_solved,
                total_submissions=res.total_submissions,
                ranking=res.ranking,
                streak=res.streak,
                total_active_days=res.total_active_days,
            )
        )
        _upsert_daily_submissions(db, student.id, res.daily_counts or {})
        _upsert_accepted_submissions(db, student.id, res.recent_ac or [])
        return True
    return False


def get_manual_cooldown_remaining(db: Session) -> int:
    """Return remaining cooldown seconds if a manual/auto run finished too recently."""
    cooldown_minutes = int(RUNTIME_SETTINGS.get("manual_refresh_cooldown_minutes", 5))
    if cooldown_minutes <= 0:
        return 0
    last_run = (
        db.query(FetchRun)
        .filter(FetchRun.finished_at.isnot(None), FetchRun.trigger.in_(["manual", "auto"]))
        .order_by(FetchRun.finished_at.desc())
        .first()
    )
    if not last_run or not last_run.finished_at:
        return 0
    finished = last_run.finished_at
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    elapsed = (datetime.now(timezone.utc) - finished).total_seconds()
    remaining = int(cooldown_minutes * 60 - elapsed)
    return max(0, remaining)


def get_run_progress(run_id: int, db: Session) -> Optional[Dict[str, Any]]:
    if run_id in _run_progress:
        return dict(_run_progress[run_id])
    run = db.query(FetchRun).filter(FetchRun.id == run_id).first()
    if not run:
        return None
    return {
        "run_id": run.id,
        "status": run.status,
        "done": run.success_count + run.failure_count,
        "total": run.total_students,
        "current_student": None,
        "success": run.success_count,
        "failed": run.failure_count,
    }


def cancel_fetch_run(run_id: int) -> bool:
    if run_id in _run_progress and _run_progress[run_id]["status"] == "running":
        _cancel_requested.add(run_id)
        return True
    return False


def create_and_schedule_fetch_run(db: Session, trigger: str = "manual", include_demo: bool = False) -> int:
    """Create a FetchRun row, initialize progress tracking, and schedule background execution."""
    if _fetch_lock.locked():
        raise RuntimeError("already_running")

    query = db.query(Student).filter(Student.is_active.is_(True))
    if not include_demo:
        query = query.filter(Student.is_demo.is_(False))
    total = query.count()

    fetch_run = FetchRun(
        started_at=datetime.now(timezone.utc),
        status="running",
        total_students=total,
        trigger=trigger,
    )
    db.add(fetch_run)
    db.commit()
    db.refresh(fetch_run)

    _run_progress[fetch_run.id] = {
        "run_id": fetch_run.id,
        "status": "running",
        "done": 0,
        "total": total,
        "current_student": None,
        "success": 0,
        "failed": 0,
    }

    asyncio.create_task(run_fetch_all(trigger=trigger, include_demo=include_demo, run_id=fetch_run.id))
    return fetch_run.id


async def run_fetch_all(
    trigger: str = "manual",
    include_demo: bool = False,
    run_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Fetch active students (oldest-fetched first) with progress tracking and cancellation."""
    if _fetch_lock.locked():
        logger.info("Fetch run already in progress; skipping trigger=%s", trigger)
        return {"status": "already_running"}

    async with _fetch_lock:
        started_at = datetime.now(timezone.utc)
        db = SessionLocal()
        fetch_run: Optional[FetchRun] = None

        try:
            query = db.query(Student).filter(Student.is_active.is_(True))
            if not include_demo:
                query = query.filter(Student.is_demo.is_(False))
            # Smart ordering: fetch students not updated for the longest time first
            students: List[Student] = (
                query.order_by(Student.last_fetched_at.asc().nulls_first(), Student.id.asc()).all()
            )

            if run_id is not None:
                fetch_run = db.query(FetchRun).filter(FetchRun.id == run_id).first()
            if fetch_run is None:
                fetch_run = FetchRun(
                    started_at=started_at,
                    status="running",
                    total_students=len(students),
                    trigger=trigger,
                )
                db.add(fetch_run)
                db.commit()
                db.refresh(fetch_run)
            else:
                fetch_run.total_students = len(students)
                db.commit()

            rid = fetch_run.id
            _run_progress[rid] = {
                "run_id": rid,
                "status": "running",
                "done": 0,
                "total": len(students),
                "current_student": None,
                "success": 0,
                "failed": 0,
            }

            logger.info(
                "Starting LeetCode fetch run #%d (trigger=%s, students=%d)",
                rid,
                trigger,
                len(students),
            )

            if not students:
                fetch_run.status = "completed"
                fetch_run.finished_at = datetime.now(timezone.utc)
                fetch_run.notes = "No active non-demo students to fetch."
                db.commit()
                _run_progress[rid]["status"] = "completed"
                return {
                    "run_id": rid,
                    "status": "completed",
                    "total_students": 0,
                    "success_count": 0,
                    "failure_count": 0,
                }

            semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
            timeout = httpx.Timeout(20.0, connect=10.0)
            success_count = 0
            failure_count = 0

            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                async def _worker(student: Student):
                    if rid in _cancel_requested:
                        return student, None
                    _run_progress[rid]["current_student"] = student.name
                    res = await fetch_leetcode_user(client, student.leetcode_username, semaphore)
                    return student, res

                tasks = [asyncio.create_task(_worker(s)) for s in students]
                for coro in asyncio.as_completed(tasks):
                    student, res = await coro
                    if res is None:
                        continue
                    now = datetime.now(timezone.utc)
                    ok = _apply_fetch_result(db, student, res, now)
                    if ok:
                        success_count += 1
                    else:
                        failure_count += 1
                        logger.warning(
                            "Fetch failed for %s (%s): status=%s detail=%s",
                            student.name,
                            student.leetcode_username,
                            res.status,
                            res.error_detail,
                        )
                    _run_progress[rid]["done"] = success_count + failure_count
                    _run_progress[rid]["success"] = success_count
                    _run_progress[rid]["failed"] = failure_count

            was_cancelled = rid in _cancel_requested
            _cancel_requested.discard(rid)

            fetch_run.finished_at = datetime.now(timezone.utc)
            fetch_run.status = "cancelled" if was_cancelled else "completed"
            fetch_run.success_count = success_count
            fetch_run.failure_count = failure_count
            db.commit()

            _run_progress[rid]["status"] = fetch_run.status
            _run_progress[rid]["current_student"] = None

            logger.info(
                "Finished LeetCode fetch run #%d (%s): total=%d success=%d failure=%d",
                rid,
                fetch_run.status,
                len(students),
                success_count,
                failure_count,
            )

            return {
                "run_id": rid,
                "status": fetch_run.status,
                "total_students": len(students),
                "success_count": success_count,
                "failure_count": failure_count,
            }

        except Exception as exc:
            logger.exception("Fetch run crashed: %s", exc)
            if fetch_run is not None:
                fetch_run.status = "failed"
                fetch_run.finished_at = datetime.now(timezone.utc)
                fetch_run.notes = str(exc)[:500]
                db.commit()
                if fetch_run.id in _run_progress:
                    _run_progress[fetch_run.id]["status"] = "failed"
            raise
        finally:
            db.close()


async def fetch_single_student(student_id: int) -> Dict[str, Any]:
    """Refresh a single student immediately (rate-limited to once per 60s per student)."""
    now_ts = time.time()
    last_ts = _student_refresh_timestamps.get(student_id, 0.0)
    remaining = int(STUDENT_REFRESH_COOLDOWN_SECONDS - (now_ts - last_ts))
    if remaining > 0:
        raise PermissionError(f"Please wait {remaining}s before refreshing this student again.")

    db = SessionLocal()
    try:
        student = db.query(Student).filter(Student.id == student_id).first()
        if not student:
            raise LookupError("Student not found")
        if student.is_demo:
            raise ValueError("Demo students cannot be fetched from live LeetCode.")

        _student_refresh_timestamps[student_id] = now_ts
        started_at = datetime.now(timezone.utc)
        run = FetchRun(
            started_at=started_at,
            status="running",
            total_students=1,
            trigger="student",
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        semaphore = asyncio.Semaphore(1)
        timeout = httpx.Timeout(20.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            res = await fetch_leetcode_user(client, student.leetcode_username, semaphore)

        now = datetime.now(timezone.utc)
        ok = _apply_fetch_result(db, student, res, now)
        run.finished_at = datetime.now(timezone.utc)
        run.status = "completed"
        run.success_count = 1 if ok else 0
        run.failure_count = 0 if ok else 1
        db.commit()

        return {
            "student_id": student.id,
            "username": student.leetcode_username,
            "fetch_status": res.status,
            "error_detail": res.error_detail,
        }
    finally:
        db.close()
