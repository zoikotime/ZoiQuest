"""Measures and validates the technical checks on the generated 1,000-page measurement site.
Synthetic test data only; nothing outside this computer is contacted.

    .venv\\Scripts\\python -m tests.support.measure_checks --out D:\\Temp\\zoiquest\\checks.json

It uses the zoiquest_test database (emptied first and last, as the tests do) and a temporary
content folder under TEMP, deleted at the end. The site runs in its own process. Three full crawls
without delay, at site versions 1, 2 and 3 (about 10% of the product pages change at each step);
the worker checks each crawl after it.

Accuracy: for the rules below, the findings expected on every address are worked out from the
generated HTML itself (independently of the extractor and the rules) and compared exactly with
the findings stored: anything reported but not expected is a false positive, anything expected but
not reported is missed. The same expectations give the new and resolved findings expected between
versions, compared with the stored comparison and with the one worked out when read against the
pinned first crawl.

Then the API is timed, the storage used is measured, and retention is applied to one crawl to show
what stays readable.
"""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

from tests.support.measure import free_port

BACKEND = Path(__file__).resolve().parents[2]
HOST = "measure.zoiquest.test"
PAGE_RULES = (
    "http.server_error",
    "http.client_error",
    "http.large_html",
    "links.broken_internal",
    "links.to_redirect",
    "index.robots_blocked_linked",
    "page.javascript_likely",
    "meta.description_missing",
    "meta.social_missing",
    "canonical.missing",
    "images.alt_missing",
    "images.missing_size",
)
SITE_RULES = ("index.site_http", "sitemap.not_in_robots")


def expected(origin: str, version: int) -> dict[str, set[str]]:
    """The addresses each validated rule should report, from the generated HTML alone."""
    from tests.support import measurement_site as gen

    found: dict[str, set[str]] = {rule: set() for rule in PAGE_RULES}
    paths = (
        ["/"]
        + [f"/category/{c}" for c in range(gen.CATEGORIES)]
        + [f"/product/{n}" for n in range(gen.PRODUCTS)]
    )
    for path in paths:
        status, body, _headers = gen.page(path, origin, version)
        html = body.decode()
        url = origin + path
        shell = '<div id="root"></div>' in html
        if shell:
            found["page.javascript_likely"].add(url)
        if len(body) > 2_000_000:
            found["http.large_html"].add(url)
        if not shell:
            if 'name="description"' not in html:
                found["meta.description_missing"].add(url)
            if 'rel="canonical"' not in html:
                found["canonical.missing"].add(url)
            if 'property="og:image"' not in html:
                found["meta.social_missing"].add(url)
        images = re.findall(r"<img [^>]*>", html)
        if any(" alt=" not in tag for tag in images):
            found["images.alt_missing"].add(url)
        if any(not (" width=" in tag and " height=" in tag) for tag in images):
            found["images.missing_size"].add(url)
    for c in range(10):
        found["http.client_error"].add(f"{origin}/missing/{c}")
        found["links.broken_internal"].add(f"{origin}/missing/{c}")
    for c in range(2):
        found["http.server_error"].add(f"{origin}/error/{c}")
        found["links.broken_internal"].add(f"{origin}/error/{c}")
    for c in range(5):
        found["links.to_redirect"].add(f"{origin}/moved/{c}")
    for c in range(3):
        found["index.robots_blocked_linked"].add(f"{origin}/private/{c}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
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
    content_root = Path(tempfile.mkdtemp(prefix="zq-checks-content-", dir=os.environ.get("TEMP")))
    shutil.rmtree(content_root)  # the store creates it with its marker file
    os.environ.update(
        {
            "ZQ_ENVIRONMENT": "test",
            "ZQ_DATABASE_URL": test_db,
            "ZQ_CONTENT_ROOT": str(content_root),
            "ZQ_LOCAL_TEST_SITES": json.dumps({HOST: port}),
            "ZQ_CRAWL_MIN_DELAY_MS": "0",
            "ZQ_CRAWL_MAX_PAGES_LIMIT": "1100",
        }
    )
    out = Path(args.out)
    try:
        report = measure(port, out)
    finally:
        site_process.terminate()
        site_process.wait(10)
        shutil.rmtree(content_root, ignore_errors=True)
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))


def measure(port: int, out: Path) -> dict:  # noqa: C901, PLR0915
    import httpx
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import select, text

    import app.checks.changes as changes_module
    import app.checks.runs as runs_module
    import app.worker as worker_module
    from app.core.config import get_settings
    from app.core.memory import peak_rss_bytes, rss_bytes
    from app.crawling.runner import CrawlRunner
    from app.db.session import _factory, get_engine
    from app.fetching.fetcher import SafeFetcher
    from app.main import create_app
    from app.models import Crawl, TechnicalFinding, TechnicalFindingResolution
    from app.storage import retention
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
    origin = f"http://{HOST}:{port}"
    site = make_authorized_site(session, org, user, origin)
    client = TestClient(create_app())
    headers = {"X-ZoiQuest-Test-User": "measure@zoiquest.test"}
    api = f"/v1/orgs/{org.id}"

    timings: dict[str, list[float]] = {}

    def timed(name, function):
        def wrapper(*a, **k):
            start = time.perf_counter()
            try:
                return function(*a, **k)
            finally:
                timings.setdefault(name, []).append(time.perf_counter() - start)

        return wrapper

    runs_module.load = timed("checks.load", runs_module.load)
    runs_module.evaluate = timed("checks.evaluate", runs_module.evaluate)
    runs_module.load_previous = timed("checks.previousCrawlCheckedAgain", runs_module.load_previous)
    runs_module.compare = timed("checks.compare", runs_module.compare)
    runs_module._store = timed("checks.store", runs_module._store)
    changes_module.evaluate = timed("checks.previousEvaluate", changes_module.evaluate)

    class Sampler:
        def __init__(self) -> None:
            self.peak, self.running = 0, True
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

        def run(self) -> None:
            while self.running:
                self.peak = max(self.peak, rss_bytes() or 0)
                time.sleep(0.1)

        def stop(self) -> float:
            self.running = False
            self.thread.join()
            return round(self.peak / 1e6, 1)

    check_memory: list[float] = []
    original_check = worker_module.check

    def sampled_check(runner, crawl_id, *args, **kwargs):
        sampler = Sampler()
        start = time.perf_counter()
        try:
            return original_check(runner, crawl_id, *args, **kwargs)
        finally:
            timings.setdefault("checks.total", []).append(time.perf_counter() - start)
            check_memory.append(sampler.stop())

    worker_module.check = sampled_check

    def ms(values: list[float]) -> dict:
        if not values:
            return {"count": 0}
        ordered = sorted(values)
        return {
            "count": len(values),
            "meanMs": round(1000 * statistics.mean(values), 1),
            "p50Ms": round(1000 * ordered[len(ordered) // 2], 1),
            "p95Ms": round(1000 * ordered[min(int(len(ordered) * 0.95), len(ordered) - 1)], 1),
            "maxMs": round(1000 * ordered[-1], 1),
        }

    def crawl(version: int) -> dict:
        httpx.get(f"http://127.0.0.1:{port}/__version/{version}", headers={"Host": HOST})
        timings.clear()
        check_memory.clear()
        response = client.post(
            f"{api}/sites/{site.id}/crawls",
            json={"maxPages": 1100, "delayMs": 0, "maxDepth": 10},
            headers=headers,
        )
        assert response.status_code == 202, response.text
        crawl_id = response.json()["id"]
        runner = CrawlRunner(settings, SafeFetcher(settings), _factory(), "measure-worker")
        sampler = Sampler()
        wall = time.perf_counter()
        run_once(runner)
        wall = time.perf_counter() - wall
        peak = sampler.stop()
        body = client.get(f"{api}/crawls/{crawl_id}", headers=headers).json()
        checks = client.get(f"{api}/crawls/{crawl_id}/checks", headers=headers).json()
        return {
            "crawlId": crawl_id,
            "version": version,
            "status": body["status"],
            "coverage": body["coverage"],
            "pagesRequested": body["progress"]["pagesRequested"],
            "pagesStored": body["progress"]["pagesStored"],
            "crawlAndChecksS": round(wall, 1),
            "checksS": round(sum(timings.get("checks.total", [0])), 2),
            "checkStagesMs": {
                k: round(1000 * sum(v), 1) for k, v in timings.items() if k.startswith("checks.")
            },
            "peakMemoryMB": peak,
            "peakMemoryDuringChecksMB": check_memory[0] if check_memory else None,
            "checksState": checks["state"],
            "rulesByState": checks["run"]["summary"]["rules"],
            "findingsTotal": checks["run"]["summary"]["findingsTotal"],
            "compared": checks["run"]["compared"],
        }

    def findings_of(crawl_id: str) -> list[TechnicalFinding]:
        session.expire_all()
        return list(
            session.scalars(
                select(TechnicalFinding)
                .where(TechnicalFinding.crawl_id == crawl_id)
                .order_by(TechnicalFinding.id)
            )
        )

    def accuracy(crawl_id: str, version: int) -> dict:
        want = expected(origin, version)
        rows = findings_of(crawl_id)
        got: dict[str, set[str]] = {}
        for f in rows:
            got.setdefault(f.rule_id, set()).add(f.url)
        per_rule = {}
        for rule in PAGE_RULES:
            reported, wanted = got.get(rule, set()), want[rule]
            per_rule[rule] = {
                "expected": len(wanted),
                "reported": len(reported),
                "falsePositives": sorted(reported - wanted)[:5],
                "falsePositiveCount": len(reported - wanted),
                "missed": sorted(wanted - reported)[:5],
                "missedCount": len(wanted - reported),
            }
        site_level = {rule: rule in got for rule in SITE_RULES}
        other = {
            rule: len(urls)
            for rule, urls in sorted(got.items())
            if rule not in PAGE_RULES and rule not in SITE_RULES
        }
        return {
            "validatedRules": per_rule,
            "siteFindingsReported": site_level,
            "otherRulesWithFindings": other,
        }

    def change_accuracy(crawl_id: str, before: int, after: int) -> dict:
        """Stored new and resolved findings against those expected between two site versions."""
        a, b = expected(origin, before), expected(origin, after)
        rows = findings_of(crawl_id)
        session.expire_all()
        gone = list(
            session.scalars(
                select(TechnicalFindingResolution).where(TechnicalFindingResolution.crawl_id == crawl_id)
            )
        )
        result = {}
        for rule in PAGE_RULES:
            want_new, want_resolved = b[rule] - a[rule], a[rule] - b[rule]
            got_new = {f.url for f in rows if f.rule_id == rule and f.change == "new"}
            got_resolved = {r.url for r in gone if r.rule_id == rule and r.state == "resolved"}
            result[rule] = {
                "expectedNew": len(want_new),
                "storedNew": len(got_new),
                "newMatches": got_new == want_new,
                "expectedResolved": len(want_resolved),
                "storedResolved": len(got_resolved),
                "resolvedMatches": got_resolved == want_resolved,
            }
        states = {}
        for r in gone:
            states[(r.state, r.reason)] = states.get((r.state, r.reason), 0) + 1
        changes = {}
        for f in rows:
            changes[f.change] = changes.get(f.change, 0) + 1
        changed = [f for f in rows if f.change == "changed"]
        return {
            "byRule": result,
            "allMatch": all(v["newMatches"] and v["resolvedMatches"] for v in result.values()),
            "findingsByChange": changes,
            "goneByStateAndReason": {f"{s}/{r}": n for (s, r), n in states.items()},
            "changedSample": [
                (f.rule_id, f.url, sorted((f.change_detail or {}).keys())) for f in changed[:5]
            ],
        }

    def database() -> dict:
        names = (
            "technical_check_runs",
            "technical_rule_results",
            "technical_findings",
            "technical_finding_resolutions",
        )
        result = {}
        with get_engine().connect() as conn:
            for name in names:
                rows = conn.execute(text(f"SELECT count(*) FROM {name}")).scalar()  # noqa: S608 - fixed names
                size = conn.execute(
                    text("SELECT pg_total_relation_size(CAST(:t AS regclass))"), {"t": name}
                ).scalar()
                result[name] = {"rows": rows, "MB": round(size / 1e6, 2)}
            result["evidenceBytesAverage"] = round(
                conn.execute(text("SELECT avg(pg_column_size(evidence)) FROM technical_findings")).scalar()
                or 0
            )
            result["databaseMB"] = round(
                conn.execute(text("SELECT pg_database_size(current_database())")).scalar() / 1e6, 1
            )
        return result

    report: dict = {
        "label": "Generated measurement site: synthetic test data, not a real website.",
        "machine": {"cpus": os.cpu_count(), "python": sys.version.split()[0]},
    }
    runs = [crawl(1)]
    report["crawls"] = runs
    report["accuracyV1"] = accuracy(runs[0]["crawlId"], 1)
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    runs.append(crawl(2))
    report["accuracyV2"] = accuracy(runs[1]["crawlId"], 2)
    report["changesV1toV2Stored"] = change_accuracy(runs[1]["crawlId"], 1, 2)
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    runs.append(crawl(3))
    report["accuracyV3"] = accuracy(runs[2]["crawlId"], 3)
    report["changesV2toV3Stored"] = change_accuracy(runs[2]["crawlId"], 2, 3)
    report["database"] = database()
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    # The API.
    first, second, third = (r["crawlId"] for r in runs)
    assert client.post(f"{api}/crawls/{first}/pin", headers=headers).status_code == 200

    def time_get(path, **params):
        start = time.perf_counter()
        response = client.get(path, headers=headers, params=params or None)
        elapsed = time.perf_counter() - start
        assert response.status_code == 200, (path, response.status_code, response.text[:300])
        return elapsed, response.json(), len(response.content)

    api_report: dict = {}
    elapsed, _, size = time_get(f"{api}/crawls/{third}/checks")
    api_report["checksOverview"] = {"ms": round(1000 * elapsed, 1), "KB": round(size / 1000, 1)}
    walk_times, ids, cursor, sizes = [], [], None, []
    while True:
        elapsed, body, size = time_get(
            f"{api}/crawls/{third}/checks/findings", limit=200, **({"cursor": cursor} if cursor else {})
        )
        walk_times.append(elapsed)
        sizes.append(size)
        ids += [i["id"] for i in body["items"]]
        cursor = body["nextCursor"]
        if cursor is None:
            break
    api_report["findingsListOf200"] = ms(walk_times) | {
        "pages": len(walk_times),
        "averageKB": round(statistics.mean(sizes) / 1000, 1),
    }
    details = [time_get(f"{api}/crawls/{third}/checks/findings/{i}") for i in ids[:: max(len(ids) // 40, 1)]]
    api_report["findingDetail"] = ms([d[0] for d in details]) | {
        "maxKB": round(max(d[2] for d in details) / 1000, 1)
    }
    filtered = time_get(
        f"{api}/crawls/{third}/checks/findings", limit=200, rule="images.alt_missing", change="new"
    )
    api_report["findingsFilteredMs"] = round(1000 * filtered[0], 1)
    elapsed, body, size = time_get(f"{api}/crawls/{third}/checks/resolutions", limit=200)
    api_report["resolutionsListMs"] = round(1000 * elapsed, 1)
    page_ids = list(
        session.execute(
            text("SELECT id FROM page_snapshots WHERE crawl_id = :c ORDER BY id"), {"c": third}
        ).scalars()
    )
    page_times = [time_get(f"{api}/crawls/{third}/pages/{p}/findings")[0] for p in page_ids[::50]]
    api_report["pageFindings"] = ms(page_times)
    elapsed, _, _ = time_get(f"{api}/checks/rules")
    api_report["ruleCatalogueMs"] = round(1000 * elapsed, 1)
    stored = time_get(f"{api}/sites/{site.id}/checks/changes", base=second, target=third, limit=200)
    api_report["changesStoredMs"] = round(1000 * stored[0], 1)
    computed_times = []
    computed = {}
    for change in ("new", "persisting", "changed", "gone"):
        elapsed, body, _ = time_get(f"{api}/sites/{site.id}/checks/changes", change=change, limit=200)
        computed_times.append(elapsed)
        computed = body
    api_report["changesComputedAgainstPinned"] = ms(computed_times) | {
        "baseChosen": computed["baseChosen"],
        "method": computed["method"],
        "counts": computed["counts"],
    }
    # Structure, worked out from stored links when first read, then kept for the crawl.
    elapsed, body, size = time_get(f"{api}/crawls/{third}/structure")
    api_report["structureFirstRead"] = {"ms": round(1000 * elapsed, 1), "KB": round(size / 1000, 1)}
    api_report["structureSummary"] = {
        "certain": body["certain"],
        "pagesRead": body["pagesRead"],
        "maxDepth": body["depth"]["max"],
        "deeperThanLimit": body["depth"]["deeperThanLimit"],
    }
    again = [time_get(f"{api}/crawls/{third}/structure")[0] for _ in range(5)]
    api_report["structureCached"] = ms(again)
    lists = [
        time_get(f"{api}/crawls/{third}/structure/pages", limit=200, sort=sort)
        for sort in ("depth", "inbound", "url", "outbound")
    ]
    api_report["structurePagesOf200"] = ms([x[0] for x in lists]) | {
        "maxKB": round(max(x[2] for x in lists) / 1000, 1)
    }
    node_times = [time_get(f"{api}/crawls/{third}/structure/pages/{p}")[0] for p in page_ids[::100]]
    api_report["structurePage"] = ms(node_times)
    inbound_times = [
        time_get(f"{api}/crawls/{third}/structure/pages/{p}/inbound", limit=50)[0] for p in page_ids[::100]
    ]
    api_report["inboundLinksOf50"] = ms(inbound_times)
    elapsed, body, _ = time_get(f"{api}/crawls/{third}/checks/score")
    api_report["score"] = {"ms": round(1000 * elapsed, 1), "state": body["state"], "value": body["value"]}
    elapsed, body, size = time_get(f"{api}/crawls/{third}/recommendations")
    api_report["recommendations"] = {
        "ms": round(1000 * elapsed, 1),
        "KB": round(size / 1000, 1),
        "total": body["total"],
    }
    elapsed, _, size = time_get(f"{api}/website/overview")
    api_report["websiteOverview"] = {"ms": round(1000 * elapsed, 1), "KB": round(size / 1000, 1)}
    report["api"] = api_report

    # The comparison worked out when read (pinned first crawl to the third) against expectations.
    a, b = expected(origin, 1), expected(origin, 3)
    new_items, gone_items = [], []
    for change, bucket in (("new", new_items), ("gone", gone_items)):
        cursor = None
        while True:
            _, body, _ = time_get(
                f"{api}/sites/{site.id}/checks/changes",
                change=change,
                limit=200,
                **({"cursor": cursor} if cursor else {}),
            )
            bucket += body["items"]
            cursor = body["nextCursor"]
            if cursor is None:
                break
    computed_check = {}
    for rule in PAGE_RULES:
        got_new = {i["url"] for i in new_items if i["ruleId"] == rule}
        got_resolved = {i["url"] for i in gone_items if i["ruleId"] == rule and i["state"] == "resolved"}
        computed_check[rule] = {
            "newMatches": got_new == b[rule] - a[rule],
            "resolvedMatches": got_resolved == a[rule] - b[rule],
            "expectedNew": len(b[rule] - a[rule]),
            "expectedResolved": len(a[rule] - b[rule]),
        }
    report["changesV1toV3ComputedPinned"] = {
        "byRule": computed_check,
        "allMatch": all(v["newMatches"] and v["resolvedMatches"] for v in computed_check.values()),
        "goneStates": sorted({(i["state"], i["reason"]) for i in gone_items}),
    }
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    # Retention removes the latest crawl's pages: its findings stay readable, its pages do not, and
    # the comparison worked out against the pinned crawl can no longer judge gone findings.
    removed = retention.remove_pages(
        session,
        retention.PagesToRemove(session.get(Crawl, third).id, org.id, "owned", "beyond_kept"),
        datetime.now(UTC),
    )
    gone_after = client.get(
        f"{api}/sites/{site.id}/checks/changes", headers=headers, params={"change": "gone", "limit": 200}
    ).json()
    after = {
        "pagesRemoved": removed is not None,
        "findingsStillListed": client.get(
            f"{api}/crawls/{third}/checks/findings", headers=headers, params={"limit": 1}
        ).json()["total"],
        "pageFindingsStatus": client.get(
            f"{api}/crawls/{third}/pages/{page_ids[0]}/findings", headers=headers
        ).status_code,
        "pinnedComparisonMethod": gone_after["method"],
        "pinnedComparisonGoneStates": sorted({(i["state"], i["reason"]) for i in gone_after["items"]}),
    }
    report["retention"] = after
    report["peakMemoryMB"] = round((peak_rss_bytes() or 0) / 1e6, 1)
    session.close()
    empty()
    return report


if __name__ == "__main__":
    main()
