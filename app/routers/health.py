from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.deps import DbSession
from app.errors import AppError

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/healthz/ready")
def healthz_ready(db: DbSession) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise AppError(503, "database_unavailable", "Database is not reachable") from exc
    return {"status": "ready", "database": "ok"}
