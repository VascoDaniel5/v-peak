import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import selectinload
from sqlmodel import Session, func, select

from app.database import get_session
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.services.pr_calculator import (
    estimate_1rm,
    is_new_pr,
    recalculate_bodyweight_prs_for_workout,
    resolve_workout_bodyweight,
)
from app.templating import templates
from app.utils import (
    MACHINE_TYPES,
    STANDARD_CARDIO_ACTIVITIES,
    STANDARD_MUSCLE_GROUPS,
    parse_int,
    parse_local_datetime,
    parse_optional_float,
    parse_optional_int,
    parse_set_payload,
    serialize_cardio_summary,
    serialize_set,
)

router = APIRouter()


def _get_workout_with_details(session: Session, workout_id: int) -> Workout:
    workout = session.exec(
        select(Workout)
        .options(
            selectinload(Workout.exercises).selectinload(WorkoutExercise.exercise),
            selectinload(Workout.exercises).selectinload(WorkoutExercise.sets),
        )
        .where(Workout.id == workout_id)
    ).first()
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")
    return workout


@router.get("/workouts/new", response_class=HTMLResponse)
def new_workout_page(request: Request):
    return templates.TemplateResponse(request=request, name="new_workout.html")


@router.post("/workouts")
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
        workout = Workout(
            title=title,
            location=location,
            started_at=parse_local_datetime(form.get("started_at")),
            duration_minutes=parse_int(form.get("duration_minutes"), default=60, min_val=0),
            notes=str(form.get("notes", "")).strip() or None,
            bodyweight=parse_optional_float(form.get("bodyweight")),
            bpm_avg=parse_optional_int(form.get("bpm_avg")),
            bpm_high=parse_optional_int(form.get("bpm_high")),
            is_completed=True,
        )

    session.add(workout)
    session.commit()
    return RedirectResponse(url=f"/workouts/{workout.id}?edit=1", status_code=303)


@router.post("/workouts/{workout_id}/finish")
async def finish_workout(workout_id: int, request: Request, session: Session = Depends(get_session)):
    workout = _get_workout_with_details(session, workout_id)

    form = await request.form()
    workout.duration_minutes = parse_int(
        form.get("duration_minutes"),
        default=workout.duration_minutes or 60,
        min_val=0,
    )
    workout.bodyweight = parse_optional_float(form.get("bodyweight"))
    workout.bpm_avg = parse_optional_int(form.get("bpm_avg"))
    workout.bpm_high = parse_optional_int(form.get("bpm_high"))
    workout.notes = str(form.get("notes", "")).strip() or None
    workout.is_completed = True

    session.add(workout)
    session.flush()
    recalculate_bodyweight_prs_for_workout(session, workout)
    session.commit()
    return RedirectResponse(url="/", status_code=303)


@router.get("/workouts/{workout_id}", response_class=HTMLResponse)
def workout_detail(
    workout_id: int,
    request: Request,
    edit: bool = False,
    session: Session = Depends(get_session),
):
    workout = _get_workout_with_details(session, workout_id)

    all_exercises = session.exec(select(Exercise).order_by(Exercise.name, Exercise.machine_type)).all()
    sorted_we = sorted(workout.exercises, key=lambda e: e.order_index)

    effective_bw = resolve_workout_bodyweight(session, workout)
    sets_by_we = {}
    for we in sorted_we:
        we.sets.sort(key=lambda s: s.set_number)
        is_bw = bool(we.exercise and we.exercise.machine_type == "Bodyweight")
        sets_by_we[str(we.id)] = [
            serialize_set(s, estimate_1rm, is_bodyweight=is_bw, bodyweight=effective_bw)
            for s in we.sets
        ]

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
            "machine_types": MACHINE_TYPES,
            "cardio_activities": STANDARD_CARDIO_ACTIVITIES,
            "workout_cardio": workout_cardio,
            "edit_mode": effective_edit,
            "elapsed_minutes": elapsed_minutes,
            "sets_by_we_json": json.dumps(sets_by_we),
        },
    )


@router.post("/workouts/{workout_id}/exercises")
async def add_exercise_to_workout(workout_id: int, request: Request, session: Session = Depends(get_session)):
    workout = session.get(Workout, workout_id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout not found")

    form = await request.form()
    existing_id = parse_optional_int(form.get("existing_exercise_id"))

    if existing_id is not None:
        exercise = session.get(Exercise, existing_id)
    else:
        clean_name = str(form.get("exercise_name", "")).strip()
        if not clean_name:
            return RedirectResponse(url=f"/workouts/{workout_id}?edit=1", status_code=303)

        m_type = str(form.get("machine_type", "Discs")).strip() or "Discs"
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
            order_index=len(workout.exercises) + 1,
        )
        session.add(we)
        session.commit()
    return RedirectResponse(url=f"/workouts/{workout_id}?edit=1", status_code=303)


@router.post("/workouts/{workout_id}/delete")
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


# --- Async JSON Endpoints for Set Management ---

@router.post("/api/workout-exercises/{we_id}/sets")
async def api_log_set(we_id: int, request: Request, session: Session = Depends(get_session)):
    we = session.get(WorkoutExercise, we_id)
    if not we:
        raise HTTPException(status_code=404, detail="Workout exercise not found")

    data = await request.json()
    weight, reps, set_type, cluster_str, effective_reps = parse_set_payload(data)
    is_bw = bool(we.exercise and we.exercise.machine_type == "Bodyweight")
    effective_bw = resolve_workout_bodyweight(session, we.workout) if is_bw else 0.0
    pr_flag = (
        is_new_pr(session, we.exercise_id, weight, effective_reps, workout=we.workout)
        if set_type in ("Failure", "Cluster")
        else False
    )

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
    return JSONResponse(serialize_set(new_set, estimate_1rm, is_bodyweight=is_bw, bodyweight=effective_bw))


@router.post("/api/sets/{set_id}/edit")
async def api_edit_set(set_id: int, request: Request, session: Session = Depends(get_session)):
    workout_set = session.get(WorkoutSet, set_id)
    if not workout_set:
        raise HTTPException(status_code=404, detail="Set not found")

    data = await request.json()
    weight, reps, set_type, cluster_str, effective_reps = parse_set_payload(data)
    we = workout_set.workout_exercise
    is_bw = bool(we.exercise and we.exercise.machine_type == "Bodyweight")
    effective_bw = resolve_workout_bodyweight(session, we.workout) if is_bw else 0.0
    pr_flag = (
        is_new_pr(
            session,
            we.exercise_id,
            weight,
            effective_reps,
            exclude_set_id=workout_set.id,
            workout=we.workout,
        )
        if set_type in ("Failure", "Cluster")
        else False
    )

    workout_set.weight = weight
    workout_set.reps = reps
    workout_set.set_type = set_type
    workout_set.cluster_reps = cluster_str
    workout_set.is_pr = pr_flag

    session.add(workout_set)
    session.commit()
    session.refresh(workout_set)
    return JSONResponse(serialize_set(workout_set, estimate_1rm, is_bodyweight=is_bw, bodyweight=effective_bw))


@router.delete("/api/sets/{set_id}")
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

    is_bw = bool(we.exercise and we.exercise.machine_type == "Bodyweight")
    effective_bw = resolve_workout_bodyweight(session, we.workout) if is_bw else 0.0
    return JSONResponse({
        "sets": [
            serialize_set(s, estimate_1rm, is_bodyweight=is_bw, bodyweight=effective_bw)
            for s in remaining
        ]
    })
