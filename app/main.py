import json
import re
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select, func

from app.database import create_db_and_tables, engine, get_session
from app.models import Exercise, Workout, WorkoutExercise, WorkoutSet
from app.services.io_handler import export_workouts_csv
from app.services.pr_calculator import (
    estimate_1rm,
    is_new_pr,
    get_exercise_progress,
    get_exercise_full_stats,
)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield

app = FastAPI(title="LiftLog", lifespan=lifespan)

@app.get("/", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)):
    workouts = session.exec(select(Workout).order_by(Workout.started_at.desc()).limit(5)).all()
    total_workouts = session.exec(select(func.count(Workout.id))).one()
    total_exercises = session.exec(select(func.count(Exercise.id))).one()
    total_sets = session.exec(select(func.count(WorkoutSet.id))).one()

    return templates.TemplateResponse(request=request, name="index.html", context={
        "workouts": workouts,
        "stats": {
            "workouts": total_workouts,
            "exercises": total_exercises,
            "sets": total_sets,
        },
    })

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
    all_muscles = session.exec(select(Exercise.muscle_group).distinct()).all()

    # Group exercises by name (case-insensitive)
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
            "all_muscles": [m for m in all_muscles if m],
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

    # Fetch all variants sharing the same name (case-insensitive)
    variants = session.exec(
        select(Exercise)
        .where(func.lower(Exercise.name) == exercise.name.strip().lower())
        .order_by(Exercise.created_at.asc())
    ).all()

    stats = get_exercise_full_stats(session, exercise.id)

    return templates.TemplateResponse(
        request=request,
        name="exercise_detail.html",
        context={
            "exercise": exercise,
            "variants": variants,
            "stats": stats,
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
    exercise.muscle_group = str(form.get("muscle_group", "General")).strip() or "General"
    exercise.complementary_muscles = str(form.get("complementary_muscles", "")).strip() or None
    exercise.machine_type = str(form.get("machine_type", "Discs")).strip() or "Discs"
    exercise.machine_make = str(form.get("machine_make", "")).strip() or None

    # Updating this Exercise row automatically updates all linked WorkoutExercise logs
    session.add(exercise)
    session.commit()
    return RedirectResponse(url=f"/exercises/{exercise.id}", status_code=303)

@app.post("/workouts")
async def create_workout(request: Request, session: Session = Depends(get_session)):
    form = await request.form()

    try:
        parsed_date = datetime.fromisoformat(str(form.get("started_at"))).replace(tzinfo=timezone.utc)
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
        title=str(form.get("title", "Workout Session")).strip() or "Workout Session",
        location=str(form.get("location", "My Gym")).strip(),
        started_at=parsed_date,
        duration_minutes=dur,
        notes=str(form.get("notes", "")).strip() or None,
        bodyweight=bw_val,
        bpm_avg=avg_val,
        bpm_high=high_val,
    )
    session.add(workout)
    session.commit()
    return RedirectResponse(url=f"/workouts/{workout.id}", status_code=303)

@app.get("/workouts/{workout_id}", response_class=HTMLResponse)
def workout_detail(workout_id: int, request: Request, session: Session = Depends(get_session)):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404)
    all_exercises = session.exec(select(Exercise).order_by(Exercise.name, Exercise.machine_type)).all()
    sorted_we = sorted(workout.exercises, key=lambda e: e.order_index)
    for we in sorted_we:
        we.sets.sort(key=lambda s: s.set_number)
    return templates.TemplateResponse(
        request=request,
        name="workout_detail.html",
        context={
            "workout": workout,
            "workout_exercises": sorted_we,
            "all_exercises": all_exercises,
            "estimate_1rm": estimate_1rm,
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
            return RedirectResponse(url=f"/workouts/{workout_id}", status_code=303)

        m_type = str(form.get("machine_type", "Discs")).strip()
        m_make = str(form.get("machine_make", "")).strip() or None

        # Only reuse an existing exercise if name, machine_type, and machine_make all match
        exercise = session.exec(
            select(Exercise)
            .where(func.lower(Exercise.name) == clean_name.lower())
            .where(Exercise.machine_type == m_type)
            .where(Exercise.machine_make == m_make)
        ).first()

        if not exercise:
            exercise = Exercise(
                name=clean_name,
                muscle_group=str(form.get("muscle_group", "General")).strip() or "General",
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
    return RedirectResponse(url=f"/workouts/{workout_id}", status_code=303)

@app.post("/workout-exercises/{we_id}/sets")
async def log_set(we_id: int, request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    we = session.get(WorkoutExercise, we_id)
    if not we:
        return RedirectResponse(url="/", status_code=303)

    try:
        weight = float(form.get("weight", 0.0))
    except (ValueError, TypeError):
        weight = 0.0

    set_type = str(form.get("set_type", "Failure")).strip()

    if set_type == "Cluster":
        clusters = form.getlist("cluster_reps")
        clusters = [c.strip() for c in clusters if c.strip().isdigit()]
        reps = sum(int(c) for c in clusters)
        cluster_str = ",".join(clusters)
        max_rep = max((int(c) for c in clusters), default=0)
        pr_flag = is_new_pr(session, we.exercise_id, weight, max_rep)
    else:
        try:
            reps = int(form.get("reps", 0))
        except (ValueError, TypeError):
            reps = 0
        cluster_str = None
        pr_flag = is_new_pr(session, we.exercise_id, weight, reps) if set_type == "Failure" else False

    session.add(WorkoutSet(
        workout_exercise_id=we.id,
        set_number=len(we.sets) + 1,
        weight=weight,
        reps=reps,
        set_type=set_type,
        cluster_reps=cluster_str,
        is_pr=pr_flag,
    ))
    session.commit()
    return RedirectResponse(url=f"/workouts/{we.workout_id}", status_code=303)

@app.post("/sets/{set_id}/edit")
async def edit_set(set_id: int, request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    workout_set = session.get(WorkoutSet, set_id)
    if not workout_set:
        return RedirectResponse(url="/", status_code=303)

    try:
        weight = float(form.get("weight", 0.0))
    except (ValueError, TypeError):
        weight = 0.0

    set_type = str(form.get("set_type", "Failure")).strip()

    if set_type == "Cluster":
        cluster_raw = str(form.get("cluster_reps", "")).strip()
        clusters = re.findall(r"\d+", cluster_raw)
        reps = sum(int(c) for c in clusters)
        cluster_str = ",".join(clusters)
        max_rep = max((int(c) for c in clusters), default=0)
        pr_flag = is_new_pr(session, workout_set.workout_exercise.exercise_id, weight, max_rep)
    else:
        try:
            reps = int(form.get("reps", 0))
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
    return RedirectResponse(url=f"/workouts/{workout_set.workout_exercise.workout_id}", status_code=303)

@app.post("/sets/{set_id}/delete")
def delete_set(set_id: int, session: Session = Depends(get_session)):
    workout_set = session.get(WorkoutSet, set_id)
    workout_id = workout_set.workout_exercise.workout_id
    session.delete(workout_set)
    session.commit()
    return RedirectResponse(url=f"/workouts/{workout_id}", status_code=303)

@app.post("/workouts/{workout_id}/delete")
def delete_workout(workout_id: int, session: Session = Depends(get_session)):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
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

@app.get("/progress", response_class=HTMLResponse)
def progress_page(request: Request, session: Session = Depends(get_session)):
    exercises = session.exec(select(Exercise).order_by(Exercise.name, Exercise.machine_type)).all()
    return templates.TemplateResponse(request=request, name="progress.html", context={"exercises": exercises})

@app.get("/api/progress/{exercise_id}")
def exercise_progress_api(exercise_id: int, session: Session = Depends(get_session)):
    return get_exercise_progress(session, exercise_id)
