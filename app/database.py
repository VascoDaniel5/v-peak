from sqlmodel import SQLModel, Session, create_engine
from sqlalchemy import text

DATABASE_URL = "sqlite:///./workouts.db"

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False},
)

def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(engine)
    # Fix for Internal Server Errors: if the old database exists without the 'location' column, recreate it
    with Session(engine) as session:
        try:
            session.exec(text("SELECT location FROM workouts LIMIT 1"))
        except Exception:
            SQLModel.metadata.drop_all(engine)
            SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as session:
        yield session
        