"""The FastAPI application. Run locally with: .venv\\Scripts\\python -m uvicorn app.main:app --port 8000"""

import logging

from fastapi import FastAPI

from app.api import (
    analysis,
    checks,
    crawls,
    health,
    insights,
    me,
    pages,
    public_sites,
    reports,
    search,
    sites,
    structure,
    website,
)
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.request_id import RequestIdMiddleware
from app.core.runtime import prepare_runtime


def create_app() -> FastAPI:
    settings = get_settings()
    prepare_runtime(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # Fetched addresses are recorded in the audit log, not repeated in the server log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = FastAPI(
        title="ZoiQuest API",
        version="0.1.0",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(me.router)
    app.include_router(sites.router)
    app.include_router(public_sites.router)
    app.include_router(crawls.router)
    app.include_router(pages.router)
    app.include_router(checks.router)
    app.include_router(structure.router)
    app.include_router(insights.router)
    app.include_router(website.router)
    app.include_router(analysis.router)
    app.include_router(reports.router)
    app.include_router(search.router)
    app.include_router(search.callback_router)
    return app


app = create_app()
