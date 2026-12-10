"""Seed script to populate ~30 realistic demo students over 4 weeks.

Usage:
    python -m app.seed_demo          # Seed or reset demo data
    python -m app.seed_demo --clear  # Remove demo data only
"""

import argparse
import random
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import or_

from app.analytics import get_week_bounds
from app.config import IST
from app.database import SessionLocal, init_db
from app.models import DailySubmission, Snapshot, Student

FIRST_NAMES = [
    "Aarav", "Aditi", "Akash", "Ananya", "Arjun", "Bhavana", "Charan", "Deepika",
    "Dev", "Divya", "Gautam", "Harini", "Ishaan", "Janani", "Karthik", "Kavya",
    "Lakshmi", "Manoj", "Meera", "Nikhil", "Nivedita", "Pranav", "Priya", "Rahul",
    "Riya", "Rohan", "Sahana", "Sanjay", "Shreya", "Vikram",
]

LAST_NAMES = [
    "Sharma", "Nair", "Verma", "Iyer", "Raj", "Krishnan", "Menon", "Reddy",
    "Patel", "Kumar", "Subramanian", "Sundar", "Balan", "Gupta", "Rao",
]


def clear_demo_students(db) -> int:
    demos = (
        db.query(Student)
        .filter(or_(Student.is_demo.is_(True), Student.leetcode_username.like("demo_%")))
        .all()
    )
    count = len(demos)
    for s in demos:
        db.delete(s)
    db.commit()
    return count


def seed_demo_data() -> None:
    init_db()
    db = SessionLocal()
    rng = random.Random(42)

    try:
        removed = clear_demo_students(db)
        if removed:
            print(f"Cleared {removed} existing demo student(s).")

        today_ist = datetime.now(IST).date()
        cur_mon, _, _, _ = get_week_bounds(today_ist)

        # Build snapshot timestamps: 4 previous weeks + current week (2 snapshots per week)
        # Ensure we have snapshots before each Monday 00:00 IST and within each week
        snap_offsets_days = [
            -28, -25, -22,  # 4 weeks ago
            -21, -18, -15,  # 3 weeks ago
            -14, -11, -8,   # 2 weeks ago
            -7, -4, -1,     # last week
            0,              # current week start (Monday 09:00 IST)
        ]

        now_utc = datetime.now(timezone.utc)
        now_ist = now_utc.astimezone(IST)

        for idx in range(30):
            first = FIRST_NAMES[idx % len(FIRST_NAMES)]
            last = LAST_NAMES[idx % len(LAST_NAMES)]
            name = f"{first} {last}"
            year = (idx % 4) + 1
            section = ["A", "B", "C"][idx % 3]
            reg_prefix = 26 - year
            reg_no = f"{reg_prefix}IT{idx + 1:03d}"
            username = f"demo_{first.lower()}_{idx + 1}"

            # Make 28 ok, 1 not_found, 1 private so Admin errors view is testable
            if idx == 28:
                status = "not_found"
                err_detail = "User not found on LeetCode"
            elif idx == 29:
                status = "private"
                err_detail = "Submission stats unavailable or private"
            else:
                status = "ok"
                err_detail = None

            student = Student(
                name=name,
                register_number=reg_no,
                year=year,
                section=section,
                leetcode_username=username,
                is_active=True,
                is_demo=True,
                fetch_status=status,
                fetch_error_detail=err_detail,
                last_fetched_at=now_utc,
            )
            db.add(student)
            db.flush()

            if status != "ok":
                continue

            # Starting baseline solved counts
            easy = rng.randint(15, 140)
            medium = rng.randint(8, 130)
            hard = rng.randint(1, 45)
            total_subs = (easy + medium + hard) * rng.randint(2, 3)
            ranking = rng.randint(25000, 850000)

            for offset in snap_offsets_days:
                snap_date = cur_mon + timedelta(days=offset)
                snap_dt_ist = datetime.combine(snap_date, time(10, 0), tzinfo=IST)
                if snap_dt_ist > now_ist:
                    continue

                # Increment solved counts realistically
                e_inc = rng.randint(0, 4)
                m_inc = rng.randint(0, 4)
                h_inc = rng.randint(0, 2) if idx < 12 else rng.randint(0, 1)
                easy += e_inc
                medium += m_inc
                hard += h_inc
                total = easy + medium + hard
                total_subs += (e_inc + m_inc + h_inc) * rng.randint(1, 3)
                ranking = max(5000, ranking - (e_inc + m_inc + h_inc) * 400)

                db.add(
                    Snapshot(
                        student_id=student.id,
                        fetched_at=snap_dt_ist.astimezone(timezone.utc),
                        total_solved=total,
                        easy_solved=easy,
                        medium_solved=medium,
                        hard_solved=hard,
                        total_submissions=total_subs,
                        ranking=ranking,
                        streak=rng.randint(0, 21),
                        total_active_days=rng.randint(15, 85),
                    )
                )

            # Add one very recent snapshot for "now" if today is past Monday 10:00 IST
            if now_ist > datetime.combine(cur_mon, time(10, 0), tzinfo=IST):
                e_inc = rng.randint(0, 5)
                m_inc = rng.randint(0, 5)
                h_inc = rng.randint(0, 2) if idx < 10 else 0
                easy += e_inc
                medium += m_inc
                hard += h_inc
                db.add(
                    Snapshot(
                        student_id=student.id,
                        fetched_at=now_utc,
                        total_solved=easy + medium + hard,
                        easy_solved=easy,
                        medium_solved=medium,
                        hard_solved=hard,
                        total_submissions=total_subs + (e_inc + m_inc + h_inc) * 2,
                        ranking=ranking,
                        streak=rng.randint(1, 25),
                        total_active_days=rng.randint(20, 90),
                    )
                )

            # 90 days of daily submissions
            for day_back in range(90):
                d = today_ist - timedelta(days=day_back)
                if rng.random() < (0.65 if idx < 15 else 0.35):
                    db.add(
                        DailySubmission(
                            student_id=student.id,
                            date=d,
                            submission_count=rng.randint(1, 10),
                        )
                    )

        db.commit()
        print("Seeded 30 demo students (28 active/ok, 1 not_found, 1 private) with 4+ weeks of snapshots.")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed or clear demo data.")
    parser.add_argument("--clear", action="store_true", help="Remove demo data only.")
    args = parser.parse_args()

    if args.clear:
        init_db()
        db = SessionLocal()
        try:
            removed = clear_demo_students(db)
            print(f"Cleared {removed} demo student(s).")
        finally:
            db.close()
    else:
        seed_demo_data()


if __name__ == "__main__":
    main()
