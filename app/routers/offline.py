from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sqlmodel import Session, select

from app.database import get_session
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.schemas import SyncPayload
from app.services.exercise_service import get_or_create_exercise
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
async def sync_offline_data(payload: SyncPayload, session: Session = Depends(get_session)):
    raw_workouts = payload.workouts
    raw_cardio = payload.cardio

    synced_workout_ids: list[str] = []
    synced_cardio_ids: list[str] = []
    client_to_db_workout: dict[str, int] = {}

    for w_data in raw_workouts:
        client_id = w_data.client_sync_id.strip()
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
            title=w_data.title.strip() or "Workout Session",
            location=w_data.location.strip() or "My Gym",
            started_at=parse_local_datetime(w_data.started_at),
            duration_minutes=parse_int(w_data.duration_minutes, default=60, min_val=0),
            notes=(w_data.notes or "").strip() or None,
            bodyweight=parse_optional_float(w_data.bodyweight),
            bpm_avg=parse_optional_int(w_data.bpm_avg),
            bpm_high=parse_optional_int(w_data.bpm_high),
            is_completed=True,
            client_sync_id=client_id,
        )
        session.add(workout)
        session.flush()

        for order_idx, ex_item in enumerate(w_data.exercises, start=1):
            exercise = None
            existing_ex_id = parse_optional_int(ex_item.exercise_id)
            if existing_ex_id is not None:
                exercise = session.get(Exercise, existing_ex_id)

            if exercise is None:
                exercise = get_or_create_exercise(
                    session,
                    name=ex_item.name,
                    muscle_group=ex_item.muscle_group,
                    complementary_muscles=ex_item.complementary_muscles,
                    machine_type=ex_item.machine_type,
                    machine_make=ex_item.machine_make,
                )
                if exercise is None:
                    continue

            we = WorkoutExercise(
                workout_id=workout.id,
                exercise_id=exercise.id,
                order_index=order_idx,
            )
            session.add(we)
            session.flush()

            for set_idx, s_data in enumerate(ex_item.sets, start=1):
                weight, reps, set_type, cluster_str, effective_reps = parse_set_payload(s_data.model_dump())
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
        client_id = c_data.client_sync_id.strip()
        if not client_id:
            continue

        existing = session.exec(
            select(CardioSession).where(CardioSession.client_sync_id == client_id)
        ).first()
        if existing:
            synced_cardio_ids.append(client_id)
            continue

        linked_workout_id = parse_optional_int(c_data.workout_id)
        workout_sync_ref = (c_data.workout_client_sync_id or "").strip()
        if linked_workout_id is None and workout_sync_ref:
            linked_workout_id = client_to_db_workout.get(workout_sync_ref)

        cardio = CardioSession(
            activity_type=c_data.activity_type.strip() or "Treadmill",
            started_at=parse_local_datetime(c_data.started_at),
            duration_minutes=parse_int(c_data.duration_minutes, default=1, min_val=1),
            distance_km=parse_float(c_data.distance_km, default=0.0, min_val=0.0),
            bpm_avg=parse_optional_int(c_data.bpm_avg),
            bpm_high=parse_optional_int(c_data.bpm_high),
            notes=(c_data.notes or "").strip() or None,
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
