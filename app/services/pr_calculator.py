from typing import Optional

from sqlmodel import Session, func, select

from app.models import Workout, WorkoutExercise, WorkoutSet
from app.utils import to_local_dt


def estimate_1rm(weight: float, reps: int) -> float:
    if weight <= 0 or reps <= 0:
        return 0.0
    if reps == 1:
        return round(weight, 1)
    return round(weight * (1 + reps / 30.0), 1)


def _set_effective_1rm(s: WorkoutSet) -> float:
    if s.set_type == "Cluster" and s.cluster_reps:
        max_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
        return estimate_1rm(s.weight, max_rep)
    if s.set_type == "Failure":
        return estimate_1rm(s.weight, s.reps)
    return 0.0


def is_new_pr(
    session: Session,
    exercise_id: int,
    weight: float,
    reps: int,
    exclude_set_id: Optional[int] = None,
) -> bool:
    candidate = estimate_1rm(weight, reps)
    if candidate <= 0:
        return False

    stmt = (
        select(WorkoutSet)
        .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
    )
    if exclude_set_id is not None:
        stmt = stmt.where(WorkoutSet.id != exclude_set_id)

    existing_sets = session.exec(stmt).all()
    best = max((_set_effective_1rm(s) for s in existing_sets), default=0.0)
    return candidate > best


def get_batch_exercise_stats(session: Session, exercise_ids: list[int]) -> dict[int, dict]:
    """Compute summary stats for many exercises in 2 queries instead of N+1."""
    stats_map: dict[int, dict] = {
        eid: {
            "total_sessions": 0,
            "total_working_sets": 0,
            "best_1rm": 0.0,
            "heaviest_weight": 0.0,
        }
        for eid in exercise_ids
    }
    if not exercise_ids:
        return stats_map

    session_counts = session.exec(
        select(WorkoutExercise.exercise_id, func.count(WorkoutExercise.id))
        .where(WorkoutExercise.exercise_id.in_(exercise_ids))
        .group_by(WorkoutExercise.exercise_id)
    ).all()
    for eid, count in session_counts:
        stats_map[eid]["total_sessions"] = count

    working_rows = session.exec(
        select(WorkoutExercise.exercise_id, WorkoutSet)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(WorkoutExercise.exercise_id.in_(exercise_ids))
        .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
    ).all()

    for eid, s in working_rows:
        entry = stats_map[eid]
        entry["total_working_sets"] += 1
        est = _set_effective_1rm(s)
        if est > entry["best_1rm"]:
            entry["best_1rm"] = round(est, 1)
        if s.weight > entry["heaviest_weight"]:
            entry["heaviest_weight"] = round(s.weight, 1)

    return stats_map


def get_exercise_progress(session: Session, exercise_id: int) -> dict:
    rows = session.exec(
        select(WorkoutExercise, Workout)
        .join(Workout, WorkoutExercise.workout_id == Workout.id)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .order_by(Workout.started_at.asc())
    ).all()

    labels = []
    est_1rms = []
    volumes = []

    for we, workout in rows:
        working_sets = [s for s in we.sets if s.set_type in ("Failure", "Cluster")]
        if not working_sets:
            continue

        best_1rm = max((_set_effective_1rm(s) for s in working_sets), default=0.0)
        session_vol = round(sum(s.weight * s.reps for s in working_sets), 1)

        labels.append(to_local_dt(workout.started_at).strftime("%b %d"))
        est_1rms.append(best_1rm)
        volumes.append(session_vol)

    return {
        "labels": labels,
        "est_1rms": est_1rms,
        "volumes": volumes,
    }


def get_exercise_full_stats(session: Session, exercise_id: int) -> dict:
    rows = session.exec(
        select(WorkoutExercise, Workout)
        .join(Workout, WorkoutExercise.workout_id == Workout.id)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .order_by(Workout.started_at.desc())
    ).all()

    best_1rm = 0.0
    heaviest_weight = 0.0
    total_volume = 0.0
    total_working_sets = 0
    history = []

    for we, workout in rows:
        sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
        working_sets = [s for s in sorted_sets if s.set_type in ("Failure", "Cluster")]

        session_volume = round(sum(s.weight * s.reps for s in working_sets), 1)
        total_volume += session_volume
        total_working_sets += len(working_sets)

        for s in working_sets:
            est = _set_effective_1rm(s)
            if est > best_1rm:
                best_1rm = est
            if s.weight > heaviest_weight:
                heaviest_weight = s.weight

        history.append({
            "workout": workout,
            "sets": sorted_sets,
            "session_volume": session_volume,
        })

    return {
        "best_1rm": round(best_1rm, 1),
        "heaviest_weight": round(heaviest_weight, 1),
        "total_volume": round(total_volume, 1),
        "total_sessions": len(rows),
        "total_working_sets": total_working_sets,
        "history": history,
    }


def get_workout_division_progress(session: Session, title: str) -> dict:
    clean_title = title.strip().lower()
    workouts = session.exec(
        select(Workout)
        .where(func.lower(func.trim(Workout.title)) == clean_title)
        .order_by(Workout.started_at.asc())
    ).all()

    labels = []
    volumes = []
    working_sets_counts = []
    mean_1rm_deltas = []
    mean_1rm_raw_deltas = []
    mean_1rm_compared_counts = []
    sessions_list = []

    exercise_tracker: dict[int, dict] = {}
    last_exercise_1rm: dict[int, float] = {}

    total_volume_sum = 0.0
    best_volume = 0.0
    durations = []

    for w in workouts:
        local_dt = to_local_dt(w.started_at)
        session_volume = 0.0
        session_working_sets = 0
        session_ex_1rms: dict[int, float] = {}

        for we in w.exercises:
            ex = we.exercise
            if not ex:
                continue
            working_sets = [s for s in we.sets if s.set_type in ("Failure", "Cluster")]
            session_working_sets += len(working_sets)
            session_volume += sum(s.weight * s.reps for s in working_sets)

            ex_session_1rm = max((_set_effective_1rm(s) for s in working_sets), default=0.0)
            ex_session_heaviest = max((s.weight for s in working_sets), default=0.0)

            if ex_session_1rm > 0:
                prev_in_session = session_ex_1rms.get(ex.id, 0.0)
                if ex_session_1rm > prev_in_session:
                    session_ex_1rms[ex.id] = ex_session_1rm

            if ex.id not in exercise_tracker:
                exercise_tracker[ex.id] = {
                    "id": ex.id,
                    "name": ex.name,
                    "muscle_group": ex.muscle_group,
                    "machine_type": ex.machine_type,
                    "machine_make": ex.machine_make or "",
                    "sessions": 0,
                    "first_1rm": 0.0,
                    "latest_1rm": 0.0,
                    "best_1rm": 0.0,
                    "heaviest_weight": 0.0,
                }

            et = exercise_tracker[ex.id]
            et["sessions"] += 1
            if ex_session_1rm > 0:
                if et["first_1rm"] == 0.0:
                    et["first_1rm"] = ex_session_1rm
                et["latest_1rm"] = ex_session_1rm
                if ex_session_1rm > et["best_1rm"]:
                    et["best_1rm"] = ex_session_1rm
            if ex_session_heaviest > et["heaviest_weight"]:
                et["heaviest_weight"] = ex_session_heaviest

        pct_deltas = []
        raw_deltas = []
        for ex_id, curr_1rm in session_ex_1rms.items():
            prev_1rm = last_exercise_1rm.get(ex_id)
            if prev_1rm and prev_1rm > 0:
                pct_deltas.append(((curr_1rm - prev_1rm) / prev_1rm) * 100.0)
                raw_deltas.append(curr_1rm - prev_1rm)
            last_exercise_1rm[ex_id] = curr_1rm

        mean_pct = round(sum(pct_deltas) / len(pct_deltas), 2) if pct_deltas else 0.0
        mean_raw = round(sum(raw_deltas) / len(raw_deltas), 2) if raw_deltas else 0.0

        session_volume = round(session_volume, 1)
        total_volume_sum += session_volume
        if session_volume > best_volume:
            best_volume = session_volume
        if w.duration_minutes and w.duration_minutes > 0:
            durations.append(w.duration_minutes)

        labels.append(local_dt.strftime("%b %d"))
        volumes.append(session_volume)
        working_sets_counts.append(session_working_sets)
        mean_1rm_deltas.append(mean_pct)
        mean_1rm_raw_deltas.append(mean_raw)
        mean_1rm_compared_counts.append(len(pct_deltas))

        sessions_list.append({
            "id": w.id,
            "date_label": local_dt.strftime("%b %d, %Y"),
            "location": w.location,
            "duration_minutes": w.duration_minutes,
            "exercise_count": len(w.exercises),
            "volume": session_volume,
        })

    exercises_out = []
    for et in exercise_tracker.values():
        et["delta_1rm"] = (
            round(et["latest_1rm"] - et["first_1rm"], 1)
            if et["first_1rm"] > 0 and et["latest_1rm"] > 0
            else 0.0
        )
        exercises_out.append(et)

    exercises_out.sort(key=lambda e: (-e["sessions"], e["name"].lower()))
    sessions_list.reverse()

    total_sessions = len(workouts)
    avg_volume = round(total_volume_sum / total_sessions, 1) if total_sessions else 0.0
    avg_duration = round(sum(durations) / len(durations)) if durations else 0

    return {
        "labels": labels,
        "volumes": volumes,
        "working_sets": working_sets_counts,
        "mean_1rm_deltas": mean_1rm_deltas,
        "mean_1rm_raw_deltas": mean_1rm_raw_deltas,
        "mean_1rm_compared_counts": mean_1rm_compared_counts,
        "summary": {
            "total_sessions": total_sessions,
            "avg_volume": avg_volume,
            "best_volume": round(best_volume, 1),
            "avg_duration": avg_duration,
        },
        "exercises": exercises_out,
        "sessions": sessions_list,
    }
