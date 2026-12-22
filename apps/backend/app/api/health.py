"""Health checks: /health says the process is up, /health/ready that the database is usable."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_session

router = APIRouter(tags=["health"])


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict:
    return {"status": "ok", "environment": settings.environment}


@router.get("/health/ready")
def ready(session: Session = Depends(get_session)) -> JSONResponse:
    try:
        version = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except SQLAlchemyError:
        return JSONResponse(
            {"status": "unavailable", "database": "unreachable or not migrated"}, status_code=503
        )
    return JSONResponse({"status": "ok", "database": "ok", "migration": version})
