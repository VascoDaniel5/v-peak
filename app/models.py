from datetime import datetime, timezone
from typing import List, Optional
from sqlmodel import Field, Relationship, SQLModel

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class Exercise(SQLModel, table=True):
    __tablename__ = "exercises"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    muscle_group: str = Field(default="General")
    complementary_muscles: Optional[str] = Field(default=None)
    machine_type: str = Field(default="Discs")
    machine_make: Optional[str] = Field(default=None)
    equipment: str = Field(default="Barbell")
    created_at: datetime = Field(default_factory=utc_now, index=True)

    workout_exercises: List["WorkoutExercise"] = Relationship(back_populates="exercise")

class Workout(SQLModel, table=True):
    __tablename__ = "workouts"
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str = Field(default="Workout Session")
    started_at: datetime = Field(default_factory=utc_now, index=True)
    location: str = Field(default="My Gym")
    duration_minutes: int = Field(default=0)
    notes: Optional[str] = Field(default=None)
    bodyweight: Optional[float] = Field(default=None)
    bpm_avg: Optional[int] = Field(default=None)
    bpm_high: Optional[int] = Field(default=None)
    is_completed: bool = Field(default=True)
    client_sync_id: Optional[str] = Field(default=None, index=True)

    exercises: List["WorkoutExercise"] = Relationship(
        back_populates="workout",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

class WorkoutExercise(SQLModel, table=True):
    __tablename__ = "workout_exercises"
    id: Optional[int] = Field(default=None, primary_key=True)
    workout_id: int = Field(foreign_key="workouts.id", index=True)
    exercise_id: int = Field(foreign_key="exercises.id", index=True)
    order_index: int = Field(default=1)
    notes: Optional[str] = Field(default=None)
    workout: Optional[Workout] = Relationship(back_populates="exercises")
    exercise: Optional[Exercise] = Relationship(back_populates="workout_exercises")
    sets: List["WorkoutSet"] = Relationship(
        back_populates="workout_exercise",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

class WorkoutSet(SQLModel, table=True):
    __tablename__ = "sets"
    id: Optional[int] = Field(default=None, primary_key=True)
    workout_exercise_id: int = Field(foreign_key="workout_exercises.id", index=True)
    set_number: int = Field(default=1)
    weight: float = Field(default=0.0)
    reps: int = Field(default=0)
    set_type: str = Field(default="Failure")
    cluster_reps: Optional[str] = Field(default=None)
    is_pr: bool = Field(default=False)
    workout_exercise: Optional[WorkoutExercise] = Relationship(back_populates="sets")


class CardioSession(SQLModel, table=True):
    __tablename__ = "cardio_sessions"
    id: Optional[int] = Field(default=None, primary_key=True)
    activity_type: str = Field(default="Treadmill", index=True)
    started_at: datetime = Field(default_factory=utc_now, index=True)
    duration_minutes: int = Field(default=0)
    distance_km: float = Field(default=0.0)
    bpm_avg: Optional[int] = Field(default=None)
    bpm_high: Optional[int] = Field(default=None)
    notes: Optional[str] = Field(default=None)
    workout_id: Optional[int] = Field(default=None, foreign_key="workouts.id", index=True)
    client_sync_id: Optional[str] = Field(default=None, index=True)

    