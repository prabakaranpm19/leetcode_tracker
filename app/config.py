"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

IST = ZoneInfo("Asia/Kolkata")

DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'leetcode_tracker.db'}")
ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin123")
FACULTY_PIN: str = os.getenv("FACULTY_PIN", "1234")
SESSION_SECRET: str = os.getenv("SESSION_SECRET", "dev-secret-change-me")
SIRAGU_SLOGAN: str = os.getenv(
    "SIRAGU_SLOGAN",
    "Skills, Innovation, Research, Artificial Intelligence, Global Competence, and University Credits",
)
WEEK_BELONGS_TO: str = os.getenv("WEEK_BELONGS_TO", "sunday").strip().lower()

_legacy_hours = os.getenv("FETCH_INTERVAL_HOURS")
_default_minutes = str(int(_legacy_hours) * 60) if _legacy_hours and not os.getenv("FETCH_INTERVAL_MINUTES") else "60"
FETCH_INTERVAL_MINUTES: int = max(1, int(os.getenv("FETCH_INTERVAL_MINUTES", _default_minutes)))
MANUAL_REFRESH_COOLDOWN_MINUTES: int = max(0, int(os.getenv("MANUAL_REFRESH_COOLDOWN_MINUTES", "5")))
FETCH_ON_STARTUP_IF_EMPTY: bool = os.getenv("FETCH_ON_STARTUP_IF_EMPTY", "true").lower() in ("1", "true", "yes")

MAX_CONCURRENT_REQUESTS: int = int(os.getenv("MAX_CONCURRENT_REQUESTS", "5"))
REQUEST_DELAY_MIN: float = float(os.getenv("REQUEST_DELAY_MIN", "0.5"))
REQUEST_DELAY_MAX: float = float(os.getenv("REQUEST_DELAY_MAX", "1.0"))
MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "3"))

# Mutable runtime settings (updated via Admin Settings tab without restart)
RUNTIME_SETTINGS = {
    "fetch_interval_minutes": FETCH_INTERVAL_MINUTES,
    "manual_refresh_cooldown_minutes": MANUAL_REFRESH_COOLDOWN_MINUTES,
}
