from collections import OrderedDict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.database import get_session
from app.models import Workout
from app.services.pr_calculator import get_exercise_progress, get_workout_division_progress
from app.templating import templates

router = APIRouter()


@router.get("/progress", response_class=HTMLResponse)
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


@router.get("/api/progress/division")
def division_progress_api(title: str, session: Session = Depends(get_session)):
    return get_workout_division_progress(session, title)


@router.get("/api/progress/{exercise_id}")
def exercise_progress_api(exercise_id: int, session: Session = Depends(get_session)):
    return get_exercise_progress(session, exercise_id)
