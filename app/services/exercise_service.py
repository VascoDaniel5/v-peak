from typing import Optional

from sqlmodel import Session, func, select

from app.models import Exercise


def get_or_create_exercise(
    session: Session,
    *,
    name: str,
    muscle_group: str = "Chest",
    complementary_muscles: Optional[str] = None,
    machine_type: str = "Discs",
    machine_make: Optional[str] = None,
) -> Optional[Exercise]:
    """Find an existing exercise variant (case-insensitive name + machine type + make) or create it."""
    clean_name = str(name or "").strip()
    if not clean_name:
        return None

    m_type = str(machine_type or "Discs").strip() or "Discs"
    m_make = str(machine_make or "").strip() or None

    exercise = session.exec(
        select(Exercise)
        .where(func.lower(Exercise.name) == clean_name.lower())
        .where(Exercise.machine_type == m_type)
        .where(Exercise.machine_make == m_make)
    ).first()

    if exercise is None:
        exercise = Exercise(
            name=clean_name,
            muscle_group=str(muscle_group or "Chest").strip() or "Chest",
            complementary_muscles=str(complementary_muscles or "").strip() or None,
            machine_type=m_type,
            machine_make=m_make,
        )
        session.add(exercise)
        session.flush()

    return exercise
