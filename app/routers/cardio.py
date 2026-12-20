import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.config import LOCAL_TZ
from app.database import get_session
from app.models import CardioSession, Workout
from app.templating import templates
from app.utils import (
    STANDARD_CARDIO_ACTIVITIES,
    parse_float,
    parse_int,
    parse_local_datetime,
    parse_optional_int,
    safe_redirect,
    serialize_cardio_summary,
    to_local_dt,
)

router = APIRouter()


@router.get("/cardio", response_class=HTMLResponse)
def cardio_page(
    request: Request,
    activity: Optional[str] = None,
    new: bool = False,
    session: Session = Depends(get_session),
):
    stmt = select(CardioSession).order_by(CardioSession.started_at.desc())
    if activity:
        stmt = stmt.where(CardioSession.activity_type == activity)
    filtered = session.exec(stmt).all()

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
    logged_activities = [a for a in STANDARD_CARDIO_ACTIVITIES if a in db_activities] + sorted(
        a for a in db_activities if a not in STANDARD_CARDIO_ACTIVITIES
    )
    all_activities = list(STANDARD_CARDIO_ACTIVITIES) + [
        a for a in db_activities if a not in STANDARD_CARDIO_ACTIVITIES
    ]

    return templates.TemplateResponse(
        request=request,
        name="cardio.html",
        context={
            "cardio_sessions": serialized,
            "activities": all_activities,
            "logged_activities": logged_activities,
            "selected_activity": activity or "",
            "open_form": new,
            "stats": {
                "count": len(filtered),
                "total_distance": total_distance,
                "total_time": total_time_label,
                "month_count": month_count,
            },
            "chart_data_json": json.dumps(chart_data),
        },
    )


@router.post("/cardio")
async def create_cardio(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    cardio = CardioSession(
        activity_type=str(form.get("activity_type", "Treadmill")).strip() or "Treadmill",
        started_at=parse_local_datetime(form.get("started_at")),
        duration_minutes=parse_int(form.get("duration_minutes"), default=1, min_val=1),
        distance_km=parse_float(form.get("distance_km"), default=0.0, min_val=0.0),
        bpm_avg=parse_optional_int(form.get("bpm_avg")),
        bpm_high=parse_optional_int(form.get("bpm_high")),
        notes=str(form.get("notes", "")).strip() or None,
        workout_id=parse_optional_int(form.get("workout_id")),
    )
    session.add(cardio)
    session.commit()
    return RedirectResponse(url=safe_redirect(form.get("redirect_to"), fallback="/cardio"), status_code=303)


@router.post("/cardio/{cardio_id}/edit")
async def edit_cardio(cardio_id: int, request: Request, session: Session = Depends(get_session)):
    cardio = session.get(CardioSession, cardio_id)
    if not cardio:
        raise HTTPException(status_code=404, detail="Cardio session not found")

    form = await request.form()
    activity_type = str(form.get("activity_type", cardio.activity_type)).strip()
    if activity_type:
        cardio.activity_type = activity_type

    cardio.started_at = parse_local_datetime(form.get("started_at"), fallback=cardio.started_at)
    cardio.duration_minutes = parse_int(form.get("duration_minutes"), default=cardio.duration_minutes, min_val=1)
    cardio.distance_km = parse_float(form.get("distance_km"), default=cardio.distance_km, min_val=0.0)
    cardio.bpm_avg = parse_optional_int(form.get("bpm_avg"))
    cardio.bpm_high = parse_optional_int(form.get("bpm_high"))
    cardio.notes = str(form.get("notes", "")).strip() or None

    session.add(cardio)
    session.commit()
    return RedirectResponse(url=safe_redirect(form.get("redirect_to"), fallback="/cardio"), status_code=303)


@router.post("/cardio/{cardio_id}/delete")
async def delete_cardio(cardio_id: int, request: Request, session: Session = Depends(get_session)):
    cardio = session.get(CardioSession, cardio_id)
    if not cardio:
        raise HTTPException(status_code=404, detail="Cardio session not found")

    form = await request.form()
    session.delete(cardio)
    session.commit()
    return RedirectResponse(url=safe_redirect(form.get("redirect_to"), fallback="/cardio"), status_code=303)
