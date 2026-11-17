import csv
import io
from datetime import datetime, timezone
from typing import Any
from sqlmodel import Session, select
from app.models import Exercise, Workout, WorkoutExercise, WorkoutSet

def export_workouts_csv(session: Session) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["workout_id", "workout_title", "started_at", "workout_notes", "exercise_name", "muscle_group", "set_number", "set_type", "weight", "reps", "is_pr"])
    workouts = session.exec(select(Workout).order_by(Workout.started_at.desc())).all()
    for w in workouts:
        sorted_exercises = sorted(w.exercises, key=lambda e: e.order_index)
        if not sorted_exercises:
            writer.writerow([w.id, w.title, w.started_at.isoformat(), w.notes or "", "", "", "", "", "", "", ""])
            continue
        for we in sorted_exercises:
            ex_name = we.exercise.name if we.exercise else "Unknown"
            muscle = we.exercise.muscle_group if we.exercise else ""
            sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
            if not sorted_sets:
                writer.writerow([w.id, w.title, w.started_at.isoformat(), w.notes or "", ex_name, muscle, "", "", "", "", ""])
                continue
            for s in sorted_sets:
                writer.writerow([w.id, w.title, w.started_at.isoformat(), w.notes or "", ex_name, muscle, s.set_number, s.set_type, s.weight, s.reps, s.is_pr])
    return output.getvalue()