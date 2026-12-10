# IT Department LeetCode Progress Tracker

A full-stack web application that tracks LeetCode progress for ~220 students in the Information Technology department and displays weekly and overall analytics on a responsive dashboard.

## Tech Stack
- **Backend**: Python 3.11+, FastAPI, Uvicorn, SQLAlchemy (SQLite), APScheduler, `httpx` (async)
- **Frontend**: Plain HTML, Tailwind CSS (CDN), Vanilla JavaScript, Chart.js (CDN) — served as static files by FastAPI (no Node build step)

## Project Structure
```text
app/
  main.py          # FastAPI app, static routes, lifespan hooks
  config.py        # .env configuration & IST timezone
  database.py      # SQLAlchemy engine & session setup
  models.py        # Student, Snapshot, DailySubmission, FetchRun
  fetcher.py       # Async LeetCode GraphQL client with rate-limiting & retries
  fetch_all.py     # CLI entry point: python -m app.fetch_all
  analytics.py     # Weekly/overall leaderboards, aggregations, heatmaps
  scheduler.py     # APScheduler periodic background fetch
  auth.py          # HMAC-signed admin session tokens
  seed_demo.py     # Demo data seeder: python -m app.seed_demo
  routes/
    public.py      # Public dashboard & student APIs
    admin.py       # Admin-protected upload, refresh, and error inspection APIs
static/
  index.html       # Main department dashboard
  students.html    # Searchable, filterable, sortable students directory
  student.html     # Individual student profile, 12-week chart, 90-day heatmap
  admin.html       # Admin login, CSV upload, manual refresh, error profiles
  js/
tests/
  test_analytics.py
students.csv       # Sample CSV template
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
- `ADMIN_PASSWORD` and `SESSION_SECRET` (for Admin Console access)
- `FACULTY_PIN` (short PIN for faculty to trigger manual refresh from the Dashboard)
- `FETCH_INTERVAL_MINUTES` (default `60` — auto-refresh interval, also editable live in Admin Settings)
- `MANUAL_REFRESH_COOLDOWN_MINUTES` (default `5` — minimum wait between manual refreshes)

## Running the App

### Option A: Demo Mode (no real LeetCode calls needed)
Seed 30 realistic demo students with 4+ weeks of snapshots:
```bash
python -m app.seed_demo
```
Start the server:
```bash
uvicorn app.main:app --reload
```
Open `http://localhost:8000` in your browser.
To remove demo data later (from CLI or via the Admin page):
```bash
python -m app.seed_demo --clear
```

### Option B: Real Department Data
1. Start the server: `uvicorn app.main:app --reload`
2. Go to `http://localhost:8000/admin` and sign in with your `ADMIN_PASSWORD`.
3. Upload your student roster CSV (see `students.csv` for the exact format):
   ```csv
   name,register_number,year,section,leetcode_username
   Aarav Sharma,22IT001,3,A,neal_wu
   ```
4. Click **Refresh All Now** in the Admin console, or run from the CLI:
   ```bash
   python -m app.fetch_all
   ```

## How Weekly Calculation Works

- **Week Window**: Monday `00:00:00` to Sunday `23:59:59` in `Asia/Kolkata` (IST).
- **Baseline Snapshot**: For any week, `newly_solved` is computed as:
  `latest_snapshot_in_or_before_week.total_solved - baseline_snapshot.total_solved`
  where `baseline_snapshot` is the **last snapshot on or before Monday 00:00 IST**.
- **First Week**: If a student has no snapshot before Monday 00:00 IST (their first week of tracking), their **first snapshot** is used as the baseline.
- **Submissions This Week**: Sum of `daily_submissions` (parsed from LeetCode's `submissionCalendar` converted to IST dates) from Monday through Sunday.
- **Top 10 Ranking**: Only active students with `fetch_status = ok` are ranked, ordered by:
  1. `newly_solved` (descending)
  2. `submissions_this_week` (descending)
  3. `hard_solved` this week (descending)
  4. `medium_solved` this week (descending)
  5. `easy_solved` this week (descending)

## How Refresh & Live Updates Work

- **Scheduled Auto-Refresh**: APScheduler runs every `FETCH_INTERVAL_MINUTES` (default 60) and fetches students ordered by `last_fetched_at` ascending (oldest-updated first), with max 5 concurrent requests, 0.5–1.0s random delays, and exponential backoff retries. An async lock ensures runs never overlap.
- **Faculty Manual Refresh**: Any faculty member can click **Refresh now** on the Dashboard, enter `FACULTY_PIN` (remembered for the browser session), and watch a live progress bar (`Updating 84 / 220...`) with a Cancel option. Cooldown (`MANUAL_REFRESH_COOLDOWN_MINUTES`, default 5) prevents accidental back-to-back runs.
- **Per-Student Refresh**: Clicking a student opens a slide-over drawer with a refresh icon to sync that individual student immediately (60s per-student rate limit).
- **Live Dashboard Polling**: The Dashboard polls `GET /api/status` every 20 seconds and silently refreshes charts/numbers with a toast notification whenever a background run completes.

## Running Tests
```bash
pytest -v
```

## Known Limitations
- **Unofficial GraphQL Endpoint**: LeetCode's `/graphql` endpoint is public but unofficial; schema changes or aggressive rate-limiting (HTTP 429) can occur. The fetcher caps concurrency at 5 requests with random 0.5–1.0s delays and exponential backoff retries.
- **Private Profiles**: Students whose LeetCode profiles or submission stats are private are marked `private` and excluded from weekly rankings while retaining any previously fetched snapshots.
- **SQLite Concurrency**: SQLite (configured with WAL mode) works well for ~220 students and periodic 6-hour writes, but is not suited for high-concurrency multi-worker writes. Run Uvicorn with a single worker (`--workers 1`) when using SQLite.

## Deployment (Render / Railway + Docker)

> **Important**: SQLite stores data in `./data/leetcode_tracker.db`. Both Render and Railway use ephemeral filesystems by default, so **you must attach a Persistent Disk / Volume** mounted at `/app/data` (or set `DATABASE_URL=sqlite:////data/leetcode_tracker.db` matching your mount path), otherwise your database will reset on every deploy.

### Deploy with Docker
```bash
docker build -t leetcode-tracker .
docker run -d -p 8000:8000 \
  -v leetcode_data:/app/data \
  -e ADMIN_PASSWORD="your-strong-password" \
  -e SESSION_SECRET="your-random-hex-secret" \
  leetcode-tracker
```

### Render
1. Create a new **Web Service** connected to your repo (Docker runtime, or Python runtime with start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
2. Add a **Persistent Disk** mounted at `/app/data`.
3. Set environment variables (`DATABASE_URL=sqlite:////app/data/leetcode_tracker.db`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `FETCH_INTERVAL_HOURS=6`).

### Railway
1. Deploy from GitHub repo (auto-detects `Dockerfile`).
2. Add a **Volume** mounted at `/app/data`.
3. Set the same environment variables in the Railway service dashboard.
