from sqlmodel import Session, select
from app.models import Workout, WorkoutExercise, WorkoutSet

def estimate_1rm(weight: float, reps: int) -> float:
    if reps <= 0 or weight <= 0:
        return 0.0
    if reps == 1:
        return round(weight, 2)
    return round(weight * (1 + reps / 30.0), 2)

def is_new_pr(session: Session, exercise_id: int, weight: float, reps: int) -> bool:
    candidate_1rm = estimate_1rm(weight, reps)
    if candidate_1rm <= 0:
        return False

    statement = (
        select(WorkoutSet)
        .join(WorkoutExercise)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
    )
    existing_sets = session.exec(statement).all()
    if not existing_sets:
        return True

    best_existing = 0.0
    for s in existing_sets:
        if s.set_type == "Cluster" and s.cluster_reps:
            m_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
            best_existing = max(best_existing, estimate_1rm(s.weight, m_rep))
        else:
            best_existing = max(best_existing, estimate_1rm(s.weight, s.reps))

    return candidate_1rm > best_existing

def get_exercise_progress(session: Session, exercise_id: int) -> dict:
    statement = (
        select(WorkoutExercise, Workout)
        .join(Workout)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .order_by(Workout.started_at.asc())
    )
    results = session.exec(statement).all()

    labels, est_1rms, volumes = [], [], []
    best_1rm, heaviest_weight = 0.0, 0.0

    for we, workout in results:
        working_sets = [s for s in we.sets if s.set_type in ["Failure", "Cluster"] and s.weight > 0 and s.reps > 0]
        if not working_sets:
            continue

        session_1rm = 0.0
        for s in working_sets:
            if s.set_type == "Cluster" and s.cluster_reps:
                m_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
                session_1rm = max(session_1rm, estimate_1rm(s.weight, m_rep))
            else:
                session_1rm = max(session_1rm, estimate_1rm(s.weight, s.reps))

        session_volume = round(sum(s.weight * s.reps for s in working_sets), 2)
        session_max_weight = max(s.weight for s in working_sets)

        best_1rm = max(best_1rm, session_1rm)
        heaviest_weight = max(heaviest_weight, session_max_weight)
        labels.append(workout.started_at.strftime("%Y-%m-%d"))
        est_1rms.append(session_1rm)
        volumes.append(session_volume)

    return {
        "labels": labels,
        "est_1rms": est_1rms,
        "volumes": volumes,
        "summary": {
            "best_1rm": best_1rm,
            "heaviest_weight": heaviest_weight,
            "total_sessions": len(labels),
        },
    }

def get_exercise_full_stats(session: Session, exercise_id: int) -> dict:
    statement = (
        select(WorkoutExercise, Workout)
        .join(Workout)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .order_by(Workout.started_at.desc())
    )
    results = session.exec(statement).all()

    best_1rm = 0.0
    heaviest_weight = 0.0
    total_volume = 0.0
    total_working_sets = 0
    history = []

    for we, workout in results:
        sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
        working_sets = [s for s in sorted_sets if s.set_type in ["Failure", "Cluster"] and s.weight > 0 and s.reps > 0]

        session_vol = round(sum(s.weight * s.reps for s in working_sets), 2)
        total_volume += session_vol
        total_working_sets += len(working_sets)

        for s in working_sets:
            heaviest_weight = max(heaviest_weight, s.weight)
            if s.set_type == "Cluster" and s.cluster_reps:
                m_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
                best_1rm = max(best_1rm, estimate_1rm(s.weight, m_rep))
            else:
                best_1rm = max(best_1rm, estimate_1rm(s.weight, s.reps))

        history.append({
            "workout": workout,
            "sets": sorted_sets,
            "session_volume": session_vol,
        })

    return {
        "best_1rm": round(best_1rm, 2),
        "heaviest_weight": round(heaviest_weight, 2),
        "total_volume": round(total_volume, 2),
        "total_sessions": len(results),
        "total_working_sets": total_working_sets,
        "history": history,
    }

def get_workout_division_progress(session: Session, title: str) -> dict:
    target = title.strip().lower()
    all_workouts = session.exec(select(Workout).order_by(Workout.started_at.asc())).all()
    matching = [w for w in all_workouts if w.title.strip().lower() == target]

    labels = []
    volumes = []
    durations = []
    working_sets_series = []
    sessions_list = []

    # Track per-exercise progression across this training division
    exercise_map: dict[int, dict] = {}

    for w in matching:
        session_vol = 0.0
        session_working_sets = 0

        for we in w.exercises:
            ex = we.exercise
            if not ex:
                continue

            working_sets = [
                s for s in we.sets
                if s.set_type in ["Failure", "Cluster"] and s.weight > 0 and s.reps > 0
            ]
            ex_vol = round(sum(s.weight * s.reps for s in working_sets), 2)
            session_vol += ex_vol
            session_working_sets += len(working_sets)

            ex_best_1rm = 0.0
            ex_max_weight = 0.0
            for s in working_sets:
                ex_max_weight = max(ex_max_weight, s.weight)
                if s.set_type == "Cluster" and s.cluster_reps:
                    m_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
                    ex_best_1rm = max(ex_best_1rm, estimate_1rm(s.weight, m_rep))
                else:
                    ex_best_1rm = max(ex_best_1rm, estimate_1rm(s.weight, s.reps))

            if ex.id not in exercise_map:
                exercise_map[ex.id] = {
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

            entry = exercise_map[ex.id]
            entry["sessions"] += 1
            if ex_best_1rm > 0:
                if entry["first_1rm"] == 0.0:
                    entry["first_1rm"] = ex_best_1rm
                entry["latest_1rm"] = ex_best_1rm
                entry["best_1rm"] = max(entry["best_1rm"], ex_best_1rm)
            entry["heaviest_weight"] = max(entry["heaviest_weight"], ex_max_weight)

        session_vol = round(session_vol, 2)
        date_str = w.started_at.strftime("%Y-%m-%d")
        labels.append(date_str)
        volumes.append(session_vol)
        durations.append(w.duration_minutes or 0)
        working_sets_series.append(session_working_sets)

        sessions_list.append({
            "id": w.id,
            "date_label": w.started_at.strftime("%b %d, %Y"),
            "location": w.location,
            "duration_minutes": w.duration_minutes or 0,
            "volume": session_vol,
            "working_sets": session_working_sets,
            "exercise_count": len(w.exercises),
        })

    exercises_breakdown = []
    for entry in exercise_map.values():
        delta = round(entry["latest_1rm"] - entry["first_1rm"], 2) if entry["first_1rm"] > 0 else 0.0
        entry["delta_1rm"] = delta
        exercises_breakdown.append(entry)

    exercises_breakdown.sort(key=lambda x: (-x["sessions"], x["name"].lower()))

    valid_durations = [d for d in durations if d > 0]
    avg_duration = round(sum(valid_durations) / len(valid_durations)) if valid_durations else 0
    avg_volume = round(sum(volumes) / len(volumes), 1) if volumes else 0.0
    best_volume = round(max(volumes), 1) if volumes else 0.0

    return {
        "title": title,
        "labels": labels,
        "volumes": volumes,
        "durations": durations,
        "working_sets": working_sets_series,
        "summary": {
            "total_sessions": len(matching),
            "avg_volume": avg_volume,
            "best_volume": best_volume,
            "avg_duration": avg_duration,
        },
        "exercises": exercises_breakdown,
        "sessions": list(reversed(sessions_list)),
    }
