import json
from datetime import datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import selectinload
from sqlmodel import Session, func, select

from app.config import LOCAL_TZ
from app.database import get_session
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.templating import templates
from app.utils import serialize_cardio_summary, serialize_workout_summary, to_local_dt

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)):
    active_workouts = session.exec(
        select(Workout)
        .options(selectinload(Workout.exercises))
        .where(Workout.is_completed == False)
        .order_by(Workout.started_at.desc())
    ).all()

    workouts = session.exec(
        select(Workout)
        .options(selectinload(Workout.exercises))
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

    # Query only a tight UTC window around the local week instead of scanning entire tables
    week_start_utc = datetime.combine(monday - timedelta(days=1), time.min, tzinfo=LOCAL_TZ).astimezone(timezone.utc)
    week_end_utc = datetime.combine(sunday + timedelta(days=1), time.max, tzinfo=LOCAL_TZ).astimezone(timezone.utc)

    week_workouts = session.exec(
        select(Workout)
        .options(selectinload(Workout.exercises))
        .where(Workout.started_at >= week_start_utc)
        .where(Workout.started_at <= week_end_utc)
        .order_by(Workout.started_at.asc())
    ).all()

    week_map: dict[str, list[dict]] = {}
    for w in week_workouts:
        w_date = to_local_dt(w.started_at).date()
        if monday <= w_date <= sunday:
            week_map.setdefault(w_date.isoformat(), []).append(serialize_workout_summary(w))

    week_cardio = session.exec(
        select(CardioSession)
        .where(CardioSession.started_at >= week_start_utc)
        .where(CardioSession.started_at <= week_end_utc)
        .order_by(CardioSession.started_at.asc())
    ).all()

    week_cardio_map: dict[str, list[dict]] = {}
    for c in week_cardio:
        c_date = to_local_dt(c.started_at).date()
        if monday <= c_date <= sunday:
            week_cardio_map.setdefault(c_date.isoformat(), []).append(serialize_cardio_summary(c))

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

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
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
        },
    )


@router.get("/history", response_class=HTMLResponse)
def history_page(request: Request, session: Session = Depends(get_session)):
    all_workouts = session.exec(select(Workout).order_by(Workout.started_at.desc())).all()
    exercise_counts = dict(
        session.exec(
            select(WorkoutExercise.workout_id, func.count(WorkoutExercise.id))
            .group_by(WorkoutExercise.workout_id)
        ).all()
    )
    workouts_by_date: dict[str, list[dict]] = {}
    workout_titles: dict[int, str] = {}
    for w in all_workouts:
        workout_titles[w.id] = w.title
        key = to_local_dt(w.started_at).strftime("%Y-%m-%d")
        workouts_by_date.setdefault(key, []).append(
            serialize_workout_summary(w, exercise_count=exercise_counts.get(w.id, 0))
        )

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
