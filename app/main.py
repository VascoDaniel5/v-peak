from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.auth import auth_guard_middleware
from app.config import HTTPS_ONLY, IS_PRODUCTION, SECRET_KEY
from app.database import create_db_and_tables
from app.routers import auth, cardio, dashboard, exercises, exports, offline, progress, workouts

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(
    title="V-Peak",
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# Register auth guard before SessionMiddleware so SessionMiddleware wraps it (runs first)
app.middleware("http")(auth_guard_middleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="vpeak_session",
    max_age=60 * 60 * 24 * 30,  # 30 days
    same_site="lax",
    https_only=HTTPS_ONLY,
)

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(workouts.router)
app.include_router(exercises.router)
app.include_router(cardio.router)
app.include_router(progress.router)
app.include_router(exports.router)
app.include_router(offline.router)
