from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """Create one shared SQLAlchemy engine, configured for Neon serverless Postgres."""
    url = get_settings().sqlalchemy_database_url
    if not url or "user:password@host" in url:
        raise RuntimeError("DATABASE_URL is missing or still using the placeholder value in .env.")

    # pool_pre_ping wakes up / replaces stale connections after Neon scales to zero.
    return create_engine(url, pool_pre_ping=True, pool_recycle=300)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a DB session and closes it after each request."""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
