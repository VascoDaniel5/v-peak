import hmac
import json
import os
import re
import sqlite3
import tempfile
import time
from collections import OrderedDict, defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import bcrypt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, func, select
from starlette.background import BackgroundTask
from starlette.middleware.sessions import SessionMiddleware

from app.config import (
    ADMIN_PASSWORD_HASH,
    ADMIN_USERNAME,
    DATABASE_URL,
    HTTPS_ONLY,
    IS_PRODUCTION,
    LOCAL_TZ,
    SECRET_KEY,
)
from app.database import create_db_and_tables, engine, get_session
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.services.io_handler import export_cardio_csv, export_workouts_csv
from app.services.pr_calculator import (
    estimate_1rm,
    get_exercise_full_stats,
    get_exercise_progress,
    get_workout_division_progress,
    is_new_pr,
)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

STANDARD_MUSCLE_GROUPS = ["Chest", "Back", "Legs", "Bicep", "Tricep", "Shoulders", "Abdomen"]
STANDARD_CARDIO_ACTIVITIES = ["Treadmill", "Run", "Walk", "Cycling", "Stairmaster", "Rowing", "Other"]

# In-memory login rate limiting (5 failed attempts per 15 minutes per IP)
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 900
failed_login_attempts: dict[str, list[float]] = defaultdict(list)


def to_local_dt(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ)


def get_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_rate_limited(ip: str) -> bool:
    now = time.time()
    recent = [t for t in failed_login_attempts[ip] if now - t < LOGIN_WINDOW_SECONDS]
    failed_login_attempts[ip] = recent
    return len(recent) >= MAX_LOGIN_ATTEMPTS


def record_failed_login(ip: str) -> None:
    failed_login_attempts[ip].append(time.time())


def clear_failed_logins(ip: str) -> None:
    failed_login_attempts.pop(ip, None)


def verify_credentials(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username.strip(), ADMIN_USERNAME)
    try:
        pass_ok = bcrypt.checkpw(password.encode("utf-8"), ADMIN_PASSWORD_HASH.encode("utf-8"))
    except ValueError:
        pass_ok = False
    return user_ok and pass_ok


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


# Auth guard runs AFTER SessionMiddleware decodes the cookie
@app.middleware("http")
async def auth_guard(request: Request, call_next):
    path = request.url.path
    if path in ("/login", "/health") or path.startswith("/static/"):
        return await call_next(request)

    if not request.session.get("authenticated"):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        next_url = path
        if request.url.query:
            next_url += f"?{request.url.query}"
        return RedirectResponse(url=f"/login?next={quote(next_url, safe='')}", status_code=303)

    return await call_next(request)


# Added AFTER @app.middleware so SessionMiddleware wraps auth_guard (runs first on incoming requests)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="vpeak_session",
    max_age=60 * 60 * 24 * 30,  # 30 days
    same_site="lax",
    https_only=HTTPS_ONLY,
)


def serialize_set(s: WorkoutSet) -> dict:
    if s.set_type == "Cluster" and s.cluster_reps:
        max_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
        est = estimate_1rm(s.weight, max_rep)
    elif s.set_type == "Failure":
        est = estimate_1rm(s.weight, s.reps)
    else:
        est = None
    return {
        "id": s.id,
        "set_number": s.set_number,
        "weight": s.weight,
        "reps": s.reps,
        "set_type": s.set_type,
        "cluster_reps": s.cluster_reps or "",
        "is_pr": s.is_pr,
        "est_1rm": est,
    }


def serialize_workout_summary(w: Workout) -> dict:
    local_dt = to_local_dt(w.started_at)
    return {
        "id": w.id,
        "kind": "workout",
        "title": w.title,
        "location": w.location,
        "duration_minutes": w.duration_minutes,
        "exercise_count": len(w.exercises),
        "is_completed": w.is_completed,
        "date_label": local_dt.strftime("%b %d, %Y"),
        "time_label": local_dt.strftime("%H:%M"),
        "sort_ts": local_dt.isoformat(),
    }


def format_pace(duration_minutes: int, distance_km: float) -> str:
    if not distance_km or distance_km <= 0 or not duration_minutes or duration_minutes <= 0:
        return "—"
    total_sec = int(round((duration_minutes * 60) / distance_km))
    mins, secs = divmod(total_sec, 60)
    return f"{mins}:{secs:02d} /km"


def serialize_cardio_summary(c: CardioSession, workout_title: Optional[str] = None) -> dict:
    local_dt = to_local_dt(c.started_at)
    return {
        "id": c.id,
        "kind": "cardio",
        "activity_type": c.activity_type,
        "duration_minutes": c.duration_minutes,
        "distance_km": round(c.distance_km, 2),
        "pace": format_pace(c.duration_minutes, c.distance_km),
        "bpm_avg": c.bpm_avg,
        "bpm_high": c.bpm_high,
        "notes": c.notes or "",
        "workout_id": c.workout_id,
        "workout_title": workout_title or "",
        "date_label": local_dt.strftime("%b %d, %Y"),
        "time_label": local_dt.strftime("%H:%M"),
        "started_at_local": local_dt.strftime("%Y-%m-%dT%H:%M"),
        "sort_ts": local_dt.isoformat(),
    }


# --- Public Routes (Health & Login) ---

@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if request.session.get("authenticated"):
        return RedirectResponse(url="/", status_code=303)
    safe_next = next if next.startswith("/") and not next.startswith("//") else "/"
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": None, "next_url": safe_next},
    )


@app.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request):
    ip = get_client_ip(request)
    form = await request.form()
    username = str(form.get("username", ""))
    password = str(form.get("password", ""))
    next_url = str(form.get("next", "/"))
    safe_next = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/"

    if is_rate_limited(ip):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Too many failed attempts. Try again in 15 minutes.", "next_url": safe_next},
            status_code=429,
        )

    if verify_credentials(username, password):
        clear_failed_logins(ip)
        request.session["authenticated"] = True
        request.session["user"] = ADMIN_USERNAME
        return RedirectResponse(url=safe_next, status_code=303)

    record_failed_login(ip)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Invalid username or password.", "next_url": safe_next},
        status_code=401,
    )


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


# --- Protected App Routes ---

@app.get("/", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)):
    active_workouts = session.exec(
        select(Workout)
        .where(Workout.is_completed == False)
        .order_by(Workout.started_at.desc())
    ).all()

    workouts = session.exec(
        select(Workout)
        .where(Workout.is_completed == True)
        .order_by(Workout.started_at.desc())
        .limit(5)
    ).all()

    total_workouts = session.exec(select(func.count(Workout.id))).one()
    total_exercises = session.exec(select(func.count(Exercise.id))).one()
    total_sets = session.exec(select(func.count(WorkoutSet.id))).one()

    today = datetime.now(LOCAL_TZ).date()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)

    all_workouts = session.exec(select(Workout).order_by(Workout.started_at.asc())).all()
    week_map: dict[str, list[dict]] = {}
    for w in all_workouts:
        w_date = to_local_dt(w.started_at).date()
        if monday <= w_date <= sunday:
            key = w_date.isoformat()
            week_map.setdefault(key, []).append(serialize_workout_summary(w))

    all_cardio = session.exec(select(CardioSession).order_by(CardioSession.started_at.asc())).all()
    week_cardio_map: dict[str, list[dict]] = {}
    for c in all_cardio:
        c_date = to_local_dt(c.started_at).date()
        if monday <= c_date <= sunday:
            key = c_date.isoformat()
            week_cardio_map.setdefault(key, []).append(serialize_cardio_summary(c))

    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    week_days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        d_str = d.isoformat()
        week_days.append({
            "name": day_names[i],
            "day_num": d.day,
            "date_str": d_str,
            "is_today": d == today,
            "workouts": week_map.get(d_str, []),
            "cardio": week_cardio_map.get(d_str, []),
        })

    return templates.TemplateResponse(request=request, name="index.html", context={
        "active_workouts": active_workouts,
        "workouts": workouts,
        "stats": {
            "workouts": total_workouts,
            "exercises": total_exercises,
            "sets": total_sets,
        },
        "week_days": week_days,
        "week_map_json": json.dumps(week_map),
        "week_cardio_map_json": json.dumps(week_cardio_map),
        "week_range": f"{monday.strftime('%b %d')} – {sunday.strftime('%b %d')}",
    })


@app.get("/history", response_class=HTMLResponse)
def history_page(request: Request, session: Session = Depends(get_session)):
    all_workouts = session.exec(select(Workout).order_by(Workout.started_at.desc())).all()
    workouts_by_date: dict[str, list[dict]] = {}
    workout_titles: dict[int, str] = {}
    for w in all_workouts:
        workout_titles[w.id] = w.title
        key = to_local_dt(w.started_at).strftime("%Y-%m-%d")
        workouts_by_date.setdefault(key, []).append(serialize_workout_summary(w))

    all_cardio = session.exec(select(CardioSession).order_by(CardioSession.started_at.desc())).all()
    cardio_by_date: dict[str, list[dict]] = {}
    for c in all_cardio:
        key = to_local_dt(c.started_at).strftime("%Y-%m-%d")
        cardio_by_date.setdefault(key, []).append(
            serialize_cardio_summary(c, workout_title=workout_titles.get(c.workout_id))
        )

    return templates.TemplateResponse(
        request=request,
        name="history.html",
        context={
            "workouts_by_date_json": json.dumps(workouts_by_date),
            "cardio_by_date_json": json.dumps(cardio_by_date),
            "total_workouts": len(all_workouts),
            "total_cardio": len(all_cardio),
        },
    )


@app.get("/workouts/new", response_class=HTMLResponse)
def new_workout_page(request: Request):
    return templates.TemplateResponse(request=request, name="new_workout.html")


@app.get("/exercises", response_class=HTMLResponse)
def exercises_page(
    request: Request,
    search: Optional[str] = None,
    muscle: Optional[str] = None,
    sort: str = "newest",
    session: Session = Depends(get_session),
):
    query = select(Exercise)
    if search:
        query = query.where(Exercise.name.contains(search, autoescape=True))
    if muscle:
        query = query.where(Exercise.muscle_group == muscle)

    if sort == "oldest":
        query = query.order_by(Exercise.created_at.asc())
    else:
        query = query.order_by(Exercise.created_at.desc())

    exercises = session.exec(query).all()
    db_muscles = [m for m in session.exec(select(Exercise.muscle_group).distinct()).all() if m]
    all_muscles = list(STANDARD_MUSCLE_GROUPS) + [m for m in db_muscles if m not in STANDARD_MUSCLE_GROUPS]

    grouped: OrderedDict[str, dict] = OrderedDict()
    for ex in exercises:
        key = ex.name.strip().lower()
        stats = get_exercise_full_stats(session, ex.id)
        if key not in grouped:
            grouped[key] = {
                "primary": ex,
                "name": ex.name,
                "muscle_group": ex.muscle_group,
                "complementary_muscles": ex.complementary_muscles,
                "variants": [ex],
                "machine_types": [ex.machine_type],
                "total_sessions": stats["total_sessions"],
                "total_working_sets": stats["total_working_sets"],
                "best_1rm": stats["best_1rm"],
                "heaviest_weight": stats["heaviest_weight"],
                "latest_created": ex.created_at,
            }
        else:
            g = grouped[key]
            g["variants"].append(ex)
            if ex.machine_type not in g["machine_types"]:
                g["machine_types"].append(ex.machine_type)
            g["total_sessions"] += stats["total_sessions"]
            g["total_working_sets"] += stats["total_working_sets"]
            g["best_1rm"] = max(g["best_1rm"], stats["best_1rm"])
            g["heaviest_weight"] = max(g["heaviest_weight"], stats["heaviest_weight"])
            if ex.created_at > g["latest_created"]:
                g["latest_created"] = ex.created_at

    return templates.TemplateResponse(
        request=request,
        name="exercises.html",
        context={
            "exercise_groups": list(grouped.values()),
            "total_variants": len(exercises),
            "all_muscles": all_muscles,
            "search": search or "",
            "selected_muscle": muscle or "",
            "sort": sort,
        },
    )


@app.get("/exercises/{exercise_id}", response_class=HTMLResponse)
def exercise_detail(exercise_id: int, request: Request, session: Session = Depends(get_session)):
    exercise = session.get(Exercise, exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Exercise not found")

    variants = session.exec(
        select(Exercise)
        .where(func.lower(Exercise.name) == exercise.name.strip().lower())
        .order_by(Exercise.created_at.asc())
    ).all()

    stats = get_exercise_full_stats(session, exercise.id)
    muscle_groups = list(STANDARD_MUSCLE_GROUPS)
    if exercise.muscle_group and exercise.muscle_group not in muscle_groups:
        muscle_groups.append(exercise.muscle_group)

    return templates.TemplateResponse(
        request=request,
        name="exercise_detail.html",
        context={
            "exercise": exercise,
            "variants": variants,
            "stats": stats,
            "muscle_groups": muscle_groups,
            "estimate_1rm": estimate_1rm,
        },
    )


@app.post("/exercises/{exercise_id}/edit")
async def edit_exercise(exercise_id: int, request: Request, session: Session = Depends(get_session)):
    exercise = session.get(Exercise, exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Exercise not found")

    form = await request.form()
    new_name = str(form.get("name", "")).strip()
    if new_name:
        exercise.name = new_name
    exercise.muscle_group = str(form.get("muscle_group", "Chest")).strip() or "Chest"
    exercise.complementary_muscles = str(form.get("complementary_muscles", "")).strip() or None
    exercise.machine_type = str(form.get("machine_type", "Discs")).strip() or "Discs"
    exercise.machine_make = str(form.get("machine_make", "")).strip() or None

    session.add(exercise)
    session.commit()
    return RedirectResponse(url=f"/exercises/{exercise.id}", status_code=303)


@app.post("/workouts")
async def create_workout(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    mode = str(form.get("mode", "live")).strip().lower()

    title = str(form.get("title", "Workout Session")).strip() or "Workout Session"
    location = str(form.get("location", "My Gym")).strip() or "My Gym"

    if mode == "live":
        workout = Workout(
            title=title,
            location=location,
            started_at=datetime.now(timezone.utc),
            duration_minutes=0,
            is_completed=False,
        )
    else:
        try:
            parsed_date = datetime.fromisoformat(str(form.get("started_at"))).replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc)
        except (ValueError, TypeError):
            parsed_date = datetime.now(timezone.utc)

        try:
            dur = int(form.get("duration_minutes", 60))
        except (ValueError, TypeError):
            dur = 60

        bw_val = form.get("bodyweight")
        bw_val = float(bw_val) if bw_val and str(bw_val).strip() else None

        avg_val = form.get("bpm_avg")
        avg_val = int(avg_val) if avg_val and str(avg_val).strip() else None

        high_val = form.get("bpm_high")
        high_val = int(high_val) if high_val and str(high_val).strip() else None

        workout = Workout(
            title=title,
            location=location,
            started_at=parsed_date,
            duration_minutes=dur,
            notes=str(form.get("notes", "")).strip() or None,
            bodyweight=bw_val,
            bpm_avg=avg_val,
            bpm_high=high_val,
            is_completed=True,
        )

    session.add(workout)
    session.commit()
    return RedirectResponse(url=f"/workouts/{workout.id}?edit=1", status_code=303)


@app.post("/workouts/{workout_id}/finish")
async def finish_workout(workout_id: int, request: Request, session: Session = Depends(get_session)):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    form = await request.form()

    try:
        workout.duration_minutes = int(form.get("duration_minutes", workout.duration_minutes or 60))
    except (ValueError, TypeError):
        pass

    bw_val = form.get("bodyweight")
    workout.bodyweight = float(bw_val) if bw_val and str(bw_val).strip() else None

    avg_val = form.get("bpm_avg")
    workout.bpm_avg = int(avg_val) if avg_val and str(avg_val).strip() else None

    high_val = form.get("bpm_high")
    workout.bpm_high = int(high_val) if high_val and str(high_val).strip() else None

    workout.notes = str(form.get("notes", "")).strip() or None
    workout.is_completed = True

    session.add(workout)
    session.commit()
    return RedirectResponse(url="/", status_code=303)


@app.get("/workouts/{workout_id}", response_class=HTMLResponse)
def workout_detail(
    workout_id: int,
    request: Request,
    edit: bool = False,
    session: Session = Depends(get_session),
):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404)
    all_exercises = session.exec(select(Exercise).order_by(Exercise.name, Exercise.machine_type)).all()
    sorted_we = sorted(workout.exercises, key=lambda e: e.order_index)

    sets_by_we = {}
    for we in sorted_we:
        we.sets.sort(key=lambda s: s.set_number)
        sets_by_we[str(we.id)] = [serialize_set(s) for s in we.sets]

    started = workout.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    elapsed_minutes = max(1, int((datetime.now(timezone.utc) - started).total_seconds() // 60))

    effective_edit = edit or (not workout.is_completed)

    linked_cardio = session.exec(
        select(CardioSession)
        .where(CardioSession.workout_id == workout.id)
        .order_by(CardioSession.started_at.asc())
    ).all()
    workout_cardio = [serialize_cardio_summary(c, workout_title=workout.title) for c in linked_cardio]

    return templates.TemplateResponse(
        request=request,
        name="workout_detail.html",
        context={
            "workout": workout,
            "workout_exercises": sorted_we,
            "all_exercises": all_exercises,
            "muscle_groups": STANDARD_MUSCLE_GROUPS,
            "cardio_activities": STANDARD_CARDIO_ACTIVITIES,
            "workout_cardio": workout_cardio,
            "edit_mode": effective_edit,
            "elapsed_minutes": elapsed_minutes,
            "sets_by_we_json": json.dumps(sets_by_we),
        },
    )


@app.post("/workouts/{workout_id}/exercises")
async def add_exercise_to_workout(workout_id: int, request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    existing_id = form.get("existing_exercise_id")

    if existing_id:
        exercise = session.get(Exercise, int(existing_id))
    else:
        clean_name = str(form.get("exercise_name", "")).strip()
        if not clean_name:
            return RedirectResponse(url=f"/workouts/{workout_id}?edit=1", status_code=303)

        m_type = str(form.get("machine_type", "Discs")).strip()
        m_make = str(form.get("machine_make", "")).strip() or None

        exercise = session.exec(
            select(Exercise)
            .where(func.lower(Exercise.name) == clean_name.lower())
            .where(Exercise.machine_type == m_type)
            .where(Exercise.machine_make == m_make)
        ).first()

        if not exercise:
            exercise = Exercise(
                name=clean_name,
                muscle_group=str(form.get("muscle_group", "Chest")).strip() or "Chest",
                complementary_muscles=str(form.get("complementary_muscles", "")).strip() or None,
                machine_type=m_type,
                machine_make=m_make,
            )
            session.add(exercise)
            session.flush()

    if exercise:
        we = WorkoutExercise(
            workout_id=workout_id,
            exercise_id=exercise.id,
            order_index=len(session.get(Workout, workout_id).exercises) + 1,
        )
        session.add(we)
        session.commit()
    return RedirectResponse(url=f"/workouts/{workout_id}?edit=1", status_code=303)


# --- Async JSON Endpoints for Set Management ---

@app.post("/api/workout-exercises/{we_id}/sets")
async def api_log_set(we_id: int, request: Request, session: Session = Depends(get_session)):
    we = session.get(WorkoutExercise, we_id)
    if not we:
        raise HTTPException(status_code=404, detail="Workout exercise not found")

    data = await request.json()
    try:
        weight = float(data.get("weight", 0.0))
    except (ValueError, TypeError):
        weight = 0.0

    set_type = str(data.get("set_type", "Failure")).strip()

    if set_type == "Cluster":
        raw_clusters = data.get("cluster_reps", [])
        clusters = [str(c).strip() for c in raw_clusters if str(c).strip().isdigit()]
        reps = sum(int(c) for c in clusters)
        cluster_str = ",".join(clusters)
        max_rep = max((int(c) for c in clusters), default=0)
        pr_flag = is_new_pr(session, we.exercise_id, weight, max_rep)
    else:
        try:
            reps = int(data.get("reps", 0))
        except (ValueError, TypeError):
            reps = 0
        cluster_str = None
        pr_flag = is_new_pr(session, we.exercise_id, weight, reps) if set_type == "Failure" else False

    new_set = WorkoutSet(
        workout_exercise_id=we.id,
        set_number=len(we.sets) + 1,
        weight=weight,
        reps=reps,
        set_type=set_type,
        cluster_reps=cluster_str,
        is_pr=pr_flag,
    )
    session.add(new_set)
    session.commit()
    session.refresh(new_set)
    return JSONResponse(serialize_set(new_set))


@app.post("/api/sets/{set_id}/edit")
async def api_edit_set(set_id: int, request: Request, session: Session = Depends(get_session)):
    workout_set = session.get(WorkoutSet, set_id)
    if not workout_set:
        raise HTTPException(status_code=404, detail="Set not found")

    data = await request.json()
    try:
        weight = float(data.get("weight", 0.0))
    except (ValueError, TypeError):
        weight = 0.0

    set_type = str(data.get("set_type", "Failure")).strip()

    if set_type == "Cluster":
        cluster_raw = str(data.get("cluster_reps", "")).strip()
        clusters = re.findall(r"\d+", cluster_raw)
        reps = sum(int(c) for c in clusters)
        cluster_str = ",".join(clusters)
        max_rep = max((int(c) for c in clusters), default=0)
        pr_flag = is_new_pr(session, workout_set.workout_exercise.exercise_id, weight, max_rep)
    else:
        try:
            reps = int(data.get("reps", 0))
        except (ValueError, TypeError):
            reps = 0
        cluster_str = None
        pr_flag = is_new_pr(session, workout_set.workout_exercise.exercise_id, weight, reps) if set_type == "Failure" else False

    workout_set.weight = weight
    workout_set.reps = reps
    workout_set.set_type = set_type
    workout_set.cluster_reps = cluster_str
    workout_set.is_pr = pr_flag

    session.add(workout_set)
    session.commit()
    session.refresh(workout_set)
    return JSONResponse(serialize_set(workout_set))


@app.delete("/api/sets/{set_id}")
def api_delete_set(set_id: int, session: Session = Depends(get_session)):
    workout_set = session.get(WorkoutSet, set_id)
    if not workout_set:
        raise HTTPException(status_code=404, detail="Set not found")

    we = workout_set.workout_exercise
    session.delete(workout_set)
    session.commit()

    remaining = session.exec(
        select(WorkoutSet)
        .where(WorkoutSet.workout_exercise_id == we.id)
        .order_by(WorkoutSet.set_number.asc())
    ).all()
    for idx, s in enumerate(remaining, start=1):
        s.set_number = idx
        session.add(s)
    session.commit()

    return JSONResponse({"sets": [serialize_set(s) for s in remaining]})


@app.post("/workouts/{workout_id}/delete")
def delete_workout(workout_id: int, session: Session = Depends(get_session)):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    linked_cardio = session.exec(
        select(CardioSession).where(CardioSession.workout_id == workout_id)
    ).all()
    for c in linked_cardio:
        c.workout_id = None
        session.add(c)
    session.delete(workout)
    session.commit()
    return RedirectResponse(url="/", status_code=303)


@app.get("/export/csv")
def download_csv(session: Session = Depends(get_session)):
    return Response(
        content=export_workouts_csv(session),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=workouts-export.csv"},
    )


@app.get("/export/db")
def download_db_backup():
    if not DATABASE_URL.startswith("sqlite:///"):
        raise HTTPException(status_code=400, detail="DB backup is only supported for SQLite.")

    source_path = DATABASE_URL.replace("sqlite:///", "", 1)
    tmp_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_path = tmp_file.name
    tmp_file.close()

    src_conn = sqlite3.connect(source_path)
    dst_conn = sqlite3.connect(tmp_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    timestamp = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    return FileResponse(
        path=tmp_path,
        filename=f"v-peak-backup-{timestamp}.db",
        media_type="application/octet-stream",
        background=BackgroundTask(os.unlink, tmp_path),
    )


@app.get("/progress", response_class=HTMLResponse)
def progress_page(request: Request, session: Session = Depends(get_session)):
    all_workouts = session.exec(select(Workout).order_by(Workout.started_at.desc())).all()

    division_map: OrderedDict[str, dict] = OrderedDict()
    for w in all_workouts:
        clean = w.title.strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in division_map:
            division_map[key] = {"title": clean, "count": 1}
        else:
            division_map[key]["count"] += 1

    divisions = sorted(division_map.values(), key=lambda d: (-d["count"], d["title"].lower()))
    return templates.TemplateResponse(
        request=request,
        name="progress.html",
        context={"divisions": divisions},
    )


@app.get("/api/progress/division")
def division_progress_api(title: str, session: Session = Depends(get_session)):
    return get_workout_division_progress(session, title)


@app.get("/api/progress/{exercise_id}")
def exercise_progress_api(exercise_id: int, session: Session = Depends(get_session)):
    return get_exercise_progress(session, exercise_id)


# --- Cardio Routes ---

@app.get("/cardio", response_class=HTMLResponse)
def cardio_page(
    request: Request,
    activity: Optional[str] = None,
    session: Session = Depends(get_session),
):
    all_sessions = session.exec(
        select(CardioSession).order_by(CardioSession.started_at.desc())
    ).all()

    filtered = [c for c in all_sessions if not activity or c.activity_type == activity]

    workout_ids = {c.workout_id for c in filtered if c.workout_id is not None}
    workout_titles: dict[int, str] = {}
    if workout_ids:
        linked_workouts = session.exec(select(Workout).where(Workout.id.in_(workout_ids))).all()
        workout_titles = {w.id: w.title for w in linked_workouts}

    serialized = [
        serialize_cardio_summary(c, workout_title=workout_titles.get(c.workout_id))
        for c in filtered
    ]

    now_local = datetime.now(LOCAL_TZ)
    month_prefix = now_local.strftime("%Y-%m")
    total_distance = round(sum(c.distance_km for c in filtered), 2)
    total_minutes = sum(c.duration_minutes for c in filtered)
    hours, mins = divmod(total_minutes, 60)
    total_time_label = f"{hours}h {mins}m" if hours > 0 else f"{mins} min"
    month_count = sum(
        1 for c in filtered if to_local_dt(c.started_at).strftime("%Y-%m") == month_prefix
    )

    # Chart data (chronological, up to last 20 sessions)
    chart_items = list(reversed(filtered[:20]))
    chart_data = {
        "labels": [to_local_dt(c.started_at).strftime("%b %d") for c in chart_items],
        "distances": [round(c.distance_km, 2) for c in chart_items],
        "durations": [c.duration_minutes for c in chart_items],
        "activities": [c.activity_type for c in chart_items],
    }

    db_activities = [
        a for a in session.exec(select(CardioSession.activity_type).distinct()).all() if a
    ]
    all_activities = list(STANDARD_CARDIO_ACTIVITIES) + [
        a for a in db_activities if a not in STANDARD_CARDIO_ACTIVITIES
    ]

    return templates.TemplateResponse(
        request=request,
        name="cardio.html",
        context={
            "cardio_sessions": serialized,
            "activities": all_activities,
            "selected_activity": activity or "",
            "stats": {
                "count": len(filtered),
                "total_distance": total_distance,
                "total_time": total_time_label,
                "month_count": month_count,
            },
            "chart_data_json": json.dumps(chart_data),
        },
    )


@app.post("/cardio")
async def create_cardio(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    activity_type = str(form.get("activity_type", "Treadmill")).strip() or "Treadmill"

    try:
        started_at = (
            datetime.fromisoformat(str(form.get("started_at")))
            .replace(tzinfo=LOCAL_TZ)
            .astimezone(timezone.utc)
        )
    except (ValueError, TypeError):
        started_at = datetime.now(timezone.utc)

    try:
        duration_minutes = max(1, int(form.get("duration_minutes", 0)))
    except (ValueError, TypeError):
        duration_minutes = 1

    try:
        distance_km = max(0.0, float(form.get("distance_km", 0.0)))
    except (ValueError, TypeError):
        distance_km = 0.0

    avg_val = form.get("bpm_avg")
    bpm_avg = int(avg_val) if avg_val and str(avg_val).strip() else None

    high_val = form.get("bpm_high")
    bpm_high = int(high_val) if high_val and str(high_val).strip() else None

    notes = str(form.get("notes", "")).strip() or None

    workout_id_raw = form.get("workout_id")
    workout_id = int(workout_id_raw) if workout_id_raw and str(workout_id_raw).strip().isdigit() else None

    cardio = CardioSession(
        activity_type=activity_type,
        started_at=started_at,
        duration_minutes=duration_minutes,
        distance_km=distance_km,
        bpm_avg=bpm_avg,
        bpm_high=bpm_high,
        notes=notes,
        workout_id=workout_id,
    )
    session.add(cardio)
    session.commit()

    redirect_to = str(form.get("redirect_to", "")).strip()
    if redirect_to.startswith("/") and not redirect_to.startswith("//"):
        return RedirectResponse(url=redirect_to, status_code=303)
    return RedirectResponse(url="/cardio", status_code=303)


@app.post("/cardio/{cardio_id}/edit")
async def edit_cardio(cardio_id: int, request: Request, session: Session = Depends(get_session)):
    cardio = session.get(CardioSession, cardio_id)
    if not cardio:
        raise HTTPException(status_code=404, detail="Cardio session not found")

    form = await request.form()
    activity_type = str(form.get("activity_type", cardio.activity_type)).strip()
    if activity_type:
        cardio.activity_type = activity_type

    try:
        cardio.started_at = (
            datetime.fromisoformat(str(form.get("started_at")))
            .replace(tzinfo=LOCAL_TZ)
            .astimezone(timezone.utc)
        )
    except (ValueError, TypeError):
        pass

    try:
        cardio.duration_minutes = max(1, int(form.get("duration_minutes", cardio.duration_minutes)))
    except (ValueError, TypeError):
        pass

    try:
        cardio.distance_km = max(0.0, float(form.get("distance_km", cardio.distance_km)))
    except (ValueError, TypeError):
        pass

    avg_val = form.get("bpm_avg")
    cardio.bpm_avg = int(avg_val) if avg_val and str(avg_val).strip() else None

    high_val = form.get("bpm_high")
    cardio.bpm_high = int(high_val) if high_val and str(high_val).strip() else None

    cardio.notes = str(form.get("notes", "")).strip() or None

    session.add(cardio)
    session.commit()

    redirect_to = str(form.get("redirect_to", "")).strip()
    if redirect_to.startswith("/") and not redirect_to.startswith("//"):
        return RedirectResponse(url=redirect_to, status_code=303)
    return RedirectResponse(url="/cardio", status_code=303)


@app.post("/cardio/{cardio_id}/delete")
async def delete_cardio(cardio_id: int, request: Request, session: Session = Depends(get_session)):
    cardio = session.get(CardioSession, cardio_id)
    if not cardio:
        raise HTTPException(status_code=404, detail="Cardio session not found")

    form = await request.form()
    redirect_to = str(form.get("redirect_to", "")).strip()

    session.delete(cardio)
    session.commit()

    if redirect_to.startswith("/") and not redirect_to.startswith("//"):
        return RedirectResponse(url=redirect_to, status_code=303)
    return RedirectResponse(url="/cardio", status_code=303)


@app.get("/export/cardio/csv")
def download_cardio_csv(session: Session = Depends(get_session)):
    return Response(
        content=export_cardio_csv(session),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=v-peak-cardio-export.csv"},
    )

