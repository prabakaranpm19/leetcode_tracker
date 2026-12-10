"""Tests for fetch lock (no overlapping runs), cooldowns, faculty PIN, username cleanup, and demo deletion."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import create_admin_token
from app.config import FACULTY_PIN, RUNTIME_SETTINGS
from app.database import Base, get_db
from app.fetcher import _fetch_lock, get_manual_cooldown_remaining, run_fetch_all
from app.main import app
from app.models import FetchRun, Student
from app.routes.admin import clean_leetcode_username


@pytest.fixture()
def client_and_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


@pytest.mark.asyncio
async def test_no_overlapping_fetch_runs():
    """When _fetch_lock is held, run_fetch_all must immediately return already_running."""
    await _fetch_lock.acquire()
    try:
        res = await run_fetch_all(trigger="manual")
        assert res["status"] == "already_running"
    finally:
        _fetch_lock.release()


@pytest.mark.asyncio
async def test_refresh_start_rejects_when_locked(client_and_db):
    client, _ = client_and_db
    await _fetch_lock.acquire()
    try:
        resp = client.post("/api/refresh/start", json={"pin": FACULTY_PIN})
        assert resp.status_code == 409
    finally:
        _fetch_lock.release()


def test_manual_refresh_cooldown_and_pin(client_and_db):
    client, TestingSession = client_and_db

    # Wrong PIN -> 401
    bad = client.post("/api/refresh/start", json={"pin": "wrong-pin"})
    assert bad.status_code == 401

    # Recent finished manual run -> 429 cooldown
    db = TestingSession()
    old_cooldown = RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"]
    RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"] = 5
    try:
        db.add(
            FetchRun(
                started_at=datetime.now(timezone.utc) - timedelta(minutes=2),
                finished_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                status="completed",
                trigger="manual",
                total_students=10,
                success_count=10,
                failure_count=0,
            )
        )
        db.commit()

        assert get_manual_cooldown_remaining(db) > 0
        resp = client.post("/api/refresh/start", json={"pin": FACULTY_PIN})
        assert resp.status_code == 429
        assert "Retry-After" in resp.headers
    finally:
        RUNTIME_SETTINGS["manual_refresh_cooldown_minutes"] = old_cooldown
        db.close()


def test_demo_cleanup_preserves_real_students(client_and_db):
    client, TestingSession = client_and_db
    db = TestingSession()
    db.add(
        Student(
            name="Real Student",
            register_number="22IT900",
            year=3,
            section="A",
            leetcode_username="neal_wu",
            is_demo=False,
            fetch_status="ok",
        )
    )
    db.add(
        Student(
            name="Demo Student",
            register_number="22IT999",
            year=3,
            section="A",
            leetcode_username="demo_user_1",
            is_demo=True,
            fetch_status="ok",
        )
    )
    db.commit()
    db.close()

    token = create_admin_token()
    res = client.delete("/api/admin/demo", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["deleted_demo_students"] == 1

    db = TestingSession()
    remaining = db.query(Student).all()
    assert len(remaining) == 1
    assert remaining[0].leetcode_username == "neal_wu"
    db.close()


def test_clean_leetcode_username():
    assert clean_leetcode_username("https://leetcode.com/u/neal_wu/") == "neal_wu"
    assert clean_leetcode_username("  @lee215  ") == "lee215"
    assert clean_leetcode_username("http://www.leetcode.com/votrubac") == "votrubac"
