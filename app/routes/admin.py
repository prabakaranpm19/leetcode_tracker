"""Admin API routes for authentication, CSV upload, manual refresh, settings, and error inspection."""

import csv
import io
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.analytics import ensure_utc
from app.auth import create_admin_token, require_admin, verify_password
from app.config import IST, RUNTIME_SETTINGS
from app.database import get_db
from app.fetcher import _fetch_lock, create_and_schedule_fetch_run
from app.freeze_weeks import backfill_frozen_weeks, freeze_week
from app.models import FetchRun, Student
from app.reports import generate_monthly_report
from app.scheduler import get_next_run_iso, reschedule_fetch_interval

router = APIRouter(prefix="/api/admin", tags=["admin"])


class LoginRequest(BaseModel):
    password: str


class SettingsUpdateRequest(BaseModel):
    fetch_interval_minutes: int = Field(..., ge=1, le=1440)
    manual_refresh_cooldown_minutes: int = Field(..., ge=0, le=120)


def clean_leetcode_username(raw: str) -> str:
    """Strip LeetCode profile URLs, leading @, and surrounding whitespace."""
    val = (raw or "").strip()
    val = re.sub(r"^https?://(www\.)?leetcode\.com/(u/)?", "", val, flags=re.IGNORECASE)
    val = val.strip("/@ \t\r\n")
    if "/" in val:
        val = val.split("/")[0]
    return val


@router.post("/login")
def admin_login(body: LoginRequest):
    if not verify_password(body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect admin password.",
        )
    return {"token": create_admin_token(), "token_type": "bearer"}


@router.get("/status")
def admin_status(
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    last_run = db.query(FetchRun).order_by(FetchRun.started_at.desc()).first()
    recent_runs = db.query(FetchRun).order_by(FetchRun.started_at.desc()).limit(10).all()
    total_students = db.query(Student).filter(Student.is_active.is_(True)).count()
    demo_students = (
        db.query(Student)
        .filter(or_(Student.is_demo.is_(True), Student.leetcode_username.like("demo_%")))
        .count()
    )
    real_students = db.query(Student).filter(Student.is_demo.is_(False), Student.is_active.is_(True)).count()
    error_count = (
        db.query(Student)
        .filter(Student.is_active.is_(True), Student.fetch_status.in_(["not_found", "private", "error"]))
        .count()
    )

    def _serialize_run(r: FetchRun) -> Dict[str, Any]:
        return {
            "id": r.id,
            "started_at": ensure_utc(r.started_at).astimezone(IST).isoformat(),
            "finished_at": ensure_utc(r.finished_at).astimezone(IST).isoformat()
            if r.finished_at
            else None,
            "status": r.status,
            "total_students": r.total_students,
            "success_count": r.success_count,
            "failure_count": r.failure_count,
            "trigger": r.trigger,
            "notes": r.notes,
        }

    return {
        "fetch_in_progress": _fetch_lock.locked(),
        "next_scheduled_run": get_next_run_iso(),
        "total_students": total_students,
        "real_students": real_students,
        "demo_students": demo_students,
        "error_count": error_count,
        "last_run": _serialize_run(last_run) if last_run else None,
        "recent_runs": [_serialize_run(r) for r in recent_runs],
    }


@router.get("/settings")
def admin_get_settings(_admin: str = Depends(require_admin)):
    return {
        "fetch_interval_minutes": RUNTIME_SETTINGS["fetch_interval_minutes"],
        "manual_refresh_cooldown_minutes": RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"],
        "next_scheduled_run": get_next_run_iso(),
    }


@router.put("/settings")
def admin_update_settings(
    body: SettingsUpdateRequest,
    _admin: str = Depends(require_admin),
):
    reschedule_fetch_interval(body.fetch_interval_minutes)
    RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"] = body.manual_refresh_cooldown_minutes
    return {
        "fetch_interval_minutes": RUNTIME_SETTINGS["fetch_interval_minutes"],
        "manual_refresh_cooldown_minutes": RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"],
        "next_scheduled_run": get_next_run_iso(),
        "message": "Settings updated and scheduler rescheduled.",
    }


@router.post("/refresh")
async def admin_refresh(
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if _fetch_lock.locked():
        return {"status": "already_running", "message": "A fetch run is already in progress."}
    run_id = create_and_schedule_fetch_run(db, trigger="manual")
    return {"status": "started", "run_id": run_id, "message": "Background fetch started."}


@router.get("/errors")
def admin_errors(
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Student)
        .filter(
            Student.is_active.is_(True),
            Student.fetch_status.in_(["not_found", "private", "error"]),
        )
        .order_by(Student.year, Student.section, Student.name)
        .all()
    )
    return {
        "items": [
            {
                "id": s.id,
                "name": s.name,
                "register_number": s.register_number,
                "year": s.year,
                "section": s.section,
                "leetcode_username": s.leetcode_username,
                "fetch_status": s.fetch_status,
                "fetch_error_detail": s.fetch_error_detail,
                "last_fetched_at": ensure_utc(s.last_fetched_at).astimezone(IST).isoformat()
                if s.last_fetched_at
                else None,
            }
            for s in rows
        ]
    }


@router.post("/students/upload")
async def admin_upload_students(
    file: UploadFile = File(...),
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a .csv file.")

    raw_bytes = await file.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV file must be UTF-8 encoded.") from exc

    reader = csv.DictReader(io.StringIO(text))
    required_cols = {"name", "register_number", "year", "section", "leetcode_username"}
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV file is empty or missing headers.")

    normalized_headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = required_cols - normalized_headers
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required CSV columns: {', '.join(sorted(missing))}",
        )

    created = 0
    updated = 0
    row_errors: List[Dict[str, Any]] = []

    for line_num, raw_row in enumerate(reader, start=2):
        row = {(k.strip().lower() if k else ""): (v.strip() if v else "") for k, v in raw_row.items()}
        name = row.get("name", "")
        reg_no = row.get("register_number", "").upper()
        year_raw = row.get("year", "")
        section = row.get("section", "").upper()
        username = clean_leetcode_username(row.get("leetcode_username", ""))

        if not name or not reg_no or not year_raw or not section or not username:
            row_errors.append({"line": line_num, "error": "One or more required fields are empty."})
            continue

        try:
            year = int(year_raw)
            if year < 1 or year > 5:
                raise ValueError
        except ValueError:
            row_errors.append({"line": line_num, "error": f"Invalid year '{year_raw}' (must be 1-5)."})
            continue

        existing = db.query(Student).filter(Student.register_number == reg_no).first()
        if existing is None:
            existing = db.query(Student).filter(Student.leetcode_username == username).first()

        if existing:
            conflict = (
                db.query(Student)
                .filter(
                    Student.id != existing.id,
                    (Student.register_number == reg_no) | (Student.leetcode_username == username),
                )
                .first()
            )
            if conflict:
                row_errors.append(
                    {
                        "line": line_num,
                        "error": f"Duplicate register_number '{reg_no}' or username '{username}'.",
                    }
                )
                continue

            existing.name = name
            existing.register_number = reg_no
            existing.year = year
            existing.section = section
            if existing.leetcode_username != username:
                existing.leetcode_username = username
                existing.fetch_status = "pending"
                existing.fetch_error_detail = None
            existing.is_active = True
            existing.is_demo = False
            updated += 1
        else:
            db.add(
                Student(
                    name=name,
                    register_number=reg_no,
                    year=year,
                    section=section,
                    leetcode_username=username,
                    is_active=True,
                    is_demo=False,
                    fetch_status="pending",
                )
            )
            created += 1

    db.commit()
    return {
        "created": created,
        "updated": updated,
        "errors": row_errors,
        "total_processed": created + updated,
    }


@router.delete("/demo")
def admin_clear_demo_data(
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    demo_students = (
        db.query(Student)
        .filter(or_(Student.is_demo.is_(True), Student.leetcode_username.like("demo_%")))
        .all()
    )
    count = len(demo_students)
    for s in demo_students:
        db.delete(s)
    db.commit()
    return {"deleted_demo_students": count}


class FreezeWeekRequest(BaseModel):
    week: Optional[str] = None
    force: bool = False
    backfill: bool = False


class GenerateReportRequest(BaseModel):
    year: int = Field(..., ge=2024, le=2100)
    month: int = Field(..., ge=1, le=12)
    force: bool = True


@router.post("/freeze")
def admin_freeze_week(
    body: FreezeWeekRequest,
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if body.backfill:
        outcomes = backfill_frozen_weeks(db, force=body.force)
        return {"status": "ok", "outcomes": outcomes}
    try:
        target = (
            date.fromisoformat(body.week)
            if body.week
            else (datetime.now(IST).date() - timedelta(days=7))
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid week date (use YYYY-MM-DD).") from exc
    return freeze_week(db, target, force=body.force)


@router.post("/reports/generate")
def admin_generate_monthly_report(
    body: GenerateReportRequest,
    _admin: str = Depends(require_admin),
    db: Session = Depends(get_db),
):
    month_str = f"{body.year:04d}-{body.month:02d}"
    report = generate_monthly_report(db, month_str, force=body.force)
    return {
        "id": report.id,
        "month": report.month,
        "status": report.status,
        "generated_at": ensure_utc(report.generated_at).astimezone(IST).isoformat(),
    }
