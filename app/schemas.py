from typing import Optional, Union

from pydantic import BaseModel, Field

NumericInput = Union[int, float, str, None]


class SetPayload(BaseModel):
    weight: NumericInput = 0.0
    reps: NumericInput = 0
    set_type: str = "Failure"
    cluster_reps: Union[list[Union[int, str]], str, None] = None


class SyncExercisePayload(BaseModel):
    exercise_id: NumericInput = None
    name: str = ""
    muscle_group: str = "Chest"
    complementary_muscles: Optional[str] = None
    machine_type: str = "Discs"
    machine_make: Optional[str] = None
    sets: list[SetPayload] = Field(default_factory=list)


class SyncWorkoutPayload(BaseModel):
    client_sync_id: str = ""
    title: str = "Workout Session"
    location: str = "My Gym"
    started_at: Optional[str] = None
    duration_minutes: NumericInput = 60
    notes: Optional[str] = None
    bodyweight: NumericInput = None
    bpm_avg: NumericInput = None
    bpm_high: NumericInput = None
    exercises: list[SyncExercisePayload] = Field(default_factory=list)


class SyncCardioPayload(BaseModel):
    client_sync_id: str = ""
    activity_type: str = "Treadmill"
    started_at: Optional[str] = None
    duration_minutes: NumericInput = 1
    distance_km: NumericInput = 0.0
    bpm_avg: NumericInput = None
    bpm_high: NumericInput = None
    notes: Optional[str] = None
    workout_id: NumericInput = None
    workout_client_sync_id: Optional[str] = None


class SyncPayload(BaseModel):
    workouts: list[SyncWorkoutPayload] = Field(default_factory=list)
    cardio: list[SyncCardioPayload] = Field(default_factory=list)
