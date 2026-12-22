"""Process settings that must be in place before Crawl4AI is imported.

Crawl4AI creates a working folder when it is imported, prints a cloud notice when a crawler
starts, and Playwright looks for browsers in a shared folder on C:. ZoiQuest uses Crawl4AI only
to process HTML it has already fetched, so it points both folders at D: and keeps the browser
folder empty: any attempt to start a browser fails instead of finding one.
"""

import os

from app.core.config import Settings


def prepare_runtime(settings: Settings) -> None:
    crawl4ai_dir = settings.local_directory / "crawl4ai"
    browsers_dir = settings.local_directory / "playwright-browsers-empty"
    crawl4ai_dir.mkdir(parents=True, exist_ok=True)
    browsers_dir.mkdir(parents=True, exist_ok=True)
    os.environ["CRAWL4_AI_BASE_DIRECTORY"] = str(crawl4ai_dir)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_dir)
    os.environ["CRAWL4AI_NO_CLOUD_NOTICE"] = "1"
