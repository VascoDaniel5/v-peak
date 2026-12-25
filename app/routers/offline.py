from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sqlmodel import Session, func, select

from app.database import get_session
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.services.pr_calculator import is_new_pr
from app.templating import templates
from app.utils import (
    MACHINE_TYPES,
    STANDARD_CARDIO_ACTIVITIES,
    STANDARD_MUSCLE_GROUPS,
    parse_float,
    parse_int,
    parse_local_datetime,
    parse_optional_float,
    parse_optional_int,
    parse_set_payload,
)

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@router.get("/sw.js")
def service_worker():
    return FileResponse(
        path=str(STATIC_DIR / "sw.js"),
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache",
            "Service-Worker-Allowed": "/",
        },
    )


@router.get("/offline", response_class=HTMLResponse)
def offline_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="offline.html",
        context={
            "muscle_groups": STANDARD_MUSCLE_GROUPS,
            "machine_types": MACHINE_TYPES,
            "cardio_activities": STANDARD_CARDIO_ACTIVITIES,
        },
    )


@router.get("/api/offline/bootstrap")
def offline_bootstrap(session: Session = Depends(get_session)):
    exercises = session.exec(select(Exercise).order_by(Exercise.name, Exercise.machine_type)).all()
    return JSONResponse({
        "exercises": [
            {
                "id": ex.id,
                "name": ex.name,
                "muscle_group": ex.muscle_group,
                "complementary_muscles": ex.complementary_muscles or "",
                "machine_type": ex.machine_type,
                "machine_make": ex.machine_make or "",
            }
            for ex in exercises
        ],
        "muscle_groups": STANDARD_MUSCLE_GROUPS,
        "machine_types": MACHINE_TYPES,
        "cardio_activities": STANDARD_CARDIO_ACTIVITIES,
    })


@router.post("/api/sync")
async def sync_offline_data(request: Request, session: Session = Depends(get_session)):
    payload = await request.json()
    raw_workouts = payload.get("workouts", []) or []
    raw_cardio = payload.get("cardio", []) or []

    synced_workout_ids: list[str] = []
    synced_cardio_ids: list[str] = []
    client_to_db_workout: dict[str, int] = {}

    for w_data in raw_workouts:
        client_id = str(w_data.get("client_sync_id", "")).strip()
        if not client_id:
            continue

        existing = session.exec(
            select(Workout).where(Workout.client_sync_id == client_id)
        ).first()
        if existing:
            client_to_db_workout[client_id] = existing.id
            synced_workout_ids.append(client_id)
            continue

        workout = Workout(
            title=str(w_data.get("title", "Workout Session")).strip() or "Workout Session",
            location=str(w_data.get("location", "My Gym")).strip() or "My Gym",
            started_at=parse_local_datetime(w_data.get("started_at")),
            duration_minutes=parse_int(w_data.get("duration_minutes"), default=60, min_val=0),
            notes=str(w_data.get("notes", "")).strip() or None,
            bodyweight=parse_optional_float(w_data.get("bodyweight")),
            bpm_avg=parse_optional_int(w_data.get("bpm_avg")),
            bpm_high=parse_optional_int(w_data.get("bpm_high")),
            is_completed=True,
            client_sync_id=client_id,
        )
        session.add(workout)
        session.flush()

        for order_idx, ex_item in enumerate(w_data.get("exercises", []) or [], start=1):
            exercise = None
            existing_ex_id = parse_optional_int(ex_item.get("exercise_id"))
            if existing_ex_id is not None:
                exercise = session.get(Exercise, existing_ex_id)

            if exercise is None:
                clean_name = str(ex_item.get("name", "")).strip()
                if not clean_name:
                    continue
                m_type = str(ex_item.get("machine_type", "Discs")).strip() or "Discs"
                m_make = str(ex_item.get("machine_make", "")).strip() or None
                exercise = session.exec(
                    select(Exercise)
                    .where(func.lower(Exercise.name) == clean_name.lower())
                    .where(Exercise.machine_type == m_type)
                    .where(Exercise.machine_make == m_make)
                ).first()
                if exercise is None:
                    exercise = Exercise(
                        name=clean_name,
                        muscle_group=str(ex_item.get("muscle_group", "Chest")).strip() or "Chest",
                        complementary_muscles=str(ex_item.get("complementary_muscles", "")).strip() or None,
                        machine_type=m_type,
                        machine_make=m_make,
                    )
                    session.add(exercise)
                    session.flush()

            we = WorkoutExercise(
                workout_id=workout.id,
                exercise_id=exercise.id,
                order_index=order_idx,
            )
            session.add(we)
            session.flush()

            for set_idx, s_data in enumerate(ex_item.get("sets", []) or [], start=1):
                weight, reps, set_type, cluster_str, effective_reps = parse_set_payload(s_data)
                pr_flag = (
                    is_new_pr(session, exercise.id, weight, effective_reps, workout=workout)
                    if set_type in ("Failure", "Cluster")
                    else False
                )
                ws = WorkoutSet(
                    workout_exercise_id=we.id,
                    set_number=set_idx,
                    weight=weight,
                    reps=reps,
                    set_type=set_type,
                    cluster_reps=cluster_str,
                    is_pr=pr_flag,
                )
                session.add(ws)
                session.flush()

        client_to_db_workout[client_id] = workout.id
        synced_workout_ids.append(client_id)

    for c_data in raw_cardio:
        client_id = str(c_data.get("client_sync_id", "")).strip()
        if not client_id:
            continue

        existing = session.exec(
            select(CardioSession).where(CardioSession.client_sync_id == client_id)
        ).first()
        if existing:
            synced_cardio_ids.append(client_id)
            continue

        linked_workout_id = parse_optional_int(c_data.get("workout_id"))
        workout_sync_ref = str(c_data.get("workout_client_sync_id", "")).strip()
        if linked_workout_id is None and workout_sync_ref:
            linked_workout_id = client_to_db_workout.get(workout_sync_ref)

        cardio = CardioSession(
            activity_type=str(c_data.get("activity_type", "Treadmill")).strip() or "Treadmill",
            started_at=parse_local_datetime(c_data.get("started_at")),
            duration_minutes=parse_int(c_data.get("duration_minutes"), default=1, min_val=1),
            distance_km=parse_float(c_data.get("distance_km"), default=0.0, min_val=0.0),
            bpm_avg=parse_optional_int(c_data.get("bpm_avg")),
            bpm_high=parse_optional_int(c_data.get("bpm_high")),
            notes=str(c_data.get("notes", "")).strip() or None,
            workout_id=linked_workout_id,
            client_sync_id=client_id,
        )
        session.add(cardio)
        synced_cardio_ids.append(client_id)

    session.commit()
    return JSONResponse({
        "synced_workout_ids": synced_workout_ids,
        "synced_cardio_ids": synced_cardio_ids,
    })
