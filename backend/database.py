from collections.abc import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from backend.config import DATABASE_URL, IS_VERCEL

is_sqlite = DATABASE_URL.startswith("sqlite")
engine_kwargs: dict = {}
if is_sqlite:
    engine_kwargs["pool_pre_ping"] = True
    engine_kwargs["connect_args"] = {"check_same_thread": False}
elif "postgresql" in DATABASE_URL:
    if IS_VERCEL:
        # NullPool avoids exhausting Supabase PgBouncer across concurrent serverless Lambdas
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["pool_size"] = 3
        engine_kwargs["max_overflow"] = 7
        engine_kwargs["pool_timeout"] = 15
        engine_kwargs["pool_recycle"] = 180
    engine_kwargs["connect_args"] = {"prepare_threshold": None, "connect_timeout": 10}
else:
    engine_kwargs["pool_pre_ping"] = True

engine = create_engine(DATABASE_URL, **engine_kwargs)
if is_sqlite:
    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
