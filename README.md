# IT Department LeetCode Progress Tracker

A full-stack web application that tracks LeetCode progress for Information Technology department students (1st, 2nd, and 3rd Year) at Chennai Institute of Technology, displaying weekly leaderboards, frozen historical archives, and automated monthly PDF/Excel reports.

## Tech Stack
- **Backend**: Python 3.11+, FastAPI, Uvicorn, SQLAlchemy (SQLite), APScheduler, `httpx` (async)
- **Reports**: ReportLab (PDF with CIT branding), OpenPyXL (Excel)
- **Frontend**: Plain HTML, Tailwind CSS (CDN), Vanilla JavaScript — served as static files by FastAPI (no Node build step, no charts)

## Project Structure
```text
app/
  main.py          # FastAPI app, static routes, lifespan hooks
  config.py        # .env configuration & IST timezone
  database.py      # SQLAlchemy engine & session setup
  models.py        # Student, Snapshot, DailySubmission, AcceptedSubmission, FetchRun, WeeklyResult, WeeklySummary, MonthlyReport
  fetcher.py       # Async LeetCode GraphQL client with rate-limiting & exponential backoff
  fetch_all.py     # CLI entry point: python -m app.fetch_all
  freeze_weeks.py  # Weekly freeze & backfill CLI: python -m app.freeze_weeks --backfill
  reports.py       # Monthly report aggregation, PDF & Excel generation
  analytics.py     # Weekly/overall leaderboards, frozen archive reads, student directory
  scheduler.py     # APScheduler periodic fetch, Sunday week-close, Monday freeze, daily report check
  auth.py          # HMAC-signed admin session tokens & faculty PIN verification
  seed_demo.py     # Demo data seeder: python -m app.seed_demo
  routes/
    public.py      # Public dashboard, year pages, students, monthly reports, faculty refresh APIs
    admin.py       # Admin-protected upload, refresh, freeze, report generation, settings, error APIs
static/
  index.html       # Home: CIT & Siragu slogans, summary numbers, 1st/2nd/3rd Year Top 3 cards
  year.html        # Year-wise Top 10 Performers (/year/1, /year/2, /year/3)
  reports.html     # Monthly Reports viewer + PDF & Excel downloads (/reports)
  students.html    # Searchable, filterable, sortable students directory + slide-over drawer
  admin.html       # Admin console (roster upload, refresh/freeze/report control, errors, settings)
  js/ & css/
tests/
  test_analytics.py
  test_refresh.py
  test_archive_and_reports.py
sample_students.csv
Dockerfile
```

## Setup Steps

1. **Create and activate a virtual environment** (recommended):
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and configure:
   - `DATABASE_URL` (default `sqlite:///./data/leetcode_tracker.db`)
   - `ADMIN_PASSWORD` and `SESSION_SECRET` (for Admin Console access)
   - `FACULTY_PIN` (short PIN for faculty to trigger manual refresh from the header)
   - `SIRAGU_SLOGAN` (Siragu tagline displayed on Home & PDF reports)
   - `FETCH_INTERVAL_MINUTES` (default `60` — auto-refresh interval, editable live in Admin Settings)
   - `MANUAL_REFRESH_COOLDOWN_MINUTES` (default `5` — cooldown between manual refreshes)
   - `WEEK_BELONGS_TO` (`monday` by default — a week belongs to the month in which its Monday falls)

4. **Run the application**:
   ```bash
   uvicorn app.main:app --reload
   ```
   Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Importing Student Rosters

1. Prepare a CSV matching [sample_students.csv](sample_students.csv):
   ```csv
   name,register_number,year,section,leetcode_username
   Aarav Sharma,210400000001,1,A,demo_aarav_sharma
   ```
   - `register_number` is stored as text and used as the upsert key (re-importing updates existing students without creating duplicates).
   - Full LeetCode profile URLs, `@` prefixes, and whitespace in `leetcode_username` are stripped automatically.
2. Upload via **Admin -> Roster Upload** (drag-and-drop with per-row preview validation).
3. Run a manual fetch from **Admin -> Refresh Control** or via CLI:
   ```bash
   python -m app.fetch_all
   ```

## Weekly Ranking, Freeze Archive & Monthly Reports

- **Week Definition**: Monday `00:00:00` to Sunday `23:59:59` in `Asia/Kolkata` (IST).
- **Ranking Rule**: Ranked by **problems solved this week** (`solved_this_week DESC`), tie-broken by `hard DESC`, then `medium DESC`, then `easy DESC`, then `submissions_this_week DESC`, then `name ASC`. Only `fetch_status = ok` profiles are ranked.
- **First-Week Baseline**: When no snapshot exists on or before Monday `00:00` IST, the tracker estimates solved problems from distinct `accepted_submissions` (`recentAcSubmissionList`, marked `estimated_from_recent`). Once a real baseline snapshot exists, snapshot difference is the source of truth.
- **Weekly Freeze Archive**:
  - Sunday `23:30` IST: `week_close` fetch runs.
  - Monday `00:30` IST: the completed week is frozen into `weekly_results` (Top 10 per year) and `weekly_summaries`. Already-frozen weeks are never overwritten unless an admin explicitly clicks **Re-freeze Last Week**.
  - On startup, any past completed unfrozen week is frozen automatically (catch-up).
  - Manual backfill CLI:
    ```bash
    python -m app.freeze_weeks --backfill
    ```
  - Past frozen weeks display a **Final** badge and load directly from the archive; the current week displays a **Live** badge.
- **Monthly Reports**:
  - A week belongs to the month in which its Monday falls (`WEEK_BELONGS_TO=monday`).
  - A month is complete when all of its weeks have ended and are frozen.
  - A daily job at `01:00` IST generates reports for completed months (web view + PDF + Excel in `reports/`), and admins can also generate/regenerate any month from **Admin -> Refresh Control**.

## Running Tests

```bash
python -m pytest -v
```

## Backup & Deployment Notes

- **SQLite Backup**: Regularly back up `data/leetcode_tracker.db` and `reports/` (for example via a daily cron `sqlite3 data/leetcode_tracker.db ".backup 'backup.db'"`). Never commit `.env`, `*.db`, `reports/`, or student CSV rosters to Git.
- **Docker**:
  ```bash
  docker build -t leetcode-tracker .
  docker run -p 8000:8000 -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports --env-file .env leetcode-tracker
  ```
- **Render / Railway**: Attach a persistent disk mounted at `/app/data` (and optionally `/app/reports`) so SQLite snapshots and frozen archives survive restarts.
