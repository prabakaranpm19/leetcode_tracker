"""Public API routes for dashboard analytics, year-wise leaderboards, student profiles, and faculty refresh."""

import io
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import FileResponse, StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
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
from app.models import FetchRun, MonthlyReport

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
    week: str = Query("current"),
    db: Session = Depends(get_db),
):
    try:
        return get_overview(db, year=year, week_param=week)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@router.get("/students/export/xlsx")
def api_export_students_xlsx(
    search: str = Query(""),
    year: Optional[int] = Query(None, ge=1, le=5),
    section: str = Query(""),
    sort: str = Query("total_solved"),
    order: str = Query("desc"),
    db: Session = Depends(get_db),
):
    data = get_paginated_students(
        db,
        search=search,
        year=year,
        section=section,
        sort=sort,
        order=order,
        page=1,
        page_size=2000,
    )
    rows = data.get("items", [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Students"
    headers = [
        "Name",
        "Register Number",
        "Year",
        "Section",
        "LeetCode Username",
        "Total Solved",
        "Easy",
        "Medium",
        "Hard",
        "Solved This Week",
        "Submissions This Week",
        "Streak",
        "Fetch Status",
    ]
    ws.append(headers)
    hdr_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    for r in rows:
        ws.append(
            [
                r["name"],
                str(r["register_number"]),
                r["year"],
                r["section"],
                r["leetcode_username"],
                r["total_solved"],
                r["easy_solved"],
                r["medium_solved"],
                r["hard_solved"],
                r["newly_solved_this_week"],
                r["submissions_this_week"],
                r["streak"],
                r["fetch_status"],
            ]
        )
        # Keep register_number as text
        ws.cell(row=ws.max_row, column=2).number_format = "@"

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 36)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="leetcode_students_export.xlsx"'},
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


@router.get("/reports")
def api_list_reports(db: Session = Depends(get_db)):
    rows = db.query(MonthlyReport).order_by(MonthlyReport.month.desc()).all()
    items = []
    for r in rows:
        payload = json.loads(r.json_payload)
        items.append(
            {
                "id": r.id,
                "month": r.month,
                "month_label": payload.get("month_label", r.month),
                "status": r.status,
                "has_estimated": payload.get("has_estimated", False),
                "generated_at": ensure_utc(r.generated_at).astimezone(IST).isoformat(),
                "has_pdf": bool(r.pdf_path and Path(r.pdf_path).exists()),
                "has_xlsx": bool(r.xlsx_path and Path(r.xlsx_path).exists()),
            }
        )
    return {"reports": items}


@router.get("/reports/{month}")
def api_get_report(month: str, db: Session = Depends(get_db)):
    row = db.query(MonthlyReport).filter(MonthlyReport.month == month).first()
    if not row:
        raise HTTPException(status_code=404, detail="Monthly report not found.")
    payload = json.loads(row.json_payload)
    return {
        "id": row.id,
        "month": row.month,
        "status": row.status,
        "generated_at": ensure_utc(row.generated_at).astimezone(IST).isoformat(),
        "has_pdf": bool(row.pdf_path and Path(row.pdf_path).exists()),
        "has_xlsx": bool(row.xlsx_path and Path(row.xlsx_path).exists()),
        "report": payload,
    }


@router.get("/reports/{month}/pdf")
def api_download_report_pdf(month: str, db: Session = Depends(get_db)):
    row = db.query(MonthlyReport).filter(MonthlyReport.month == month).first()
    if not row or not row.pdf_path or not Path(row.pdf_path).exists():
        raise HTTPException(status_code=404, detail="PDF report not found.")
    return FileResponse(
        path=row.pdf_path,
        media_type="application/pdf",
        filename=f"leetcode_report_{month}.pdf",
    )


@router.get("/reports/{month}/xlsx")
def api_download_report_xlsx(month: str, db: Session = Depends(get_db)):
    row = db.query(MonthlyReport).filter(MonthlyReport.month == month).first()
    if not row or not row.xlsx_path or not Path(row.xlsx_path).exists():
        raise HTTPException(status_code=404, detail="Excel report not found.")
    return FileResponse(
        path=row.xlsx_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"leetcode_report_{month}.xlsx",
    )
