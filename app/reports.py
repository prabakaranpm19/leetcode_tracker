"""Monthly report aggregation, PDF (ReportLab) and Excel (OpenPyXL) generation."""

import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session, joinedload

from app.analytics import (
    _get_weekly_recent_ac_map,
    _get_weekly_submission_map,
    compute_weekly_delta_from_snapshots,
    get_week_bounds,
)
from app.config import BASE_DIR, IST, SIRAGU_SLOGAN, WEEK_BELONGS_TO
from app.freeze_weeks import YEARS, is_week_frozen
from app.models import MonthlyReport, Student, WeeklyResult, WeeklySummary

logger = logging.getLogger("leetcode_tracker.reports")

REPORTS_DIR = BASE_DIR / "reports"
CIT_LOGO_PATH = BASE_DIR / "static" / "images" / "cit-logo.png"


def get_weeks_for_month(month_str: str, belongs_to: Optional[str] = None) -> List[Tuple[date, date]]:
    """Return ordered list of (monday_date, sunday_date) belonging to YYYY-MM.

    Rule: a week belongs to the month in which its Monday falls (or Sunday if belongs_to == 'sunday').
    """
    rule = (belongs_to or WEEK_BELONGS_TO).strip().lower()
    year_num, month_num = map(int, month_str.split("-"))
    first_day = date(year_num, month_num, 1)
    if month_num == 12:
        next_month = date(year_num + 1, 1, 1)
    else:
        next_month = date(year_num, month_num + 1, 1)
    last_day = next_month - timedelta(days=1)

    # Scan from 7 days before first_day to 7 days after last_day to catch boundary weeks
    seen = set()
    weeks: List[Tuple[date, date]] = []
    cursor = first_day - timedelta(days=7)
    end_scan = last_day + timedelta(days=7)
    while cursor <= end_scan:
        mon, sun, _, _ = get_week_bounds(cursor)
        if mon not in seen:
            seen.add(mon)
            anchor = sun if rule in ("saturday", "sunday_end", "end") else mon
            if anchor.year == year_num and anchor.month == month_num:
                weeks.append((mon, sun))
        cursor += timedelta(days=1)
    weeks.sort(key=lambda w: w[0])
    return weeks


def is_month_complete(db: Session, month_str: str, belongs_to: Optional[str] = None) -> bool:
    """A month is complete when all its weeks have ended and are frozen."""
    weeks = get_weeks_for_month(month_str, belongs_to=belongs_to)
    if not weeks:
        return False
    current_monday, _, _, _ = get_week_bounds(datetime.now(IST).date())
    for mon, _sun in weeks:
        if mon >= current_monday:
            return False
        if not is_week_frozen(db, mon):
            return False
    return True


def _fmt_week_label(idx: int, mon: date, sun: date) -> str:
    if mon.month == sun.month:
        return f"Week {idx}: {mon.strftime('%b')} {mon.day}-{sun.day}"
    return f"Week {idx}: {mon.strftime('%b')} {mon.day} - {sun.strftime('%b')} {sun.day}"


def build_monthly_report_payload(
    db: Session,
    month_str: str,
    belongs_to: Optional[str] = None,
) -> Dict[str, Any]:
    """Aggregate frozen weekly results, summaries, monthly Top 10, consistency, and needs-attention."""
    weeks = get_weeks_for_month(month_str, belongs_to=belongs_to)
    week_starts = [mon for mon, _ in weeks]

    frozen_results = (
        db.query(WeeklyResult)
        .options(joinedload(WeeklyResult.student))
        .filter(WeeklyResult.week_start.in_(week_starts))
        .order_by(WeeklyResult.week_start, WeeklyResult.year, WeeklyResult.rank_in_year)
        .all()
        if week_starts
        else []
    )
    frozen_summaries = (
        db.query(WeeklySummary)
        .filter(WeeklySummary.week_start.in_(week_starts))
        .all()
        if week_starts
        else []
    )

    results_by_week_year: Dict[Tuple[date, int], List[WeeklyResult]] = defaultdict(list)
    for wr in frozen_results:
        results_by_week_year[(wr.week_start, wr.year)].append(wr)

    summary_by_week_year: Dict[Tuple[date, int], WeeklySummary] = {
        (ws.week_start, ws.year): ws for ws in frozen_summaries
    }

    # Pre-load weekly submission and recent AC maps for each week in the month
    week_bounds_list = []
    for mon, sun in weeks:
        _, _, w_start_utc, w_end_utc = get_week_bounds(mon)
        sub_map = _get_weekly_submission_map(db, mon, sun)
        recent_map = _get_weekly_recent_ac_map(db, w_start_utc, w_end_utc)
        week_bounds_list.append((mon, sun, w_start_utc, w_end_utc, sub_map, recent_map))

    has_estimated = any(wr.baseline_type == "estimated_from_recent" for wr in frozen_results)
    years_data: Dict[str, Any] = {}

    for yr in YEARS:
        all_students = (
            db.query(Student)
            .options(joinedload(Student.snapshots))
            .filter(Student.is_active.is_(True), Student.is_demo.is_(False), Student.year == yr)
            .all()
        )
        ok_students = [s for s in all_students if s.fetch_status == "ok"]

        # 1 & 2. Week-by-week Top 10 + Weekly Toppers (top 3)
        weekly_tables = []
        weekly_dept_totals = []
        for idx, (mon, sun) in enumerate(weeks, start=1):
            label = _fmt_week_label(idx, mon, sun)
            rows = results_by_week_year.get((mon, yr), [])
            entries = []
            for wr in rows:
                st = wr.student
                entries.append(
                    {
                        "rank": wr.rank_in_year,
                        "is_weekly_topper": wr.rank_in_year <= 3,
                        "student_id": wr.student_id,
                        "name": st.name if st else f"Student #{wr.student_id}",
                        "register_number": st.register_number if st else "",
                        "section": wr.section,
                        "leetcode_username": st.leetcode_username if st else "",
                        "solved_this_week": wr.solved_this_week,
                        "easy": wr.easy,
                        "medium": wr.medium,
                        "hard": wr.hard,
                        "submissions": wr.submissions_this_week,
                        "baseline_type": wr.baseline_type,
                    }
                )
            weekly_tables.append(
                {
                    "week_number": idx,
                    "label": label,
                    "week_start": mon.isoformat(),
                    "week_end": sun.isoformat(),
                    "entries": entries,
                    "weekly_toppers": [e for e in entries if e["rank"] <= 3],
                }
            )
            ws = summary_by_week_year.get((mon, yr))
            weekly_dept_totals.append(
                {
                    "week_number": idx,
                    "label": label,
                    "week_start": mon.isoformat(),
                    "students_count": ws.students_count if ws else len(all_students),
                    "total_solved": ws.total_solved if ws else 0,
                    "total_submissions": ws.total_submissions if ws else 0,
                    "active_students": ws.active_students if ws else 0,
                }
            )

        # 3 & 6. Monthly Top 10 & Needs Attention (computed across all weeks in month)
        monthly_agg = []
        needs_attention = []
        for s in all_students:
            m_solved = 0
            m_easy = 0
            m_med = 0
            m_hard = 0
            m_subs = 0
            for mon, sun, w_start_utc, w_end_utc, sub_map, recent_map in week_bounds_list:
                if s.fetch_status == "ok":
                    delta = compute_weekly_delta_from_snapshots(
                        s.snapshots,
                        w_start_utc,
                        w_end_utc,
                        recent_distinct_count=recent_map.get(s.id, 0),
                    )
                    m_solved += delta.newly_solved
                    m_easy += delta.easy_solved
                    m_med += delta.medium_solved
                    m_hard += delta.hard_solved
                    if delta.baseline == "estimated_from_recent":
                        has_estimated = True
                m_subs += sub_map.get(s.id, 0)

            row_dict = {
                "student_id": s.id,
                "name": s.name,
                "register_number": s.register_number,
                "section": s.section,
                "leetcode_username": s.leetcode_username,
                "solved": m_solved,
                "easy": m_easy,
                "medium": m_med,
                "hard": m_hard,
                "submissions": m_subs,
                "fetch_status": s.fetch_status,
            }
            if s.fetch_status == "ok":
                monthly_agg.append(row_dict)
            if m_solved == 0:
                needs_attention.append(row_dict)

        monthly_agg.sort(
            key=lambda r: (
                -r["solved"],
                -r["hard"],
                -r["medium"],
                -r["easy"],
                -r["submissions"],
                r["name"].lower(),
            )
        )
        non_zero_monthly = [r for r in monthly_agg if r["solved"] > 0]
        top10_source = non_zero_monthly[:10] if len(non_zero_monthly) >= 10 else (monthly_agg[:10] if non_zero_monthly else [])
        monthly_top_10 = [{"rank": idx, **r} for idx, r in enumerate(top10_source, start=1)]

        # 4. Most consistent (appearances in frozen weekly Top 10)
        appearances: Dict[int, Dict[str, Any]] = {}
        for wr in frozen_results:
            if wr.year != yr:
                continue
            st = wr.student
            entry = appearances.setdefault(
                wr.student_id,
                {
                    "student_id": wr.student_id,
                    "name": st.name if st else f"Student #{wr.student_id}",
                    "register_number": st.register_number if st else "",
                    "section": wr.section,
                    "leetcode_username": st.leetcode_username if st else "",
                    "appearances": 0,
                    "best_rank": wr.rank_in_year,
                    "total_solved_in_top10": 0,
                },
            )
            entry["appearances"] += 1
            entry["best_rank"] = min(entry["best_rank"], wr.rank_in_year)
            entry["total_solved_in_top10"] += wr.solved_this_week

        most_consistent = sorted(
            appearances.values(),
            key=lambda r: (-r["appearances"], r["best_rank"], -r["total_solved_in_top10"], r["name"].lower()),
        )[:10]

        # 5. Month summary numbers
        month_total_solved = sum(w["total_solved"] for w in weekly_dept_totals)
        month_total_subs = sum(w["total_submissions"] for w in weekly_dept_totals)
        month_active = sum(1 for r in monthly_agg if r["solved"] > 0 or r["submissions"] > 0)

        years_data[str(yr)] = {
            "year": yr,
            "summary": {
                "students": len(all_students),
                "ok_students": len(ok_students),
                "problems_solved": month_total_solved,
                "submissions": month_total_subs,
                "active_students": month_active,
                "needs_attention_count": len(needs_attention),
            },
            "weekly_dept_totals": weekly_dept_totals,
            "weekly_tables": weekly_tables,
            "monthly_top_10": monthly_top_10,
            "most_consistent": most_consistent,
            "needs_attention": sorted(needs_attention, key=lambda r: (r["section"], r["register_number"])),
        }

    return {
        "month": month_str,
        "month_label": datetime.strptime(month_str + "-01", "%Y-%m-%d").strftime("%B %Y"),
        "week_belongs_to": (belongs_to or WEEK_BELONGS_TO),
        "has_estimated": has_estimated,
        "weeks": [{"week_number": i + 1, "week_start": m.isoformat(), "week_end": s.isoformat()} for i, (m, s) in enumerate(weeks)],
        "years": years_data,
    }


def generate_pdf_report(payload: Dict[str, Any], out_path: Path) -> Path:
    """Render a clean, tabular PDF report (no charts) with CIT logo header."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CITTitle", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#1E1B4B"), spaceAfter=2)
    sub_style = ParagraphStyle("CITSub", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=4)
    sec_style = ParagraphStyle("CITSec", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#3730A3"), spaceBefore=10, spaceAfter=4)
    subsec_style = ParagraphStyle("CITSubSec", parent=styles["Heading3"], fontSize=10, textColor=colors.HexColor("#0F172A"), spaceBefore=8, spaceAfter=3)
    note_style = ParagraphStyle("CITNote", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#92400E"), backColor=colors.HexColor("#FEF3C7"), borderPadding=4)

    elements: List[Any] = []

    # Header with optional CIT logo
    header_cells = []
    if CIT_LOGO_PATH.exists():
        try:
            logo = RLImage(str(CIT_LOGO_PATH), width=18 * mm, height=14 * mm, kind="proportional")
            header_cells.append(logo)
        except Exception:
            header_cells.append(Paragraph("<b>CIT</b>", title_style))
    else:
        header_cells.append(Paragraph("<b>CIT</b>", title_style))

    header_text = (
        f"<b>LeetCode Tracker — Monthly Report ({payload['month_label']})</b><br/>"
        f"<font size='9' color='#475569'>Chennai Institute of Technology • Department of Information Technology</font><br/>"
        f"<font size='8' color='#6366F1'>Think Yourself | Code Yourself | Improve Yourself</font>"
    )
    if SIRAGU_SLOGAN and SIRAGU_SLOGAN != "SIRAGU_SLOGAN_HERE":
        header_text += f"<br/><font size='8' color='#0F766E'>Siragu: {SIRAGU_SLOGAN}</font>"
    header_cells.append(Paragraph(header_text, styles["Normal"]))

    hdr_tbl = Table([header_cells], colWidths=[22 * mm, 160 * mm])
    hdr_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    elements.append(hdr_tbl)
    elements.append(Spacer(1, 4))

    if payload.get("has_estimated"):
        elements.append(Paragraph("Note: Some weeks in this report were estimated from recent submissions.", note_style))
        elements.append(Spacer(1, 6))

    def _make_table(data: List[List[Any]], col_widths: List[float], highlight_top3: bool = False) -> Table:
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        ts = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4F46E5")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        if highlight_top3:
            for r_idx in range(1, min(4, len(data))):
                ts.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#FEF9C3")))
                ts.append(("FONTNAME", (0, r_idx), (-1, r_idx), "Helvetica-Bold"))
        tbl.setStyle(TableStyle(ts))
        return tbl

    year_labels = {"1": "1st Year", "2": "2nd Year", "3": "3rd Year"}
    for idx_y, yr_key in enumerate(["1", "2", "3"]):
        if idx_y > 0:
            elements.append(PageBreak())
        ydata = payload["years"].get(yr_key, {})
        sm = ydata.get("summary", {})
        elements.append(Paragraph(f"{year_labels[yr_key]} — Monthly Performance Summary", sec_style))
        sum_rows = [
            ["Total Students", "Problems Solved", "Total Submissions", "Active Students", "Needs Attention (0 solved)"],
            [
                str(sm.get("students", 0)),
                str(sm.get("problems_solved", 0)),
                str(sm.get("submissions", 0)),
                str(sm.get("active_students", 0)),
                str(sm.get("needs_attention_count", 0)),
            ],
        ]
        elements.append(_make_table(sum_rows, [32 * mm, 35 * mm, 38 * mm, 35 * mm, 42 * mm]))

        # Monthly Top 10
        elements.append(Paragraph("Monthly Top 10 Performers", subsec_style))
        m_rows = [["#", "Name", "Reg No", "Sec", "Solved", "E / M / H", "Subs"]]
        for r in ydata.get("monthly_top_10", []):
            m_rows.append([
                str(r["rank"]),
                r["name"][:28],
                r["register_number"],
                r["section"],
                str(r["solved"]),
                f"{r['easy']}/{r['medium']}/{r['hard']}",
                str(r["submissions"]),
            ])
        if len(m_rows) == 1:
            m_rows.append(["-", "No problems solved in this month", "-", "-", "0", "0/0/0", "0"])
        elements.append(_make_table(m_rows, [10 * mm, 56 * mm, 30 * mm, 12 * mm, 18 * mm, 32 * mm, 24 * mm], highlight_top3=True))

        # Most Consistent
        elements.append(Paragraph("Most Consistent (Weekly Top 10 Appearances)", subsec_style))
        c_rows = [["Name", "Reg No", "Sec", "Top-10 Weeks", "Best Rank", "Solved (in Top 10)"]]
        for r in ydata.get("most_consistent", []):
            c_rows.append([
                r["name"][:28],
                r["register_number"],
                r["section"],
                str(r["appearances"]),
                f"#{r['best_rank']}",
                str(r["total_solved_in_top10"]),
            ])
        if len(c_rows) == 1:
            c_rows.append(["No weekly Top 10 entries", "-", "-", "0", "-", "0"])
        elements.append(_make_table(c_rows, [56 * mm, 32 * mm, 14 * mm, 26 * mm, 22 * mm, 32 * mm]))

        # Week-by-week Top 10
        for wt in ydata.get("weekly_tables", []):
            elements.append(Paragraph(f"{wt['label']} (Top 3 highlighted as Weekly Toppers)", subsec_style))
            w_rows = [["#", "Name", "Reg No", "Sec", "Solved", "Subs"]]
            for e in wt.get("entries", []):
                w_rows.append([
                    str(e["rank"]),
                    e["name"][:32],
                    e["register_number"],
                    e["section"],
                    str(e["solved_this_week"]),
                    str(e["submissions"]),
                ])
            if len(w_rows) == 1:
                w_rows.append(["-", "No problems solved this week", "-", "-", "0", "0"])
            elements.append(_make_table(w_rows, [12 * mm, 68 * mm, 34 * mm, 14 * mm, 26 * mm, 28 * mm], highlight_top3=True))

    doc.build(elements)
    return out_path


def generate_excel_report(payload: Dict[str, Any], out_path: Path) -> Path:
    """Render an Excel workbook with Summary + 1st/2nd/3rd Year sheets (no charts)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    top3_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    bold_font = Font(bold=True)

    # Summary sheet
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["Chennai Institute of Technology - Department of Information Technology"])
    ws_sum.append([f"LeetCode Tracker Monthly Report: {payload['month_label']}"])
    ws_sum.append(["Partial Data Note", "Some weeks estimated from recent submissions" if payload.get("has_estimated") else "All weeks exact"])
    ws_sum.append([])
    ws_sum.append(["Year", "Total Students", "Problems Solved", "Total Submissions", "Active Students", "Needs Attention (0 solved)"])
    for c in ws_sum[5]:
        c.fill = header_fill
        c.font = header_font

    year_names = {"1": "1st Year", "2": "2nd Year", "3": "3rd Year"}
    for yr_key in ["1", "2", "3"]:
        sm = payload["years"][yr_key]["summary"]
        ws_sum.append([
            year_names[yr_key],
            sm["students"],
            sm["problems_solved"],
            sm["submissions"],
            sm["active_students"],
            sm["needs_attention_count"],
        ])

    for yr_key in ["1", "2", "3"]:
        ws = wb.create_sheet(title=year_names[yr_key])
        ydata = payload["years"][yr_key]

        ws.append([f"{year_names[yr_key]} - Monthly Top 10"])
        ws.append(["Rank", "Name", "Register Number", "Section", "Solved", "Easy", "Medium", "Hard", "Submissions"])
        r_hdr = ws.max_row
        for c in ws[r_hdr]:
            c.fill = header_fill
            c.font = header_font
        for r in ydata["monthly_top_10"]:
            ws.append([r["rank"], r["name"], r["register_number"], r["section"], r["solved"], r["easy"], r["medium"], r["hard"], r["submissions"]])
            if r["rank"] <= 3:
                for c in ws[ws.max_row]:
                    c.fill = top3_fill
                    c.font = bold_font

        ws.append([])
        ws.append(["Most Consistent (Weekly Top 10 Appearances)"])
        ws.append(["Name", "Register Number", "Section", "Appearances", "Best Rank", "Total Solved in Top 10"])
        for c in ws[ws.max_row]:
            c.fill = header_fill
            c.font = header_font
        for r in ydata["most_consistent"]:
            ws.append([r["name"], r["register_number"], r["section"], r["appearances"], r["best_rank"], r["total_solved_in_top10"]])

        for wt in ydata["weekly_tables"]:
            ws.append([])
            ws.append([wt["label"]])
            ws.append(["Rank", "Name", "Register Number", "Section", "Solved This Week", "Submissions"])
            for c in ws[ws.max_row]:
                c.fill = header_fill
                c.font = header_font
            for e in wt["entries"]:
                ws.append([e["rank"], e["name"], e["register_number"], e["section"], e["solved_this_week"], e["submissions"]])
                if e["rank"] <= 3:
                    for c in ws[ws.max_row]:
                        c.fill = top3_fill
                        c.font = bold_font

        ws.append([])
        ws.append(["Needs Attention (0 solved for entire month)"])
        ws.append(["Name", "Register Number", "Section", "LeetCode Username", "Submissions"])
        for c in ws[ws.max_row]:
            c.fill = header_fill
            c.font = header_font
        for r in ydata["needs_attention"]:
            ws.append([r["name"], r["register_number"], r["section"], r["leetcode_username"], r["submissions"]])

    for sheet in wb.worksheets:
        for col in sheet.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            sheet.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 40)
            for cell in col:
                cell.alignment = Alignment(vertical="center")

    wb.save(str(out_path))
    return out_path


def generate_monthly_report(
    db: Session,
    month_str: str,
    force: bool = False,
    belongs_to: Optional[str] = None,
) -> MonthlyReport:
    """Build, export PDF & Excel, and persist MonthlyReport row for YYYY-MM."""
    existing = db.query(MonthlyReport).filter(MonthlyReport.month == month_str).first()
    if existing and not force:
        return existing

    payload = build_monthly_report_payload(db, month_str, belongs_to=belongs_to)
    status = "partial" if payload.get("has_estimated") else "complete"
    pdf_path = REPORTS_DIR / f"leetcode_report_{month_str}.pdf"
    xlsx_path = REPORTS_DIR / f"leetcode_report_{month_str}.xlsx"

    generate_pdf_report(payload, pdf_path)
    generate_excel_report(payload, xlsx_path)

    now_utc = datetime.now(timezone.utc)
    if existing:
        existing.generated_at = now_utc
        existing.status = status
        existing.json_payload = json.dumps(payload)
        existing.pdf_path = str(pdf_path)
        existing.xlsx_path = str(xlsx_path)
        db.commit()
        db.refresh(existing)
        return existing

    report = MonthlyReport(
        month=month_str,
        generated_at=now_utc,
        status=status,
        json_payload=json.dumps(payload),
        pdf_path=str(pdf_path),
        xlsx_path=str(xlsx_path),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def auto_generate_completed_months(db: Session, belongs_to: Optional[str] = None) -> List[str]:
    """Find any completed months with frozen weeks that do not yet have a report and generate them."""
    frozen_weeks = db.query(WeeklySummary.week_start).distinct().all()
    if not frozen_weeks:
        return []
    rule = (belongs_to or WEEK_BELONGS_TO).strip().lower()
    candidate_months = set()
    for (mon,) in frozen_weeks:
        anchor = mon + timedelta(days=6) if rule in ("saturday", "sunday_end", "end") else mon
        candidate_months.add(f"{anchor.year:04d}-{anchor.month:02d}")

    generated: List[str] = []
    for m_str in sorted(candidate_months):
        already = db.query(MonthlyReport.id).filter(MonthlyReport.month == m_str).first()
        if already:
            continue
        if is_month_complete(db, m_str, belongs_to=belongs_to):
            generate_monthly_report(db, m_str, force=False, belongs_to=belongs_to)
            generated.append(m_str)
    return generated
