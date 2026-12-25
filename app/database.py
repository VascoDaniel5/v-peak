from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, create_engine

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def set_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(engine)

    with engine.begin() as conn:
        # 1. Drop unique index on exercises.name if present
        indexes = conn.execute(
            text("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='exercises'")
        ).fetchall()
        for idx_name, idx_sql in indexes:
            if idx_sql and "UNIQUE" in idx_sql.upper() and "name" in idx_sql.lower():
                conn.execute(text(f'DROP INDEX "{idx_name}"'))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_exercises_name ON exercises (name)"))

        # 2. Rebuild exercises table if UNIQUE was embedded in the table schema
        table_row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='exercises'")
        ).fetchone()
        if table_row and table_row[0] and "UNIQUE" in table_row[0].upper():
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            conn.execute(text("""
                CREATE TABLE exercises_new (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR NOT NULL,
                    muscle_group VARCHAR NOT NULL DEFAULT 'General',
                    complementary_muscles VARCHAR,
                    machine_type VARCHAR NOT NULL DEFAULT 'Discs',
                    machine_make VARCHAR,
                    equipment VARCHAR NOT NULL DEFAULT 'Barbell',
                    created_at DATETIME NOT NULL
                )
            """))
            conn.execute(text("""
                INSERT INTO exercises_new (id, name, muscle_group, complementary_muscles, machine_type, machine_make, equipment, created_at)
                SELECT id, name, muscle_group, complementary_muscles, machine_type, machine_make, equipment, created_at FROM exercises
            """))
            conn.execute(text("DROP TABLE exercises"))
            conn.execute(text("ALTER TABLE exercises_new RENAME TO exercises"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_exercises_name ON exercises (name)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_exercises_created_at ON exercises (created_at)"))
            conn.execute(text("PRAGMA foreign_keys=ON"))

        # 3. Safely add is_completed and client_sync_id columns without losing existing data
        workout_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(workouts)")).fetchall()]
        if "is_completed" not in workout_cols:
            conn.execute(text("ALTER TABLE workouts ADD COLUMN is_completed BOOLEAN NOT NULL DEFAULT 1"))
        if "client_sync_id" not in workout_cols:
            conn.execute(text("ALTER TABLE workouts ADD COLUMN client_sync_id VARCHAR"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_workouts_client_sync_id ON workouts (client_sync_id)"))

        cardio_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(cardio_sessions)")).fetchall()]
        if "client_sync_id" not in cardio_cols:
            conn.execute(text("ALTER TABLE cardio_sessions ADD COLUMN client_sync_id VARCHAR"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_cardio_sessions_client_sync_id ON cardio_sessions (client_sync_id)"))

        # 4. Ensure foreign-key indexes exist for fast joins on existing databases
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_workout_exercises_workout_id ON workout_exercises (workout_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_workout_exercises_exercise_id ON workout_exercises (exercise_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_sets_workout_exercise_id ON sets (workout_exercise_id)"))


def get_session():
    with Session(engine) as session:
        yield session
        