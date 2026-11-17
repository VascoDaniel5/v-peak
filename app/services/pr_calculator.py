from sqlmodel import Session, select
from app.models import WorkoutExercise, WorkoutSet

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
    from app.models import Workout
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
        # Only Failure and Cluster sets count toward working volume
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
                
        # Volume calculates the total sum across all clusters perfectly
        session_volume = round(sum(s.weight * s.reps for s in working_sets), 2)
        session_max_weight = max(s.weight for s in working_sets)

        best_1rm = max(best_1rm, session_1rm)
        heaviest_weight = max(heaviest_weight, session_max_weight)
        labels.append(workout.started_at.strftime("%Y-%m-%d"))
        est_1rms.append(session_1rm)
        volumes.append(session_volume)

    return {
        "labels": labels, "est_1rms": est_1rms, "volumes": volumes,
        "summary": {"best_1rm": best_1rm, "heaviest_weight": heaviest_weight, "total_sessions": len(labels)}
    }
