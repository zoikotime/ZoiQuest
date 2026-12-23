"""Process settings that must be in place before Crawl4AI is imported.

Crawl4AI creates a working folder when it is imported, prints a cloud notice when a crawler
starts, and Playwright looks for browsers in a shared folder on C:. Both folders are pointed at
the local directory, and the browser folder is kept empty: Playwright never downloads or finds a
bundled browser there. Rendering (app.collection.rendering) uses an installed browser by its
channel instead, with the Chromium sandbox on, because it renders pages from other sites.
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
    # Crawl4AI launches Chromium without its sandbox unless asked; rendered pages are untrusted.
    os.environ["CRAWL4AI_CHROMIUM_SANDBOX"] = "true"
