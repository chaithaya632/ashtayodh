from collections.abc import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DATABASE_URL

is_sqlite = DATABASE_URL.startswith("sqlite")
engine_kwargs: dict = {"pool_pre_ping": True}
if is_sqlite:
    engine_kwargs["connect_args"] = {"check_same_thread": False}
elif "postgresql" in DATABASE_URL:
    # Safe for Supabase Transaction/Session pooler (PgBouncer) on serverless runtimes
    engine_kwargs["pool_size"] = 3
    engine_kwargs["max_overflow"] = 7
    engine_kwargs["pool_timeout"] = 15
    engine_kwargs["pool_recycle"] = 180
    engine_kwargs["connect_args"] = {"prepare_threshold": None, "connect_timeout": 10}

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
