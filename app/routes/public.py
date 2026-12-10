"""Public API routes for dashboard analytics, year-wise leaderboards, student profiles, and faculty refresh."""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.analytics import (
    ensure_utc,
    get_last_refresh_meta,
    get_overall_leaderboard,
    get_overview,
    get_paginated_students,
    get_student_profile,
    get_weekly_leaderboard,
)
from app.auth import verify_admin_token, verify_faculty_pin
from app.config import IST
from app.database import get_db
from app.fetcher import (
    _fetch_lock,
    cancel_fetch_run,
    create_and_schedule_fetch_run,
    fetch_single_student,
    get_manual_cooldown_remaining,
    get_run_progress,
)
from app.models import FetchRun

router = APIRouter(prefix="/api", tags=["public"])


class RefreshStartRequest(BaseModel):
    pin: Optional[str] = None


def _is_authorized_for_refresh(pin: Optional[str], authorization: Optional[str]) -> bool:
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if verify_admin_token(token):
            return True
    if pin and verify_faculty_pin(pin):
        return True
    return False


@router.get("/status")
def api_status(db: Session = Depends(get_db)):
    """Lightweight polling endpoint for live dashboard updates."""
    last_run = (
        db.query(FetchRun)
        .filter(FetchRun.finished_at.isnot(None))
        .order_by(FetchRun.finished_at.desc())
        .first()
    )
    meta = get_last_refresh_meta(db)
    return {
        "last_run_id": last_run.id if last_run else None,
        "last_finished_at": ensure_utc(last_run.finished_at).astimezone(IST).isoformat()
        if last_run and last_run.finished_at
        else None,
        "last_trigger": meta["last_refreshed_by"],
        "last_updated": meta["last_updated"],
        "is_stale": meta["is_stale"],
        "fetch_in_progress": _fetch_lock.locked(),
        "cooldown_remaining_seconds": get_manual_cooldown_remaining(db),
    }


@router.post("/refresh/start")
def api_refresh_start(
    body: RefreshStartRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    if not _is_authorized_for_refresh(body.pin, authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid faculty PIN or admin session.",
        )

    if _fetch_lock.locked():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A refresh is already in progress.",
        )

    cooldown = get_manual_cooldown_remaining(db)
    if cooldown > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Cooldown active. Please wait {cooldown} seconds before refreshing again.",
            headers={"Retry-After": str(cooldown)},
        )

    try:
        run_id = create_and_schedule_fetch_run(db, trigger="manual")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail="A refresh is already in progress.") from exc

    return {"run_id": run_id, "status": "running"}


@router.get("/refresh/progress")
def api_refresh_progress(run_id: int = Query(...), db: Session = Depends(get_db)):
    progress = get_run_progress(run_id, db)
    if not progress:
        raise HTTPException(status_code=404, detail="Fetch run not found.")
    return progress


@router.post("/refresh/cancel")
def api_refresh_cancel(
    run_id: int = Query(...),
    body: Optional[RefreshStartRequest] = None,
    authorization: Optional[str] = Header(None),
):
    pin = body.pin if body else None
    if not _is_authorized_for_refresh(pin, authorization):
        raise HTTPException(status_code=401, detail="Unauthorized.")
    cancelled = cancel_fetch_run(run_id)
    return {"run_id": run_id, "cancel_requested": cancelled}


@router.get("/overview")
def api_overview(
    year: Optional[int] = Query(None, ge=1, le=5),
    db: Session = Depends(get_db),
):
    return get_overview(db, year=year)


@router.get("/leaderboard/weekly")
def api_weekly_leaderboard(
    week: str = Query("current", description="'current', 'last', or 'YYYY-MM-DD'"),
    year: Optional[int] = Query(None, ge=1, le=5),
    section: Optional[str] = Query(None),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        return get_weekly_leaderboard(db, week_param=week, limit=limit, year=year, section=section)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/leaderboard/overall")
def api_overall_leaderboard(db: Session = Depends(get_db)):
    return {"entries": get_overall_leaderboard(db, limit=10)}


@router.get("/students")
def api_students(
    search: str = Query("", description="Search by name, register number, or username"),
    year: Optional[int] = Query(None, ge=1, le=5),
    section: str = Query(""),
    sort: str = Query("total_solved"),
    order: str = Query("desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=250),
    db: Session = Depends(get_db),
):
    return get_paginated_students(
        db,
        search=search,
        year=year,
        section=section,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )


@router.get("/students/{student_id}")
def api_student_detail(student_id: int, db: Session = Depends(get_db)):
    profile = get_student_profile(db, student_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Student not found")
    return profile


@router.post("/students/{student_id}/refresh")
async def api_refresh_single_student(student_id: int):
    try:
        return await fetch_single_student(student_id)
    except PermissionError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
