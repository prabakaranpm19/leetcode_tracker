"""SQLAlchemy ORM models for students, snapshots, daily submissions, and fetch runs."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Student(Base):
    __tablename__ = "students"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    register_number = Column(String(40), unique=True, nullable=False, index=True)
    year = Column(Integer, nullable=False)
    section = Column(String(10), nullable=False)
    leetcode_username = Column(String(80), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    is_demo = Column(Boolean, default=False, nullable=False, index=True)
    fetch_status = Column(String(20), default="pending", nullable=False)  # ok / not_found / private / error / pending
    fetch_error_detail = Column(String(255), nullable=True)
    last_fetched_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    snapshots = relationship(
        "Snapshot",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="Snapshot.fetched_at",
    )
    daily_submissions = relationship(
        "DailySubmission",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="DailySubmission.date",
    )
    accepted_submissions = relationship(
        "AcceptedSubmission",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="AcceptedSubmission.accepted_at",
    )


class Snapshot(Base):
    __tablename__ = "snapshots"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    fetched_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    total_solved = Column(Integer, default=0, nullable=False)
    easy_solved = Column(Integer, default=0, nullable=False)
    medium_solved = Column(Integer, default=0, nullable=False)
    hard_solved = Column(Integer, default=0, nullable=False)
    total_submissions = Column(Integer, default=0, nullable=False)
    ranking = Column(Integer, nullable=True)
    streak = Column(Integer, default=0, nullable=False)
    total_active_days = Column(Integer, default=0, nullable=False)

    student = relationship("Student", back_populates="snapshots")


class DailySubmission(Base):
    __tablename__ = "daily_submissions"
    __table_args__ = (UniqueConstraint("student_id", "date", name="uq_student_date"),)

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    submission_count = Column(Integer, default=0, nullable=False)

    student = relationship("Student", back_populates="daily_submissions")


class AcceptedSubmission(Base):
    __tablename__ = "accepted_submissions"
    __table_args__ = (
        UniqueConstraint("student_id", "title_slug", "accepted_at", name="uq_student_slug_accepted_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    title_slug = Column(String(200), nullable=False)
    title = Column(String(255), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=False, index=True)

    student = relationship("Student", back_populates="accepted_submissions")


class FetchRun(Base):
    __tablename__ = "fetch_runs"

    id = Column(Integer, primary_key=True, index=True)
    started_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), default="running", nullable=False)  # running / completed / failed
    total_students = Column(Integer, default=0, nullable=False)
    success_count = Column(Integer, default=0, nullable=False)
    failure_count = Column(Integer, default=0, nullable=False)
    trigger = Column(String(30), default="manual", nullable=False)
    notes = Column(Text, nullable=True)
