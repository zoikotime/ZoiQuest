"""Measures crawling, extraction, storage, the database and the API on the generated 1,000-page
measurement site. Synthetic test data only; nothing outside this computer is contacted.

    .venv\\Scripts\\python -m tests.support.measure --out D:\\Temp\\zoiquest\\measure.json

It uses the zoiquest_test database (emptied first and last, as the tests do) and a temporary
content folder under TEMP, deleted at the end. The site runs in its own process, so the memory
measured is the crawl's alone. Runs:
1. A full crawl of the site, without waiting between requests.
2. A repeat crawl after about 9% of the pages changed (conditional requests).
3. A crawl with the default limits (100 pages, 1 second apart).
Then the API (pages, results, comparison, content), the clean-up and a full integrity check.
"""

import argparse
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from dotenv import dotenv_values

BACKEND = Path(__file__).resolve().parents[2]
HOST = "measure.zoiquest.test"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def main() -> None:  # noqa: C901 - one measurement after another
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--full-limit", type=int, default=1100, help="Page requests allowed in runs 1 and 2")
    args = parser.parse_args()

    test_db = os.environ.get("ZQ_TEST_DATABASE_URL") or dotenv_values(BACKEND / ".env").get(
        "ZQ_TEST_DATABASE_URL"
    )
    if not (test_db or "").endswith("/zoiquest_test"):
        sys.exit("ZQ_TEST_DATABASE_URL must point at the zoiquest_test database.")
    port = free_port()
    site_process = subprocess.Popen(  # noqa: S603 - this interpreter and module
        [sys.executable, "-m", "tests.support.measurement_site", "--port", str(port)],
        cwd=BACKEND,
        stdout=subprocess.PIPE,
        text=True,
    )
    site_process.stdout.readline()  # serving
    content_root = Path(tempfile.mkdtemp(prefix="zq-measure-content-", dir=os.environ.get("TEMP")))
    shutil.rmtree(content_root)  # the store creates it with its marker file
    os.environ.update(
        {
            "ZQ_ENVIRONMENT": "test",
            "ZQ_DATABASE_URL": test_db,
            "ZQ_CONTENT_ROOT": str(content_root),
            "ZQ_LOCAL_TEST_SITES": json.dumps({HOST: port}),
            "ZQ_CRAWL_MIN_DELAY_MS": "0",
            "ZQ_CRAWL_MAX_PAGES_LIMIT": str(args.full_limit),
        }
    )
    try:
        report = measure(port, content_root, Path(args.out))
    finally:
        site_process.terminate()
        site_process.wait(10)
        shutil.rmtree(content_root, ignore_errors=True)
    Path(args.out).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))


def measure(port: int, content_root: Path, out: Path) -> dict:  # noqa: C901, PLR0915
    from app.core.memory import peak_rss_bytes, rss_bytes

    started_memory = rss_bytes()
    import httpx
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select, text

    import app.crawling.runner as runner_module
    from app.core.config import get_settings
    from app.crawling.runner import CrawlRunner, _Job
    from app.db.session import _factory, get_engine
    from app.fetching.fetcher import SafeFetcher
    from app.main import create_app
    from app.models import ContentBlob, Crawl
    from app.storage.cleanup import check_storage, run_cleanup
    from app.storage.content_store import ContentStore
    from app.worker import run_once
    from tests.support.factories import make_authorized_site, make_identity

    settings = get_settings()
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")
    tables = (
        "audit_events, storage_cleanup_runs, ownership_challenges, source_grants, sites, memberships, users, "
        "organizations"
    )

    def empty() -> None:
        with get_engine().begin() as conn:
            conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

    empty()
    session = _factory()()
    user, org = make_identity(session, "measure@zoiquest.test", "Measurement test organization")
    site = make_authorized_site(session, org, user, f"http://{HOST}:{port}")
    client = TestClient(create_app())
    headers = {"X-ZoiQuest-Test-User": "measure@zoiquest.test"}
    api = f"/v1/orgs/{org.id}"
    imported_memory = rss_bytes()

    # Timing of each stage, per call.
    timings: dict[str, list[float]] = {}
    sizes: list[tuple[int, float]] = []

    def timed(name, function, *, record_size=False):
        def wrapper(*a, **k):
            start = time.perf_counter()
            try:
                return function(*a, **k)
            finally:
                elapsed = time.perf_counter() - start
                timings.setdefault(name, []).append(elapsed)
                if record_size:
                    sizes.append((len(a[1]) if len(a) > 1 and isinstance(a[1], bytes) else 0, elapsed))

        return wrapper

    runner_module.process_page = timed("extract", runner_module.process_page, record_size=True)
    _Job._request_page = timed("fetch", _Job._request_page)
    _Job._store = timed("store_and_record", _Job._store)
    _Job._record_snapshot = timed("database_record", _Job._record_snapshot)
    _Job._fetch_page = timed("page_total", _Job._fetch_page)
    ContentStore.put = timed("file_write", ContentStore.put)

    class Sampler:
        def __init__(self) -> None:
            self.peak, self.samples, self.running = 0, [], True
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

        def run(self) -> None:
            while self.running:
                value = rss_bytes() or 0
                self.peak = max(self.peak, value)
                self.samples.append(value)
                time.sleep(0.2)

        def stop(self) -> dict:
            self.running = False
            self.thread.join()
            return {
                "peakMB": round(self.peak / 1e6, 1),
                "medianMB": round(statistics.median(self.samples) / 1e6, 1) if self.samples else None,
            }

    def stats(values: list[float]) -> dict:
        if not values:
            return {"count": 0}
        ordered = sorted(values)
        return {
            "count": len(values),
            "totalS": round(sum(values), 2),
            "meanMs": round(1000 * statistics.mean(values), 1),
            "p50Ms": round(1000 * ordered[len(ordered) // 2], 1),
            "p95Ms": round(1000 * ordered[int(len(ordered) * 0.95)], 1),
            "maxMs": round(1000 * ordered[-1], 1),
        }

    def crawl(limits: dict) -> dict:
        timings.clear()
        sizes.clear()
        response = client.post(f"{api}/sites/{site.id}/crawls", json=limits, headers=headers)
        assert response.status_code == 202, response.text
        crawl_id = response.json()["id"]
        runner = CrawlRunner(settings, SafeFetcher(settings), _factory(), "measure-worker")
        sampler = Sampler()
        cpu, wall = time.process_time(), time.perf_counter()
        run_once(runner)
        wall, cpu = time.perf_counter() - wall, time.process_time() - cpu
        memory = sampler.stop()
        body = client.get(f"{api}/crawls/{crawl_id}", headers=headers).json()
        progress = body["progress"]
        buckets: dict[str, list[float]] = {}
        for size, seconds in sizes:
            label = (
                "under 100 KB"
                if size < 100_000
                else "100 KB to 1 MB"
                if size < 1_000_000
                else "1 to 2 MB"
                if size < 2_000_000
                else "over 2 MB"
            )
            buckets.setdefault(label, []).append(seconds)
        return {
            "crawlId": crawl_id,
            "status": body["status"],
            "endReason": body["endReason"],
            "coverage": body["coverage"],
            "pagesRequested": progress["pagesRequested"],
            "pagesAnalysed": progress["pagesAnalysed"],
            "pagesStored": progress["pagesStored"],
            "pagesNotModified": progress["pagesNotModified"],
            "skipped": body["progress"].get("skipped"),
            "failed": body["progress"].get("failed"),
            "wallS": round(wall, 1),
            "cpuS": round(cpu, 1),
            "cpuShare": round(cpu / wall, 2) if wall else None,
            "secondsPerPageRequested": round(wall / max(progress["pagesRequested"], 1), 3),
            "memory": memory,
            "stages": {name: stats(values) for name, values in timings.items()},
            "extractBySize": {label: stats(values) for label, values in sorted(buckets.items())},
        }

    def database() -> dict:
        names = (
            "page_snapshots",
            "page_links",
            "page_images",
            "site_urls",
            "crawl_urls",
            "content_blobs",
            "audit_events",
        )
        out = {}
        with get_engine().connect() as conn:
            for name in names:
                rows = conn.execute(text(f"SELECT count(*) FROM {name}")).scalar()  # noqa: S608 - fixed names
                size = conn.execute(
                    text("SELECT pg_total_relation_size(CAST(:t AS regclass))"), {"t": name}
                ).scalar()
                out[name] = {"rows": rows, "MB": round(size / 1e6, 2)}
            out["databaseMB"] = round(
                conn.execute(text("SELECT pg_database_size(current_database())")).scalar() / 1e6, 1
            )
        return out

    def storage() -> dict:
        files = [p for p in content_root.rglob("*.gz") if "blobs" in p.parts]
        raw, stored = session.execute(
            select(
                func.coalesce(func.sum(ContentBlob.raw_bytes), 0),
                func.coalesce(func.sum(ContentBlob.stored_bytes), 0),
            )
        ).one()
        raw, stored = int(raw), int(stored)
        return {
            "files": len(files),
            "onDiskMB": round(sum(p.stat().st_size for p in files) / 1e6, 2),
            "originalMB": round(raw / 1e6, 2),
            "compression": round(raw / stored, 2) if stored else None,
        }

    report: dict = {
        "label": "Generated measurement site: synthetic test data, not a real website.",
        "machine": {"cpus": os.cpu_count(), "python": sys.version.split()[0]},
        "memoryAtStartMB": round((started_memory or 0) / 1e6, 1),
        "memoryAfterImportsMB": round((imported_memory or 0) / 1e6, 1),
    }
    report["run1Full"] = crawl({"maxPages": settings.crawl_max_pages_limit, "delayMs": 0, "maxDepth": 10})
    report["afterRun1"] = {"database": database(), "storage": storage()}
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    httpx.get(f"http://127.0.0.1:{port}/__version/2", headers={"Host": HOST})
    report["run2Repeat"] = crawl({"maxPages": settings.crawl_max_pages_limit, "delayMs": 0, "maxDepth": 10})
    report["afterRun2"] = {"database": database(), "storage": storage()}
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    # The API, on the two full crawls.
    first, second = report["run1Full"]["crawlId"], report["run2Repeat"]["crawlId"]

    def time_get(path, **params) -> tuple[float, dict | bytes]:
        start = time.perf_counter()
        response = client.get(path, headers=headers, params=params or None)
        elapsed = time.perf_counter() - start
        assert response.status_code == 200, (path, response.status_code, response.text[:200])
        is_json = response.headers["content-type"].startswith("application/json")
        return elapsed, response.json() if is_json else response.content

    walk, cursor, ids = [], None, []
    while True:
        elapsed, body = time_get(
            f"{api}/crawls/{second}/pages", limit=200, **({"cursor": cursor} if cursor else {})
        )
        walk.append(elapsed)
        ids += [item["id"] for item in body["items"]]
        cursor = body["nextCursor"]
        if cursor is None:
            break
    details = [time_get(f"{api}/crawls/{second}/pages/{i}")[0] for i in ids[::50]]
    downloads, downloaded = [], 0
    for i in ids[::20]:
        elapsed, data = time_get(f"{api}/crawls/{second}/pages/{i}/content")
        downloads.append(elapsed)
        downloaded += len(data)
    results_s, results = time_get(f"{api}/crawls/{second}/results")
    compare_s, comparison = time_get(
        f"{api}/sites/{site.id}/comparisons", limit=200, base=first, target=second
    )
    filter_s, _ = time_get(f"{api}/crawls/{second}/pages", limit=200, issue="missing_description")
    report["api"] = {
        "pageListOf200": stats(walk),
        "pageDetail": stats(details),
        "contentDownload": stats(downloads)
        | {"averageKB": round(downloaded / max(len(downloads), 1) / 1000, 1)},
        "resultsMs": round(1000 * results_s, 1),
        "comparisonMs": round(1000 * compare_s, 1),
        "issueFilterMs": round(1000 * filter_s, 1),
        "comparisonSummary": comparison["summary"],
        "comparisonFields": comparison["fields"],
        "resultsIssues": results["issues"],
        "resultsPages": {k: results["pages"][k] for k in ("stored", "analysed", "notModified", "markdown")},
    }
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    start = time.perf_counter()
    dry = run_cleanup(settings, _factory(), dry_run=True)
    cleanup_s = time.perf_counter() - start
    start = time.perf_counter()
    checked = check_storage(settings, _factory(), verify_content=True)
    check_s = time.perf_counter() - start
    report["maintenance"] = {
        "cleanupDryRunS": round(cleanup_s, 2),
        "cleanupWouldRemoveCrawls": dry.crawls_pages_removed,
        "integrityCheckAllFilesS": round(check_s, 2),
        "integrityProblems": sum(not r.consistent for r in checked),
    }
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    report["run3Defaults"] = crawl({})  # 100 pages, 1 second apart: the defaults
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    report["peakMemoryMB"] = round((peak_rss_bytes() or 0) / 1e6, 1)
    report["crawlRows"] = session.scalar(select(func.count(Crawl.id)))
    session.close()
    empty()
    return report


if __name__ == "__main__":
    main()
