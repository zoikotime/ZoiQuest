"""Shared FastAPI dependencies. Tests replace get_fetcher to use their own address resolver."""

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.fetching.fetcher import SafeFetcher


def get_fetcher(settings: Settings = Depends(get_settings)) -> SafeFetcher:
    return SafeFetcher(settings)
