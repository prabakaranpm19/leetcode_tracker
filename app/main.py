"""FastAPI application entry point, static file serving, and lifecycle hooks."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import init_db
from app.routes import admin, public
from app.scheduler import maybe_trigger_startup_fetch, run_startup_archive_catchup, start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    run_startup_archive_catchup()
    start_scheduler()
    maybe_trigger_startup_fetch()
    yield
    stop_scheduler()


app = FastAPI(
    title="IT Department LeetCode Progress Tracker",
    description="Tracks weekly and overall LeetCode progress for IT department students.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(public.router)
app.include_router(admin.router)


@app.middleware("http")
async def no_cache_frontend_assets(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if not path.startswith("/api/") and (
        path in ("/", "/reports", "/students", "/student", "/admin")
        or path.startswith("/year/")
        or path.endswith((".html", ".js", ".css"))
    ):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def serve_dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/year/{year_num}", include_in_schema=False)
def serve_year_page(year_num: int):
    return FileResponse(STATIC_DIR / "year.html")


@app.get("/reports", include_in_schema=False)
def serve_reports_page():
    return FileResponse(STATIC_DIR / "reports.html")


@app.get("/students", include_in_schema=False)
def serve_students_page():
    return FileResponse(STATIC_DIR / "students.html")


@app.get("/student", include_in_schema=False)
def serve_student_profile_page():
    return FileResponse(STATIC_DIR / "student.html")


@app.get("/admin", include_in_schema=False)
def serve_admin_page():
    return FileResponse(STATIC_DIR / "admin.html")
