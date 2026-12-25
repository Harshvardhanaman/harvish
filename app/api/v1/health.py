import logging

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_db

logger = logging.getLogger("harvish.health")
router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Quick liveness check (no external dependencies)."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
    }


@router.get("/health/db")
def db_health_check(db: Session = Depends(get_db)) -> dict[str, str | bool]:
    """Verify live PostgreSQL connectivity and pgvector availability."""
    try:
        db.execute(text("SELECT 1"))
        has_vector = db.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
        ).scalar_one()
    except Exception:
        logger.exception("Database health check failed")
        raise AppError("DB_UNAVAILABLE", "Database connection failed.", status_code=503) from None

    return {"status": "ok", "database": "connected", "pgvector": bool(has_vector)}
