import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.config import LOCAL_TZ
from app.models import CardioSession, Workout, WorkoutSet

STANDARD_MUSCLE_GROUPS = ["Chest", "Back", "Legs", "Bicep", "Tricep", "Shoulders", "Abdomen"]
STANDARD_CARDIO_ACTIVITIES = ["Treadmill", "Run", "Walk", "Cycling", "Stairmaster", "Rowing", "Other"]
MACHINE_TYPES = ["Discs", "Bricks", "Bodyweight", "Free Weight", "Cable"]


def to_local_dt(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ)


def safe_redirect(url: Optional[str], fallback: str = "/") -> str:
    cleaned = str(url or "").strip()
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    return fallback


def parse_optional_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except (ValueError, TypeError):
        return None


def parse_int(value: Any, default: int = 0, min_val: Optional[int] = None) -> int:
    parsed = parse_optional_int(value)
    result = default if parsed is None else parsed
    if min_val is not None:
        result = max(min_val, result)
    return result


def parse_optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except (ValueError, TypeError):
        return None


def parse_float(value: Any, default: float = 0.0, min_val: Optional[float] = None) -> float:
    parsed = parse_optional_float(value)
    result = default if parsed is None else parsed
    if min_val is not None:
        result = max(min_val, result)
    return result


def parse_local_datetime(value: Any, fallback: Optional[datetime] = None) -> datetime:
    try:
        dt = datetime.fromisoformat(str(value).strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=LOCAL_TZ)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return fallback if fallback is not None else datetime.now(timezone.utc)


def format_pace(duration_minutes: int, distance_km: float) -> str:
    if not distance_km or distance_km <= 0 or not duration_minutes or duration_minutes <= 0:
        return "—"
    total_sec = int(round((duration_minutes * 60) / distance_km))
    mins, secs = divmod(total_sec, 60)
    return f"{mins}:{secs:02d} /km"


def parse_set_payload(data: dict[str, Any]) -> tuple[float, int, str, Optional[str], int]:
    """Parse set JSON payload into (weight, reps, set_type, cluster_str, effective_reps_for_1rm)."""
    weight = parse_float(data.get("weight"), default=0.0)
    set_type = str(data.get("set_type", "Failure")).strip() or "Failure"

    if set_type == "Cluster":
        raw_clusters = data.get("cluster_reps", [])
        if isinstance(raw_clusters, list):
            clusters = [str(c).strip() for c in raw_clusters if str(c).strip().isdigit()]
        else:
            clusters = re.findall(r"\d+", str(raw_clusters or ""))
        reps = sum(int(c) for c in clusters)
        cluster_str = ",".join(clusters)
        effective_reps = max((int(c) for c in clusters), default=0)
        return weight, reps, set_type, cluster_str, effective_reps

    reps = parse_int(data.get("reps"), default=0, min_val=0)
    return weight, reps, set_type, None, reps


def format_set_weight(weight: float, is_bodyweight: bool = False, bodyweight: float = 0.0) -> str:
    w_str = f"{weight:g}"
    if not is_bodyweight:
        return w_str
    bw_label = f"BW ({bodyweight:g}kg)" if bodyweight and bodyweight > 0 else "BW"
    if weight == 0:
        return bw_label
    if weight > 0:
        return f"{bw_label} + {w_str}"
    return f"{bw_label} - {abs(weight):g}"


def serialize_set(
    s: WorkoutSet,
    estimate_1rm_fn,
    is_bodyweight: bool = False,
    bodyweight: float = 0.0,
) -> dict:
    load = max(0.0, round(bodyweight + s.weight, 2)) if is_bodyweight else max(0.0, float(s.weight))
    if s.set_type == "Cluster" and s.cluster_reps:
        max_rep = max((int(c) for c in s.cluster_reps.split(",") if c.isdigit()), default=0)
        est = estimate_1rm_fn(load, max_rep)
    elif s.set_type == "Failure":
        est = estimate_1rm_fn(load, s.reps)
    else:
        est = None
    return {
        "id": s.id,
        "set_number": s.set_number,
        "weight": s.weight,
        "display_weight": format_set_weight(s.weight, is_bodyweight=is_bodyweight, bodyweight=bodyweight),
        "is_bodyweight": is_bodyweight,
        "reps": s.reps,
        "set_type": s.set_type,
        "cluster_reps": s.cluster_reps or "",
        "is_pr": s.is_pr,
        "est_1rm": est,
    }


def serialize_workout_summary(w: Workout, exercise_count: Optional[int] = None) -> dict:
    local_dt = to_local_dt(w.started_at)
    return {
        "id": w.id,
        "kind": "workout",
        "title": w.title,
        "location": w.location,
        "duration_minutes": w.duration_minutes,
        "exercise_count": exercise_count if exercise_count is not None else len(w.exercises),
        "is_completed": w.is_completed,
        "date_label": local_dt.strftime("%b %d, %Y"),
        "time_label": local_dt.strftime("%H:%M"),
        "sort_ts": local_dt.isoformat(),
    }


def serialize_cardio_summary(c: CardioSession, workout_title: Optional[str] = None) -> dict:
    local_dt = to_local_dt(c.started_at)
    return {
        "id": c.id,
        "kind": "cardio",
        "activity_type": c.activity_type,
        "duration_minutes": c.duration_minutes,
        "distance_km": round(c.distance_km, 2),
        "pace": format_pace(c.duration_minutes, c.distance_km),
        "bpm_avg": c.bpm_avg,
        "bpm_high": c.bpm_high,
        "notes": c.notes or "",
        "workout_id": c.workout_id,
        "workout_title": workout_title or "",
        "date_label": local_dt.strftime("%b %d, %Y"),
        "time_label": local_dt.strftime("%H:%M"),
        "started_at_local": local_dt.strftime("%Y-%m-%dT%H:%M"),
        "sort_ts": local_dt.isoformat(),
    }
