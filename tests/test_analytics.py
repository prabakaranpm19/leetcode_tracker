"""Unit tests for weekly analytics, Top 10 ranking, ties, rollovers, and fetcher parsing."""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.analytics import (
    compute_weekly_delta_from_snapshots,
    get_overview,
    get_week_bounds,
    get_weekly_leaderboard,
)
from app.config import IST
from app.database import Base
from app.fetcher import _parse_leetcode_payload, parse_submission_calendar
from app.models import AcceptedSubmission, DailySubmission, Snapshot, Student


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _ist_to_utc(y: int, m: int, d: int, hh: int = 12, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(timezone.utc)


def test_first_week_baseline_uses_first_snapshot(db_session):
    """If no snapshot exists before Monday 00:00 IST, use the student's first snapshot."""
    s = Student(
        name="First Week Student",
        register_number="22IT101",
        year=3,
        section="A",
        leetcode_username="fw_user",
        fetch_status="ok",
    )
    db_session.add(s)
    db_session.flush()

    # Monday Dec 7, 2026 .. Sunday Dec 13, 2026
    _, _, week_start_utc, week_end_utc = get_week_bounds(date(2026, 12, 9))

    # First snapshot on Tuesday Dec 8 -> total 100
    db_session.add(
        Snapshot(
            student_id=s.id,
            fetched_at=_ist_to_utc(2026, 12, 8, 10, 0),
            total_solved=100,
            easy_solved=50,
            medium_solved=40,
            hard_solved=10,
        )
    )
    # Second snapshot on Wednesday Dec 9 -> total 107
    db_session.add(
        Snapshot(
            student_id=s.id,
            fetched_at=_ist_to_utc(2026, 12, 9, 18, 0),
            total_solved=107,
            easy_solved=53,
            medium_solved=43,
            hard_solved=11,
        )
    )
    db_session.commit()
    db_session.refresh(s)

    delta = compute_weekly_delta_from_snapshots(s.snapshots, week_start_utc, week_end_utc)
    assert delta.newly_solved == 7
    assert delta.easy_solved == 3
    assert delta.medium_solved == 3
    assert delta.hard_solved == 1
    assert delta.end_total_solved == 107


def test_week_rollover_boundary_ist(db_session):
    """Snapshots before Monday 00:00 IST belong to previous week and serve as next week's baseline."""
    s = Student(
        name="Rollover Student",
        register_number="22IT102",
        year=3,
        section="A",
        leetcode_username="rollover_user",
        fetch_status="ok",
    )
    db_session.add(s)
    db_session.flush()

    # Week 1: Nov 30 - Dec 6, 2026
    # Week 2: Dec 7 - Dec 13, 2026
    # Snapshot on Sunday Dec 6 at 23:55 IST (belongs to Week 1)
    db_session.add(
        Snapshot(
            student_id=s.id,
            fetched_at=_ist_to_utc(2026, 12, 6, 23, 55),
            total_solved=200,
            easy_solved=100,
            medium_solved=80,
            hard_solved=20,
        )
    )
    # Snapshot on Monday Dec 7 at 00:05 IST (belongs to Week 2)
    db_session.add(
        Snapshot(
            student_id=s.id,
            fetched_at=_ist_to_utc(2026, 12, 7, 0, 5),
            total_solved=204,
            easy_solved=101,
            medium_solved=82,
            hard_solved=21,
        )
    )
    db_session.commit()
    db_session.refresh(s)

    _, _, w2_start, w2_end = get_week_bounds(date(2026, 12, 9))
    delta_w2 = compute_weekly_delta_from_snapshots(s.snapshots, w2_start, w2_end)
    assert delta_w2.newly_solved == 4
    assert delta_w2.hard_solved == 1


def test_weekly_leaderboard_tie_breaking_and_excluded_statuses(db_session):
    """Test Top 10 ranking tie-breakers and exclusion of private/not_found profiles."""
    today_ist = datetime.now(IST).date()
    mon, _, _, _ = get_week_bounds(today_ist)
    before_mon_utc = datetime.combine(mon - timedelta(days=1), datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)
    in_week_utc = datetime.combine(mon, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=12)

    def add_student(reg, uname, status, base_e, base_m, base_h, end_e, end_m, end_h, subs):
        st = Student(
            name=f"Student {reg}",
            register_number=reg,
            year=3,
            section="A",
            leetcode_username=uname,
            fetch_status=status,
        )
        db_session.add(st)
        db_session.flush()
        db_session.add(
            Snapshot(
                student_id=st.id,
                fetched_at=before_mon_utc,
                total_solved=base_e + base_m + base_h,
                easy_solved=base_e,
                medium_solved=base_m,
                hard_solved=base_h,
            )
        )
        db_session.add(
            Snapshot(
                student_id=st.id,
                fetched_at=in_week_utc,
                total_solved=end_e + end_m + end_h,
                easy_solved=end_e,
                medium_solved=end_m,
                hard_solved=end_h,
            )
        )
        if subs > 0:
            db_session.add(DailySubmission(student_id=st.id, date=mon, submission_count=subs))
        return st

    # All three ok students solve +5 this week:
    # u1: +5 solved, 10 subs, 1 hard
    add_student("22IT001", "u1", "ok", 10, 10, 0, 12, 12, 1, 10)
    # u2: +5 solved, 15 subs, 0 hard -> loses to u1 on hard solved despite more subs
    add_student("22IT002", "u2", "ok", 10, 10, 0, 15, 10, 0, 15)
    # u3: +5 solved, 15 subs, 2 hard -> beats u1 on hard solved
    add_student("22IT003", "u3", "ok", 10, 10, 0, 11, 12, 2, 15)
    # Private & not_found with +20 solved -> must NOT appear in leaderboard
    add_student("22IT004", "u_priv", "private", 10, 10, 0, 30, 10, 0, 50)
    add_student("22IT005", "u_miss", "not_found", 10, 10, 0, 30, 10, 0, 50)

    db_session.commit()

    lb = get_weekly_leaderboard(db_session, week_param="current", limit=10)
    usernames = [e["leetcode_username"] for e in lb["entries"]]
    assert usernames == ["u3", "u1", "u2"]
    assert lb["entries"][0]["rank"] == 1
    assert lb["entries"][0]["hard_solved"] == 2


def test_parse_submission_calendar_and_payload():
    """Verify submissionCalendar IST conversion and private/not_found payload parsing."""
    # 1704067200 = 2024-01-01 00:00:00 UTC = 2024-01-01 05:30:00 IST
    cal = parse_submission_calendar('{"1704067200": 4}')
    assert cal[date(2024, 1, 1)] == 4

    not_found = _parse_leetcode_payload("ghost", {"data": {"matchedUser": None}})
    assert not_found.status == "not_found"

    private_res = _parse_leetcode_payload(
        "hidden",
        {"data": {"matchedUser": {"username": "hidden", "submitStatsGlobal": None}}},
    )
    assert private_res.status == "private"


def test_year_and_section_filtered_leaderboard_and_overview(db_session):
    """Verify year=2 vs year=3, section=A/B filtering, tie-breaking, and overview(year=...)."""
    today_ist = datetime.now(IST).date()
    mon, _, _, _ = get_week_bounds(today_ist)
    before_mon_utc = datetime.combine(mon - timedelta(days=1), datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)
    in_week_utc = datetime.combine(mon, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=12)

    def add_student(reg, uname, year, section, solved_delta, subs, hard_delta=0):
        st = Student(
            name=f"Student {reg}",
            register_number=reg,
            year=year,
            section=section,
            leetcode_username=uname,
            fetch_status="ok",
        )
        db_session.add(st)
        db_session.flush()
        db_session.add(
            Snapshot(
                student_id=st.id,
                fetched_at=before_mon_utc,
                total_solved=50,
                easy_solved=30,
                medium_solved=15,
                hard_solved=5,
            )
        )
        db_session.add(
            Snapshot(
                student_id=st.id,
                fetched_at=in_week_utc,
                total_solved=50 + solved_delta,
                easy_solved=30 + (solved_delta - hard_delta),
                medium_solved=15,
                hard_solved=5 + hard_delta,
            )
        )
        if subs > 0:
            db_session.add(DailySubmission(student_id=st.id, date=mon, submission_count=subs))

    # Year 2
    add_student("25IT001", "y2_a1", 2, "A", solved_delta=8, subs=10)
    add_student("25IT002", "y2_b1", 2, "B", solved_delta=8, subs=14, hard_delta=1)
    add_student("25IT003", "y2_a2", 2, "A", solved_delta=4, subs=6)
    # Year 3
    add_student("24IT001", "y3_a1", 3, "A", solved_delta=12, subs=20)
    add_student("24IT002", "y3_c1", 3, "C", solved_delta=5, subs=5)

    db_session.commit()

    lb_y2 = get_weekly_leaderboard(db_session, week_param="current", limit=10, year=2)
    assert [e["leetcode_username"] for e in lb_y2["entries"]] == ["y2_b1", "y2_a1", "y2_a2"]

    lb_y2_sec_a = get_weekly_leaderboard(db_session, week_param="current", limit=10, year=2, section="A")
    assert [e["leetcode_username"] for e in lb_y2_sec_a["entries"]] == ["y2_a1", "y2_a2"]
    assert lb_y2_sec_a["entries"][0]["rank"] == 1

    lb_y3 = get_weekly_leaderboard(db_session, week_param="current", limit=10, year=3)
    assert [e["leetcode_username"] for e in lb_y3["entries"]] == ["y3_a1", "y3_c1"]

    ov_y2 = get_overview(db_session, year=2)
    assert ov_y2["total_students"] == 3
    assert ov_y2["total_solved_this_week"] == 20
    assert ov_y2["total_submissions_this_week"] == 30

    ov_y3 = get_overview(db_session, year=3)
    assert ov_y3["total_students"] == 2
    assert ov_y3["total_solved_this_week"] == 17


def test_more_solved_with_fewer_submissions_ranks_higher(db_session):
    """A student with fewer submissions but more solved problems must rank above one with more submissions."""
    today_ist = datetime.now(IST).date()
    mon, _, _, _ = get_week_bounds(today_ist)
    before_mon_utc = datetime.combine(mon - timedelta(days=1), datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)
    in_week_utc = datetime.combine(mon, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=12)

    s_fewer_subs = Student(name="Aarav", register_number="25IT101", year=2, section="A", leetcode_username="aarav", fetch_status="ok")
    s_many_subs = Student(name="Bala", register_number="25IT102", year=2, section="A", leetcode_username="bala", fetch_status="ok")
    db_session.add_all([s_fewer_subs, s_many_subs])
    db_session.flush()

    db_session.add_all([
        Snapshot(student_id=s_fewer_subs.id, fetched_at=before_mon_utc, total_solved=10, easy_solved=10, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s_fewer_subs.id, fetched_at=in_week_utc, total_solved=16, easy_solved=16, medium_solved=0, hard_solved=0),
        DailySubmission(student_id=s_fewer_subs.id, date=mon, submission_count=6),

        Snapshot(student_id=s_many_subs.id, fetched_at=before_mon_utc, total_solved=10, easy_solved=10, medium_solved=0, hard_solved=0),
        Snapshot(student_id=s_many_subs.id, fetched_at=in_week_utc, total_solved=12, easy_solved=12, medium_solved=0, hard_solved=0),
        DailySubmission(student_id=s_many_subs.id, date=mon, submission_count=50),
    ])
    db_session.commit()

    lb = get_weekly_leaderboard(db_session, week_param="current", limit=10)
    assert [e["leetcode_username"] for e in lb["entries"]] == ["aarav", "bala"]
    assert lb["entries"][0]["newly_solved"] == 6
    assert lb["entries"][1]["newly_solved"] == 2


def test_estimated_from_recent_single_snapshot_fallback(db_session):
    """First week with a single snapshot uses distinct accepted_submissions slugs and ranks by solved count."""
    today_ist = datetime.now(IST).date()
    mon, _, _, _ = get_week_bounds(today_ist)
    in_week_utc = datetime.combine(mon, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=10)

    s1 = Student(name="Alice", register_number="25IT201", year=2, section="B", leetcode_username="alice", fetch_status="ok")
    s2 = Student(name="Bob", register_number="25IT202", year=2, section="B", leetcode_username="bob", fetch_status="ok")
    s3 = Student(name="Charlie", register_number="25IT203", year=2, section="B", leetcode_username="charlie", fetch_status="ok")
    db_session.add_all([s1, s2, s3])
    db_session.flush()

    # Single snapshot each (no pre-Monday baseline)
    for st in (s1, s2, s3):
        db_session.add(Snapshot(student_id=st.id, fetched_at=in_week_utc, total_solved=50, easy_solved=30, medium_solved=20, hard_solved=0))

    # Alice: 3 distinct slugs, 3 submissions
    for idx, slug in enumerate(["two-sum", "add-two-numbers", "valid-parentheses"]):
        db_session.add(AcceptedSubmission(student_id=s1.id, title_slug=slug, title=slug, accepted_at=in_week_utc + timedelta(minutes=idx)))
    db_session.add(DailySubmission(student_id=s1.id, date=mon, submission_count=3))

    # Bob: 1 distinct slug (submitted twice), 40 submissions -> must rank BELOW Alice
    db_session.add(AcceptedSubmission(student_id=s2.id, title_slug="two-sum", title="Two Sum", accepted_at=in_week_utc))
    db_session.add(AcceptedSubmission(student_id=s2.id, title_slug="two-sum", title="Two Sum", accepted_at=in_week_utc + timedelta(minutes=5)))
    db_session.add(DailySubmission(student_id=s2.id, date=mon, submission_count=40))

    # Charlie: 0 solved, 0 subs
    db_session.commit()

    lb = get_weekly_leaderboard(db_session, week_param="current", limit=10, year=2, section="B")
    assert lb["has_estimated"] is True
    assert [e["leetcode_username"] for e in lb["entries"][:2]] == ["alice", "bob"]
    assert lb["entries"][0]["newly_solved"] == 3
    assert lb["entries"][0]["baseline"] == "estimated_from_recent"
    assert lb["entries"][1]["newly_solved"] == 1


def test_zero_solved_everyone_returns_empty(db_session):
    """If everyone has 0 solved this week, return empty entries so UI shows empty state."""
    today_ist = datetime.now(IST).date()
    mon, _, _, _ = get_week_bounds(today_ist)
    in_week_utc = datetime.combine(mon, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc) + timedelta(hours=10)

    s = Student(name="Zero", register_number="25IT301", year=2, section="A", leetcode_username="zero_u", fetch_status="ok")
    db_session.add(s)
    db_session.flush()
    db_session.add(Snapshot(student_id=s.id, fetched_at=in_week_utc, total_solved=20, easy_solved=20, medium_solved=0, hard_solved=0))
    db_session.add(DailySubmission(student_id=s.id, date=mon, submission_count=10))
    db_session.commit()

    lb = get_weekly_leaderboard(db_session, week_param="current", limit=10)
    assert lb["entries"] == []
