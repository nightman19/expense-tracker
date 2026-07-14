from sqlmodel import SQLModel, Session, create_engine

DATABASE_URL = "sqlite:///./expenses.db"

# check_same_thread=False is needed only for SQLite + FastAPI's threaded requests.
engine = create_engine(DATABASE_URL, echo=False, connect_args={"check_same_thread": False})


def init_db() -> None:
    """
    Create tables on startup. Fine for a learning project; a real app would use Alembic migrations.
    """
    SQLModel.metadata.create_all(engine)


def get_session():
    """FastAPI dependency that yields a DB session per-request."""
    with Session(engine) as session:
        yield session