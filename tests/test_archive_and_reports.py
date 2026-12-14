"""Tests for weekly freeze archive, monthly report aggregation, and Year 1/2/3 ranking."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import IST
from app.database import Base
from app.freeze_weeks import backfill_frozen_weeks, freeze_week
from app.models import DailySubmission, MonthlyReport, Snapshot, Student, WeeklyResult
from app.analytics import get_weekly_leaderboard
from app.reports import (
    auto_generate_completed_months,
    build_monthly_report_payload,
    generate_monthly_report,
    get_weeks_for_month,
    is_month_complete,
)


def _make_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def _ist_to_utc(y: int, m: int, d: int, hh: int = 12, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(timezone.utc)


def test_freeze_no_overwrite_and_immutability_after_later_snapshots():
    db = _make_session()
    s1 = Student(name="Alice", register_number="26ITA01", year=1, section="A", leetcode_username="alice1", fetch_status="ok")
    s2 = Student(name="Bob", register_number="26ITA02", year=1, section="A", leetcode_username="bob1", fetch_status="ok")
    db.add_all([s1, s2])
    db.flush()

    # Week: 2026-11-29 (Sun) to 2026-12-05 (Sat)
    db.add_all([
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 11, 28, 23, 0), total_solved=10, easy_solved=8, medium_solved=2, hard_solved=0),
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 12, 5, 23, 30), total_solved=20, easy_solved=14, medium_solved=5, hard_solved=1),
        Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(2026, 11, 28, 23, 0), total_solved=5, easy_solved=5, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(2026, 12, 5, 23, 30), total_solved=8, easy_solved=8, medium_solved=0, hard_solved=0),
    ])
    db.commit()

    res1 = freeze_week(db, date(2026, 11, 29), force=False)
    assert res1["status"] == "frozen"

    # Attempt to freeze again without force -> skipped
    res_skip = freeze_week(db, date(2026, 11, 29), force=False)
    assert res_skip["status"] == "skipped"

    # Add later snapshots in the following week and even backdated/late snapshot; frozen result stays unchanged
    db.add(Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(2026, 12, 6, 10, 0), total_solved=100, easy_solved=80, medium_solved=15, hard_solved=5))
    db.commit()

    lb = get_weekly_leaderboard(db, week_param="2026-11-29", year=1)
    assert lb["is_frozen"] is True
    assert lb["entries"][0]["name"] == "Alice"
    assert lb["entries"][0]["newly_solved"] == 10
    assert lb["entries"][1]["name"] == "Bob"
    assert lb["entries"][1]["newly_solved"] == 3


def test_backfill_freezes_past_completed_weeks():
    db = _make_session()
    s1 = Student(name="Kavin", register_number="26ITB01", year=1, section="B", leetcode_username="kavin1", fetch_status="ok")
    db.add(s1)
    db.flush()

    db.add_all([
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 11, 23, 12, 0), total_solved=5, easy_solved=5, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 11, 29, 22, 0), total_solved=12, easy_solved=10, medium_solved=2, hard_solved=0),
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 12, 6, 22, 0), total_solved=19, easy_solved=15, medium_solved=4, hard_solved=0),
    ])
    db.commit()

    outcomes = backfill_frozen_weeks(db)
    frozen_starts = [o["week_start"] for o in outcomes if o["status"] == "frozen"]
    assert "2026-11-22" in frozen_starts
    assert "2026-11-29" in frozen_starts


def test_month_assignment_sunday_start_rule():
    # Sun-Sat weeks: Nov 29 (Sun) - Dec 5 (Sat) belongs to November, NOT December.
    # Dec 27 (Sun) - Jan 2 (Sat) belongs to December!
    nov_weeks = get_weeks_for_month("2026-11", belongs_to="sunday")
    dec_weeks = get_weeks_for_month("2026-12", belongs_to="sunday")
    assert (date(2026, 11, 29), date(2026, 12, 5)) in nov_weeks
    assert (date(2026, 11, 29), date(2026, 12, 5)) not in dec_weeks
    assert (date(2026, 12, 27), date(2027, 1, 2)) in dec_weeks


def test_monthly_top10_most_consistent_and_complete_check(tmp_path: Path, monkeypatch):
    import app.reports as reports_mod
    monkeypatch.setattr(reports_mod, "REPORTS_DIR", tmp_path)

    db = _make_session()
    s1 = Student(name="Topper", register_number="26ITA10", year=1, section="A", leetcode_username="topper1", fetch_status="ok")
    s2 = Student(name="HardTie", register_number="26ITB10", year=1, section="B", leetcode_username="hardtie1", fetch_status="ok")
    s3 = Student(name="ZeroKid", register_number="26ITC10", year=1, section="C", leetcode_username="zerokid1", fetch_status="ok")
    db.add_all([s1, s2, s3])
    db.flush()

    # Use November 2026 (completed month relative to 2026-12-14)
    # Mondays in Nov 2026: Nov 2, Nov 9, Nov 16, Nov 23, Nov 30
    nov_weeks = get_weeks_for_month("2026-11", belongs_to="monday")
    assert len(nov_weeks) == 5

    # Baseline before Nov 2
    db.add_all([
        Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(2026, 11, 1, 20, 0), total_solved=10, easy_solved=10, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(2026, 11, 1, 20, 0), total_solved=10, easy_solved=10, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s3.id, fetched_at=_ist_to_utc(2026, 11, 1, 20, 0), total_solved=5, easy_solved=5, medium_solved=0, hard_solved=0),
    ])

    # Freeze only first 4 weeks -> month is NOT complete yet
    for idx, (mon, sun) in enumerate(nov_weeks[:4], start=1):
        db.add(Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(sun.year, sun.month, sun.day, 22, 0), total_solved=10 + idx * 2, easy_solved=10 + idx * 2, medium_solved=0, hard_solved=0))
        db.add(Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(sun.year, sun.month, sun.day, 22, 0), total_solved=10 + idx * 2, easy_solved=10, medium_solved=idx, hard_solved=idx))
        db.commit()
        freeze_week(db, mon)

    assert is_month_complete(db, "2026-11") is False
    assert auto_generate_completed_months(db) == []

    # Freeze the 5th week (Nov 30..Dec 6)
    mon5, sun5 = nov_weeks[4]
    db.add(Snapshot(student_id=s1.id, fetched_at=_ist_to_utc(sun5.year, sun5.month, sun5.day, 22, 0), total_solved=20, easy_solved=20, medium_solved=0, hard_solved=0))
    db.add(Snapshot(student_id=s2.id, fetched_at=_ist_to_utc(sun5.year, sun5.month, sun5.day, 22, 0), total_solved=20, easy_solved=10, medium_solved=5, hard_solved=5))
    db.commit()
    freeze_week(db, mon5)

    assert is_month_complete(db, "2026-11") is True
    generated = auto_generate_completed_months(db)
    assert generated == ["2026-11"]

    row = db.query(MonthlyReport).filter(MonthlyReport.month == "2026-11").first()
    assert row is not None
    assert Path(row.pdf_path).exists()
    assert Path(row.xlsx_path).exists()

    payload = build_monthly_report_payload(db, "2026-11")
    y1 = payload["years"]["1"]
    # Both s1 and s2 solved 10 in November, but s2 has 5 hard -> s2 ranks #1!
    assert y1["monthly_top_10"][0]["name"] == "HardTie"
    assert y1["monthly_top_10"][1]["name"] == "Topper"
    assert y1["most_consistent"][0]["appearances"] == 5
    assert any(n["name"] == "ZeroKid" for n in y1["needs_attention"])

    # Regenerate works
    regen = generate_monthly_report(db, "2026-11", force=True)
    assert regen.id == row.id


def test_year1_2_3_and_section_filter_keep_ranking_rules():
    db = _make_session()
    s1 = Student(name="Y1A", register_number="26ITA99", year=1, section="A", leetcode_username="y1a", fetch_status="ok")
    s2 = Student(name="Y1D", register_number="26ITD99", year=1, section="D", leetcode_username="y1d", fetch_status="ok")
    s3 = Student(name="Y2A", register_number="24ITA99", year=2, section="A", leetcode_username="y2a", fetch_status="ok")
    db.add_all([s1, s2, s3])
    db.flush()

    now_utc = datetime.now(timezone.utc)
    base_utc = now_utc - timedelta(days=7)
    for st, base_s, end_s in [(s1, 0, 4), (s2, 0, 7), (s3, 0, 9)]:
        db.add_all([
            Snapshot(student_id=st.id, fetched_at=base_utc, total_solved=base_s, easy_solved=base_s, medium_solved=0, hard_solved=0),
            Snapshot(student_id=st.id, fetched_at=now_utc, total_solved=end_s, easy_solved=end_s, medium_solved=0, hard_solved=0),
        ])
    db.commit()

    lb_y1 = get_weekly_leaderboard(db, week_param="current", year=1)
    assert [e["name"] for e in lb_y1["entries"]] == ["Y1D", "Y1A"]

    lb_y1_a = get_weekly_leaderboard(db, week_param="current", year=1, section="A")
    assert [e["name"] for e in lb_y1_a["entries"]] == ["Y1A"]


def test_students_excel_export_endpoint():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    res = client.get("/api/students/export/xlsx")
    assert res.status_code == 200
    assert "spreadsheetml.sheet" in res.headers.get("content-type", "")
    assert res.content[:2] == b"PK"  # Valid XLSX (ZIP) header
