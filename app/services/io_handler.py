import csv
import io
from typing import Any

from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.models import CardioSession, Workout, WorkoutExercise

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: Any) -> str:
    """Prevent spreadsheet formula injection on exported text cells."""
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


def export_workouts_csv(session: Session) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "workout_id",
        "workout_title",
        "started_at",
        "workout_notes",
        "exercise_name",
        "muscle_group",
        "set_number",
        "set_type",
        "weight",
        "reps",
        "cluster_reps",
        "is_pr",
    ])
    workouts = session.exec(
        select(Workout)
        .options(
            selectinload(Workout.exercises).selectinload(WorkoutExercise.exercise),
            selectinload(Workout.exercises).selectinload(WorkoutExercise.sets),
        )
        .order_by(Workout.started_at.desc())
    ).all()
    for w in workouts:
        safe_title = _csv_safe(w.title)
        safe_notes = _csv_safe(w.notes or "")
        started_iso = w.started_at.isoformat()
        sorted_exercises = sorted(w.exercises, key=lambda e: e.order_index)
        if not sorted_exercises:
            writer.writerow([w.id, safe_title, started_iso, safe_notes, "", "", "", "", "", "", "", ""])
            continue
        for we in sorted_exercises:
            ex_name = _csv_safe(we.exercise.name if we.exercise else "Unknown")
            muscle = _csv_safe(we.exercise.muscle_group if we.exercise else "")
            sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
            if not sorted_sets:
                writer.writerow([w.id, safe_title, started_iso, safe_notes, ex_name, muscle, "", "", "", "", "", ""])
                continue
            for s in sorted_sets:
                writer.writerow([
                    w.id,
                    safe_title,
                    started_iso,
                    safe_notes,
                    ex_name,
                    muscle,
                    s.set_number,
                    _csv_safe(s.set_type),
                    s.weight,
                    s.reps,
                    _csv_safe(s.cluster_reps or ""),
                    s.is_pr,
                ])
    return output.getvalue()


def export_cardio_csv(session: Session) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "cardio_id",
        "activity_type",
        "started_at",
        "duration_minutes",
        "distance_km",
        "bpm_avg",
        "bpm_high",
        "notes",
        "workout_id",
    ])
    sessions = session.exec(select(CardioSession).order_by(CardioSession.started_at.desc())).all()
    for c in sessions:
        writer.writerow([
            c.id,
            _csv_safe(c.activity_type),
            c.started_at.isoformat(),
            c.duration_minutes,
            c.distance_km,
            c.bpm_avg if c.bpm_avg is not None else "",
            c.bpm_high if c.bpm_high is not None else "",
            _csv_safe(c.notes or ""),
            c.workout_id if c.workout_id is not None else "",
        ])
    return output.getvalue()
