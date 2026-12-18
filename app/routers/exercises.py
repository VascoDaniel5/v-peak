from collections import OrderedDict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, func, select

from app.database import get_session
from app.models import Exercise
from app.services.pr_calculator import (
    estimate_1rm,
    get_batch_exercise_stats,
    get_exercise_full_stats,
)
from app.templating import templates
from app.utils import MACHINE_TYPES, STANDARD_MUSCLE_GROUPS

router = APIRouter()


@router.get("/exercises", response_class=HTMLResponse)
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

    query = query.order_by(
        Exercise.created_at.asc() if sort == "oldest" else Exercise.created_at.desc()
    )

    exercises = session.exec(query).all()
    db_muscles = [m for m in session.exec(select(Exercise.muscle_group).distinct()).all() if m]
    all_muscles = list(STANDARD_MUSCLE_GROUPS) + [m for m in db_muscles if m not in STANDARD_MUSCLE_GROUPS]

    # Single batched stats query instead of N+1 queries
    stats_by_id = get_batch_exercise_stats(session, [ex.id for ex in exercises if ex.id is not None])

    grouped: OrderedDict[str, dict] = OrderedDict()
    for ex in exercises:
        key = ex.name.strip().lower()
        stats = stats_by_id.get(ex.id, {
            "total_sessions": 0,
            "total_working_sets": 0,
            "best_1rm": 0.0,
            "heaviest_weight": 0.0,
        })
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


@router.get("/exercises/{exercise_id}", response_class=HTMLResponse)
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
            "machine_types": MACHINE_TYPES,
            "estimate_1rm": estimate_1rm,
        },
    )


@router.post("/exercises/{exercise_id}/edit")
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
