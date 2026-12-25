from bisect import bisect_right
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import selectinload
from sqlmodel import Session, func, select

from app.models import Exercise, Workout, WorkoutExercise, WorkoutSet
from app.utils import to_local_dt


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _load_bw_timeline(session: Session) -> tuple[list[datetime], list[float]]:
    """Return sorted (timestamps_utc, bodyweights) for all workouts with logged bodyweight."""
    rows = session.exec(
        select(Workout.started_at, Workout.bodyweight)
        .where(Workout.bodyweight != None)  # noqa: E711
        .order_by(Workout.started_at.asc())
    ).all()
    times: list[datetime] = []
    weights: list[float] = []
    for started_at, bw in rows:
        if bw is not None and bw > 0:
            times.append(_as_utc(started_at))
            weights.append(float(bw))
    return times, weights


def resolve_workout_bodyweight(
    session: Session,
    workout: Optional[Workout],
    bw_timeline: Optional[tuple[list[datetime], list[float]]] = None,
) -> float:
    """Resolve effective bodyweight for a workout: its own BW, else latest prior logged BW, else latest overall."""
    if workout is not None and workout.bodyweight is not None and workout.bodyweight > 0:
        return float(workout.bodyweight)

    times, weights = bw_timeline if bw_timeline is not None else _load_bw_timeline(session)
    if not weights:
        return 0.0

    if workout is None:
        return weights[-1]

    target = _as_utc(workout.started_at)
    idx = bisect_right(times, target) - 1
    if idx >= 0:
        return weights[idx]
    return weights[0]


def effective_load(weight: float, is_bodyweight: bool = False, bodyweight: float = 0.0) -> float:
    """Return total resistance moved for a set. For Bodyweight exercises: max(0, BW + added_weight)."""
    if is_bodyweight:
        return max(0.0, round(bodyweight + weight, 2))
    return max(0.0, float(weight))


def estimate_1rm(weight: float, reps: int) -> float:
    if weight <= 0 or reps <= 0:
        return 0.0
    if reps == 1:
        return round(weight, 1)
    return round(weight * (1 + reps / 30.0), 1)


def _set_effective_1rm(
    s: WorkoutSet,
    is_bodyweight: bool = False,
    bodyweight: float = 0.0,
) -> float:
    load = effective_load(s.weight, is_bodyweight=is_bodyweight, bodyweight=bodyweight)
    if s.set_type == "Cluster" and s.cluster_reps:
        max_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
        return estimate_1rm(load, max_rep)
    if s.set_type == "Failure":
        return estimate_1rm(load, s.reps)
    return 0.0


def is_new_pr(
    session: Session,
    exercise_id: int,
    weight: float,
    reps: int,
    exclude_set_id: Optional[int] = None,
    workout: Optional[Workout] = None,
) -> bool:
    exercise = session.get(Exercise, exercise_id)
    is_bw = bool(exercise and exercise.machine_type == "Bodyweight")
    bw_timeline = _load_bw_timeline(session) if is_bw else None
    cand_bw = resolve_workout_bodyweight(session, workout, bw_timeline) if is_bw else 0.0
    cand_load = effective_load(weight, is_bodyweight=is_bw, bodyweight=cand_bw)
    candidate = estimate_1rm(cand_load, reps)
    if candidate <= 0:
        return False

    stmt = (
        select(WorkoutSet, Workout)
        .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .join(Workout, WorkoutExercise.workout_id == Workout.id)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
    )
    if exclude_set_id is not None:
        stmt = stmt.where(WorkoutSet.id != exclude_set_id)

    rows = session.exec(stmt).all()
    best = 0.0
    for s, w in rows:
        set_bw = resolve_workout_bodyweight(session, w, bw_timeline) if is_bw else 0.0
        est = _set_effective_1rm(s, is_bodyweight=is_bw, bodyweight=set_bw)
        if est > best:
            best = est
    return candidate > best


def recalculate_bodyweight_prs_for_workout(session: Session, workout: Workout) -> None:
    """Re-evaluate PR flags on all Bodyweight working sets in a workout (e.g. after updating bodyweight)."""
    bw_timeline = _load_bw_timeline(session)
    workout_bw = resolve_workout_bodyweight(session, workout, bw_timeline)

    for we in workout.exercises:
        if not we.exercise or we.exercise.machine_type != "Bodyweight":
            continue
        sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
        for s in sorted_sets:
            if s.set_type not in ("Failure", "Cluster"):
                s.is_pr = False
                session.add(s)
                continue
            if s.set_type == "Cluster" and s.cluster_reps:
                eff_reps = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
            else:
                eff_reps = s.reps
            # Compare against all sets strictly before this workout or earlier in this workout
            cand_load = effective_load(s.weight, is_bodyweight=True, bodyweight=workout_bw)
            candidate = estimate_1rm(cand_load, eff_reps)
            if candidate <= 0:
                s.is_pr = False
                session.add(s)
                continue

            other_rows = session.exec(
                select(WorkoutSet, Workout)
                .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
                .join(Workout, WorkoutExercise.workout_id == Workout.id)
                .where(WorkoutExercise.exercise_id == we.exercise_id)
                .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
                .where(WorkoutSet.id != s.id)
            ).all()

            best_prior = 0.0
            w_utc = _as_utc(workout.started_at)
            for other_s, other_w in other_rows:
                other_utc = _as_utc(other_w.started_at)
                if other_utc > w_utc:
                    continue
                if other_w.id == workout.id and other_s.set_number > s.set_number:
                    continue
                other_bw = resolve_workout_bodyweight(session, other_w, bw_timeline)
                est = _set_effective_1rm(other_s, is_bodyweight=True, bodyweight=other_bw)
                if est > best_prior:
                    best_prior = est

            s.is_pr = candidate > best_prior
            session.add(s)


def get_batch_exercise_stats(session: Session, exercise_ids: list[int]) -> dict[int, dict]:
    """Compute summary stats for many exercises in 3 queries instead of N+1."""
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

    ex_types = {
        eid: mtype
        for eid, mtype in session.exec(
            select(Exercise.id, Exercise.machine_type).where(Exercise.id.in_(exercise_ids))
        ).all()
    }
    bw_timeline = _load_bw_timeline(session) if "Bodyweight" in ex_types.values() else None

    session_counts = session.exec(
        select(WorkoutExercise.exercise_id, func.count(WorkoutExercise.id))
        .where(WorkoutExercise.exercise_id.in_(exercise_ids))
        .group_by(WorkoutExercise.exercise_id)
    ).all()
    for eid, count in session_counts:
        stats_map[eid]["total_sessions"] = count

    working_rows = session.exec(
        select(WorkoutExercise.exercise_id, WorkoutSet, Workout)
        .join(WorkoutSet, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .join(Workout, WorkoutExercise.workout_id == Workout.id)
        .where(WorkoutExercise.exercise_id.in_(exercise_ids))
        .where(WorkoutSet.set_type.in_(["Failure", "Cluster"]))
    ).all()

    for eid, s, w in working_rows:
        entry = stats_map[eid]
        entry["total_working_sets"] += 1
        is_bw = ex_types.get(eid) == "Bodyweight"
        bw = resolve_workout_bodyweight(session, w, bw_timeline) if is_bw else 0.0
        est = _set_effective_1rm(s, is_bodyweight=is_bw, bodyweight=bw)
        load = effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw)
        if est > entry["best_1rm"]:
            entry["best_1rm"] = round(est, 1)
        if load > entry["heaviest_weight"]:
            entry["heaviest_weight"] = round(load, 1)

    return stats_map


def get_exercise_progress(session: Session, exercise_id: int) -> dict:
    exercise = session.get(Exercise, exercise_id)
    is_bw = bool(exercise and exercise.machine_type == "Bodyweight")
    bw_timeline = _load_bw_timeline(session) if is_bw else None

    rows = session.exec(
        select(WorkoutExercise, Workout)
        .options(selectinload(WorkoutExercise.sets))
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

        bw = resolve_workout_bodyweight(session, workout, bw_timeline) if is_bw else 0.0
        best_1rm = max((_set_effective_1rm(s, is_bodyweight=is_bw, bodyweight=bw) for s in working_sets), default=0.0)
        session_vol = round(
            sum(effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw) * s.reps for s in working_sets),
            1,
        )

        labels.append(to_local_dt(workout.started_at).strftime("%b %d"))
        est_1rms.append(best_1rm)
        volumes.append(session_vol)

    return {
        "labels": labels,
        "est_1rms": est_1rms,
        "volumes": volumes,
    }


def get_exercise_full_stats(session: Session, exercise_id: int) -> dict:
    exercise = session.get(Exercise, exercise_id)
    is_bw = bool(exercise and exercise.machine_type == "Bodyweight")
    bw_timeline = _load_bw_timeline(session) if is_bw else None

    rows = session.exec(
        select(WorkoutExercise, Workout)
        .options(selectinload(WorkoutExercise.sets))
        .join(Workout, WorkoutExercise.workout_id == Workout.id)
        .where(WorkoutExercise.exercise_id == exercise_id)
        .order_by(Workout.started_at.desc())
    ).all()

    best_1rm = 0.0
    heaviest_weight = 0.0
    best_reps = 0
    total_volume = 0.0
    total_working_sets = 0
    history = []

    for we, workout in rows:
        sorted_sets = sorted(we.sets, key=lambda s: s.set_number)
        working_sets = [s for s in sorted_sets if s.set_type in ("Failure", "Cluster")]
        bw = resolve_workout_bodyweight(session, workout, bw_timeline) if is_bw else 0.0

        session_volume = round(
            sum(effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw) * s.reps for s in working_sets),
            1,
        )
        total_volume += session_volume
        total_working_sets += len(working_sets)

        for s in working_sets:
            est = _set_effective_1rm(s, is_bodyweight=is_bw, bodyweight=bw)
            load = effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw)
            if est > best_1rm:
                best_1rm = est
            if load > heaviest_weight:
                heaviest_weight = load
            if s.reps > best_reps:
                best_reps = s.reps

        history.append({
            "workout": workout,
            "sets": sorted_sets,
            "session_volume": session_volume,
            "effective_bw": bw,
        })

    return {
        "best_1rm": round(best_1rm, 1),
        "heaviest_weight": round(heaviest_weight, 1),
        "best_reps": best_reps,
        "total_volume": round(total_volume, 1),
        "total_sessions": len(rows),
        "total_working_sets": total_working_sets,
        "has_bodyweight_data": bool(bw_timeline and bw_timeline[1]) if is_bw else True,
        "history": history,
    }


def get_workout_division_progress(session: Session, title: str) -> dict:
    clean_title = title.strip().lower()
    workouts = session.exec(
        select(Workout)
        .options(
            selectinload(Workout.exercises).selectinload(WorkoutExercise.exercise),
            selectinload(Workout.exercises).selectinload(WorkoutExercise.sets),
        )
        .where(func.lower(func.trim(Workout.title)) == clean_title)
        .order_by(Workout.started_at.asc())
    ).all()

    bw_timeline = _load_bw_timeline(session)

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
        workout_bw = resolve_workout_bodyweight(session, w, bw_timeline)
        session_volume = 0.0
        session_working_sets = 0
        session_ex_1rms: dict[int, float] = {}

        for we in w.exercises:
            ex = we.exercise
            if not ex:
                continue
            is_bw = ex.machine_type == "Bodyweight"
            bw = workout_bw if is_bw else 0.0

            working_sets = [s for s in we.sets if s.set_type in ("Failure", "Cluster")]
            session_working_sets += len(working_sets)
            session_volume += sum(
                effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw) * s.reps for s in working_sets
            )

            ex_session_1rm = max(
                (_set_effective_1rm(s, is_bodyweight=is_bw, bodyweight=bw) for s in working_sets),
                default=0.0,
            )
            ex_session_heaviest = max(
                (effective_load(s.weight, is_bodyweight=is_bw, bodyweight=bw) for s in working_sets),
                default=0.0,
            )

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
                et["heaviest_weight"] = round(ex_session_heaviest, 1)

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
