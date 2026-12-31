"""Measures the website worker and the Search worker: each alone, both at once, and both with memory for
only one of them. Synthetic data only; nothing outside this computer is contacted.

    .venv\\Scripts\\python -m tests.support.measure_together --out <file>.json

It empties the test database before each run and last, and starts the API and the workers as programs of
their own, the way services.ps1 does, in a folder under TEMP that it deletes at the end. The work:
- website: one crawl of the generated measurement website without pauses, its checks and its analysis.
- search: an Excel file of 50,000 keywords with three figures each, uploaded, read, checked and
  imported; then a CSV file of 10,000 keywords, whose keywords are grouped.
- together: both, with Search's work begun again until the crawl ends, and a page of a finished report
  or project read every second, as a few people do.
- turns: the same with memory for one worker only (--memory), in turns of --turn-seconds.

For each run the report has the seconds the work took and waited, what each program used, how long the
API took to answer, and a digest of every page, finding, keyword and group. --compare FILE says how many
of those differ from an earlier report's. --backend measures another copy of ZoiQuest, such as an older
version, with the same work.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psutil
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.programs import Program, Programs, python
from app.services import ServiceSettings, programs
from tests.support.factories import make_authorized_site, make_identity
from tests.support.measure import free_port
from tests.support.measurement_site import HOST
from tests.support.search_benchmark import keywords

BACKEND = Path(__file__).resolve().parents[2]
WHO = {"X-ZoiQuest-Test-User": "together@zoiquest.test"}
TABLES = (
    "audit_events, storage_cleanup_runs, ownership_challenges, source_grants, sites, memberships, users, "
    "organizations"
)
GROUPED = (
    "SELECT NOT EXISTS (SELECT FROM search_runs WHERE project_id = :p AND status IN ('queued', 'running'))"
)
CHECKED = (
    "SELECT NOT EXISTS (SELECT FROM search_runs WHERE import_id = :i AND status IN ('queued', 'running'))"
)
# Differ between two runs of the same work: identities and times.
IDENTITIES = {"id", "importId"}
TIMES = {"elapsed_ms", "elapsedMs", "fetchedAt", "response_time"}


# The files ------------------------------------------------------------------------------------------


def excel_file(rows: int) -> bytes:
    """Keywords with three figures each, and eleven columns nothing is taken from, as exports have."""
    from openpyxl import Workbook

    book = Workbook(write_only=True)
    sheet = book.create_sheet("Keywords")
    more = [f"Note {n}" for n in range(1, 12)]
    sheet.append(["Keyword", "Search volume", "Keyword difficulty", "CPC", *more])
    for n in range(rows):
        note = [f"generated {n % 97}-{column}" for column in range(11)]
        sheet.append([f"generated keyword {n}", n % 5000, n % 100, round(n % 700 / 100, 2), *note])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def csv_file(texts: list[str]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Keyword", "Search volume"])
    writer.writerows([[t, n % 900] for n, t in enumerate(texts)])
    return out.getvalue().encode()


# A copy of ZoiQuest that runs here --------------------------------------------------------------------


class Running:
    """Its programs, its API and its database."""

    def __init__(self, backend: Path, url: str, folder: Path, site_port: int, **values) -> None:
        self.backend, self.url, self.folder = backend, url, folder
        self.site = f"http://{HOST}:{site_port}"
        port = free_port()
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=WHO, timeout=120)
        env = {
            "ZQ_ENVIRONMENT": "test",
            "ZQ_DATABASE_URL": url,
            "ZQ_LOCAL_DIRECTORY": str(folder),
            "ZQ_CONTENT_ROOT": str(folder / "content"),
            "ZQ_LOCAL_TEST_SITES": json.dumps({HOST: site_port}),
            "ZQ_CRAWL_MIN_DELAY_MS": "0",
            "ZQ_CRAWL_MAX_PAGES_LIMIT": "1100",
            "ZQ_VERIFY_ENABLED": "false",  # the generated pages link to other websites
            "ZQ_STORAGE_CLEANUP_INTERVAL_HOURS": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        } | {name: str(value) for name, value in values.items() if value is not None}
        self.env = env
        self.programs = Programs(folder / "run", self._programs(port), say=lambda line: None)
        self.engine = create_engine(url)

    def _programs(self, port: int) -> list[Program]:
        if (self.backend / "app" / "services.py").exists():
            ports = ServiceSettings(api_port=port)
            found = programs(Settings(local_directory=self.folder), ports, "node")[:3]  # not the console
        else:  # an older version, from before the start command and the Search worker
            exe, env = python()
            api = [exe, "-m", "uvicorn", "app.main:app", "--port", str(port)]
            address = f"http://127.0.0.1:{port}"
            found = [
                Program("api", "API", api, "", env, address, "/health/ready", stops_itself=False),
                Program("worker", "Worker", [exe, "-m", "app.worker"], "", env, stops_itself=False),
            ]
        return [replace(p, folder=str(self.backend), env=p.env | self.env) for p in found]

    def migrate(self) -> None:
        env = os.environ | self.env
        command = [sys.executable, "-m", "alembic", "upgrade", "head"]
        subprocess.run(command, cwd=self.backend, env=env, check=True, capture_output=True)  # noqa: S603

    def empty(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))

    def start(self) -> None:
        (self.folder / "temp").mkdir(parents=True, exist_ok=True)
        if not self.programs.start():
            raise SystemExit(f"Not every program started; see {self.programs.folder}")

    def processes(self) -> dict[str, psutil.Process]:
        return {row.name: psutil.Process(row.pid) for row in self.programs.status() if row.pid}

    # Its database and its API

    def organization(self) -> tuple[uuid.UUID, uuid.UUID]:
        """A new organization with the generated website, authorized."""
        with Session(self.engine) as session:
            user = session.scalar(text("SELECT id FROM users"))
            if user is None:
                person, org = make_identity(session, WHO["X-ZoiQuest-Test-User"], "Measured (test data)")
            else:
                from app.models import Membership, Organization, User

                person, org = session.get(User, user), Organization(name=f"Measured {uuid.uuid4().hex[:6]}")
                session.add(org)
                session.flush()
                session.add(Membership(organization_id=org.id, user_id=person.id, role="admin"))
                session.commit()
            return org.id, make_authorized_site(session, org, person, self.site).id

    def one(self, sql: str, **values):
        with self.engine.connect() as connection:
            return connection.execute(text(sql), values).one()

    def call(self, method: str, path: str, **more) -> dict:
        answer = self.http.request(method, path, **more)
        if answer.status_code >= 300:
            raise SystemExit(f"{method} {path}: {answer.status_code} {answer.text[:300]}")
        return answer.json()

    def until(self, sql: str, **values) -> None:
        """Waits until the query answers yes. It asks the database: asking the API again and again would
        take part of the processor time that is measured."""
        while not self.one(sql, **values)[0]:
            time.sleep(0.2)

    # The work

    def crawl(self, pages: int, org=None) -> dict:
        org, site = org or self.organization()
        asked = datetime.now(UTC)
        path = f"/v1/orgs/{org}/sites/{site}/crawls"
        crawl = self.call("POST", path, json={"maxPages": pages, "delayMs": 0})["id"]
        state = (
            "SELECT c.status, c.started_at, c.finished_at, a.status AS analysis FROM crawls c "
            "LEFT JOIN crawl_analyses a ON a.crawl_id = c.id WHERE c.id = :c"
        )
        while (row := self.one(state, c=crawl)).analysis not in ("completed", "failed"):
            if row.status in ("failed", "cancelled", "paused"):
                raise SystemExit(f"The crawl ended as {row.status}; see {self.programs.folder}")
            time.sleep(0.2)
        ended = datetime.now(UTC)
        return {
            "organization": str(org),
            "crawl": crawl,
            "secondsToStart": round((row.started_at - asked).total_seconds(), 2),
            "seconds": round((ended - row.started_at).total_seconds(), 2),
            "crawling": round((row.finished_at - row.started_at).total_seconds(), 2),
            "results": self.website_results(crawl),
        }

    def search(self, excel: bytes, table: bytes, org=None) -> dict:
        org, _ = org or self.organization()
        began = time.monotonic()
        times: dict[str, float] = {}
        first = self._import(org, "book.xlsx", excel, times)
        second = self._import(org, "words.csv", table, {})
        times["csvImported"] = round(time.monotonic() - began, 2)
        runs = f"/v1/orgs/{org}/search/projects/{second}/clustering/runs"
        self.call("POST", runs, json={})
        self.until(GROUPED, p=second)
        times["grouped"] = round(time.monotonic() - began, 2)
        started = self.one(
            "SELECT min(started_at - created_at) AS wait FROM search_runs WHERE organization_id = :o", o=org
        )
        return {
            "organization": str(org),
            "projects": [first, second],
            "secondsToStart": round(started.wait.total_seconds(), 2),
            "seconds": times["grouped"],
            "steps": times,
            "results": self.search_results(first, "book ") | self.search_results(second, "words "),
        }

    def _import(self, org, name: str, data: bytes, times: dict[str, float]) -> str:
        """A new project with the file's rows. times gets when each step was done."""
        began = time.monotonic()

        def done(step: str) -> None:
            times[step] = round(time.monotonic() - began, 2)

        body = {"name": f"Measured {name} {uuid.uuid4().hex[:6]}", "language": "en", "country": "GB"}
        project = self.call("POST", f"/v1/orgs/{org}/search/projects", json=body)["id"]
        path = f"/v1/orgs/{org}/search/projects/{project}/imports"
        kind = {"Content-Type": "application/octet-stream", "X-ZoiQuest-File-Name": name}
        found = self.call("POST", path, content=data, headers=kind)
        done("uploaded")
        file = found["id"]
        path += f"/{file}"
        self.until("SELECT status <> 'reading' FROM search_imports WHERE id = :i", i=file)
        found = self.call("GET", path)
        done("read")
        body = {"columnMapping": found["suggestedMapping"]}
        while self.call("POST", f"{path}/validate", json=body).get("checking"):
            self.until(CHECKED, i=file)
        done("checked")
        self.call("POST", f"{path}/commit", json=body)
        self.until("SELECT status <> 'importing' FROM search_imports WHERE id = :i", i=file)
        done("imported")
        found = self.call("GET", path)
        if found["status"] != "committed":
            raise SystemExit(f"The import ended as {found['status']}: {found.get('error')}")
        return project

    # What came of it: a digest for each page, link list, finding, keyword and group

    def _digests(self, out: dict[str, str], prefix: str, sql: str, **values) -> None:
        with self.engine.connect() as connection:
            for row in connection.execute(text(sql), values).mappings():
                out[prefix + str(row["key"])] = _digest(dict(row))

    def website_results(self, crawl: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for prefix, sql in {
            "crawl ": "SELECT 'coverage' AS key, status, end_reason, coverage, coverage_reason, discovered, "
            "completed, skipped, failed FROM crawls WHERE id = :c",
            "address ": "SELECT u.url AS key, u.*, d.url AS found_on FROM crawl_urls u "
            "LEFT JOIN crawl_urls d ON d.id = u.discovered_from_id WHERE u.crawl_id = :c",
            "page ": "SELECT u.url AS key, s.*, h.sha256 AS html, m.sha256 AS markdown FROM page_snapshots s "
            "JOIN crawl_urls u ON u.id = s.crawl_url_id LEFT JOIN content_blobs h ON h.id = s.html_blob_id "
            "LEFT JOIN content_blobs m ON m.id = s.markdown_blob_id WHERE s.crawl_id = :c",
            "links ": "SELECT u.url AS key, count(*) AS n, md5(string_agg(concat_ws('|', l.position, t.url, "
            "l.kind, l.element, l.text, l.nofollow, l.rel, l.rendered), ' ' ORDER BY l.position, l.id)) "
            "AS all FROM page_links l JOIN page_snapshots s ON s.id = l.snapshot_id "
            "JOIN crawl_urls u ON u.id = s.crawl_url_id JOIN site_urls t ON t.id = l.target_url_id "
            "WHERE s.crawl_id = :c GROUP BY u.url",
            "images ": "SELECT u.url AS key, count(*) AS n, md5(string_agg(concat_ws('|', i.position, t.url, "
            "i.alt, i.has_size, i.srcset, i.loading), ' ' ORDER BY i.position)) AS all "
            "FROM page_images i JOIN page_snapshots s ON s.id = i.snapshot_id "
            "JOIN crawl_urls u ON u.id = s.crawl_url_id LEFT JOIN site_urls t ON t.id = i.src_url_id "
            "WHERE s.crawl_id = :c GROUP BY u.url",
            "rendered ": "SELECT url AS key, reason, status, comparison, needs_javascript, navigated_to, "
            "robots_blocked, robots_blocked_total FROM page_renders WHERE crawl_id = :c",
            "rule ": "SELECT r.rule_id AS key, r.* FROM technical_rule_results r "
            "JOIN technical_check_runs c ON c.id = r.run_id WHERE c.crawl_id = :c",
            "finding ": "SELECT fingerprint AS key, rule_id AS rule, severity, kind, subject, url, evidence, "
            "change FROM technical_findings WHERE crawl_id = :c",
        }.items():
            self._digests(out, prefix, sql, c=crawl)
        analysis = self.one("SELECT status, data FROM crawl_analyses WHERE crawl_id = :c", c=crawl)
        return out | {f"analysis {part}": _digest(value) for part, value in (analysis.data or {}).items()}

    def search_results(self, project: str, prefix: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for kind, sql in {
            "import": "SELECT file_name AS key, status, row_count, header, suggested_mapping, result, "
            "invalid_rows FROM search_imports WHERE project_id = :p",
            "keyword ": "SELECT k.normalized AS key, k.*, (SELECT md5(string_agg(concat_ws('|', metric, "
            "value_low, value_high, value_text, unit, source_kind, source_label, source_row, observed_on), "
            "' ' ORDER BY metric, source_row)) FROM search_metric_observations o WHERE o.keyword_id = k.id) "
            "AS figures FROM search_keywords k WHERE k.project_id = :p",
            "group ": "SELECT l.normalized AS key, c.name, c.name_origin, c.size, t.name AS topic, "
            "(SELECT md5(string_agg(concat_ws('|', k.normalized, m.similarity, m.assigned), ' ' "
            "ORDER BY k.normalized)) FROM search_cluster_members m JOIN search_keywords k "
            "ON k.id = m.keyword_id WHERE m.cluster_id = c.id) AS members FROM search_clusters c "
            "LEFT JOIN search_keywords l ON l.id = c.lead_keyword_id "
            "LEFT JOIN search_topics t ON t.id = c.topic_id WHERE c.project_id = :p",
        }.items():
            self._digests(out, prefix + kind, sql, p=project)
        return out


def _plain(value):
    """Without what differs between two runs of the same work."""
    if isinstance(value, dict):
        return {
            str(k): _plain(v)
            for k, v in value.items()
            if k not in TIMES and k not in IDENTITIES and not str(k).endswith(("_at", "_by", "_id"))
        }
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(_plain(value), sort_keys=True, default=str).encode()).hexdigest()[:16]


# What the programs use, and how long pages take ---------------------------------------------------------


class Meter(threading.Thread):
    """Looks at every program once a second, with the browser it may have started."""

    def __init__(self, processes: dict[str, psutil.Process]) -> None:
        super().__init__(daemon=True)
        self.processes = processes
        self.began = {name: sum(p.cpu_times()[:2]) for name, p in processes.items()}
        self.used = dict(self.began)
        self.held: dict[str, list[float]] = defaultdict(list)
        self.browser: dict[str, list[float]] = defaultdict(list)
        self.free: list[float] = []
        self.over = threading.Event()
        self.start()

    def run(self) -> None:
        while not self.over.wait(1):
            self.look()

    def look(self) -> None:
        self.free.append(psutil.virtual_memory().available / 1e6)
        for name, process in self.processes.items():
            try:
                self.held[name].append(process.memory_info().rss / 1e6)
                self.used[name] = sum(process.cpu_times()[:2])
                children = process.children(recursive=True) if "worker" in name else []
                if children:
                    self.browser[name].append(sum(c.memory_info().rss for c in children) / 1e6)
            except psutil.Error:
                continue  # it has just ended

    def stop(self) -> dict:
        self.over.set()
        self.join()
        out = {
            name: {
                "peakMB": round(max(held)),
                "medianMB": round(statistics.median(held)),
                "processorSeconds": round(self.used[name] - self.began[name], 1),
            }
            | ({"browserPeakMB": round(max(self.browser[name]))} if self.browser[name] else {})
            for name, held in self.held.items()
        }
        return out | {"leastFreeMB": round(min(self.free, default=0))}


class Reader:
    """Reads pages of a finished report and project, as people do."""

    def __init__(self, zoiquest: Running, org, crawl: str, project: str) -> None:
        own, search = f"/v1/orgs/{org}", f"/v1/orgs/{org}/search/projects/{project}"
        self.zoiquest = zoiquest
        self.paths = [
            f"{own}/website/overview",
            f"{own}/crawls/{crawl}",
            f"{own}/crawls/{crawl}/checks",
            f"{own}/crawls/{crawl}/checks/findings",
            f"{own}/crawls/{crawl}/recommendations",
            f"{search}/overview",
            f"{search}/keywords",
            f"{search}/imports",
        ]

    def read(self, more: Callable[[], bool], pause: float = 0.1) -> dict[str, float]:
        """Every page again and again while more() is true, with a pause after each. The median
        milliseconds of each."""
        took: dict[str, list[float]] = defaultdict(list)
        while more():
            for path in self.paths:
                began = time.perf_counter()
                self.zoiquest.call("GET", path)
                took[path.split("/", 4)[4]].append((time.perf_counter() - began) * 1000)
                time.sleep(pause)
        return {path: round(statistics.median(values), 1) for path, values in took.items()}


# The runs ---------------------------------------------------------------------------------------------


def together(zoiquest: Running, pages: int, excel: bytes, table: bytes, small: bytes) -> dict:
    org = zoiquest.organization()
    crawl = zoiquest.crawl(20, org)["crawl"]
    project = zoiquest._import(org[0], "small.csv", small, {})
    reader = Reader(zoiquest, org[0], crawl, project)
    rounds = iter(range(6))
    usual = reader.read(lambda: next(rounds, None) is not None)

    out: dict = {"search": [], "pagesUsually": usual}
    website, searches = zoiquest.organization(), [zoiquest.organization() for _ in range(8)]
    problems: list[BaseException] = []

    def thread(work) -> threading.Thread:
        def run() -> None:
            try:
                work()
            except BaseException as problem:  # noqa: BLE001 - shown by the main thread
                problems.append(problem)

        started = threading.Thread(target=run)
        started.start()
        return started

    def crawling() -> None:
        out["website"] = zoiquest.crawl(pages, website)

    def searching() -> None:
        while "website" not in out and searches and not problems:
            began = time.monotonic()
            out["search"].append(zoiquest.search(excel, table, searches.pop()))
            out["search"][-1]["endedWithTheCrawl"] = "website" in out
            out["search"][-1]["beganAt"] = round(began - start, 1)

    start = time.monotonic()
    meter = Meter(zoiquest.processes())
    work = [thread(crawling), thread(searching)]
    out["pagesMeanwhile"] = reader.read(lambda: "website" not in out and not problems, pause=1)
    out["programs"] = meter.stop()
    for one in work:
        one.join()
    if problems:
        raise problems[0]
    return out


def alone(zoiquest: Running, work) -> dict:
    meter = Meter(zoiquest.processes())
    found = work()
    return found | {"programs": meter.stop()}


def differences(old: dict[str, str], new: dict[str, str]) -> list[str]:
    return sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--do", nargs="+", default=["website", "search", "together", "turns"])
    parser.add_argument("--backend", type=Path, default=BACKEND, help="Another copy's apps/backend")
    parser.add_argument("--database", help="Its empty or test database; its name ends with _test")
    parser.add_argument("--compare", type=Path, help="An earlier report")
    parser.add_argument("--pages", type=int, default=1100, help="Page requests the crawl may make")
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--keywords", type=int, default=10_000)
    parser.add_argument("--memory", type=int, default=500, help="MB for both workers in turns")
    parser.add_argument("--turn-seconds", type=int, default=60)
    parser.add_argument("--site-port", type=int, default=18790)
    args = parser.parse_args()

    settings = dotenv_values(BACKEND / ".env")
    url = args.database or os.environ.get("ZQ_TEST_DATABASE_URL") or settings.get("ZQ_TEST_DATABASE_URL")
    if not (url or "").endswith("_test"):
        sys.exit("The database must be a test database: it is emptied.")
    excel, table, small = b"", csv_file(keywords(args.keywords)), csv_file(keywords(1000, seed=11))
    if set(args.do) != {"website"}:
        kept = args.out.with_name(f"keywords-{args.rows}.xlsx")  # it takes half a minute to write
        if not kept.exists():
            kept.write_bytes(excel_file(args.rows))
        excel = kept.read_bytes()
    site = subprocess.Popen(  # noqa: S603 - this interpreter and module
        [sys.executable, "-m", "tests.support.measurement_site", "--port", str(args.site_port)],
        cwd=BACKEND,
        stdout=subprocess.PIPE,
        text=True,
    )
    site.stdout.readline()  # serving
    report: dict = {"code": str(args.backend), "at": datetime.now(UTC).isoformat(), "runs": {}}
    try:
        for what in args.do:
            folder = Path(tempfile.mkdtemp(prefix="zq-together-", dir=os.environ.get("TEMP")))
            limits = (
                {"ZQ_WORKER_MEMORY_TOTAL_MB": args.memory, "ZQ_WORKER_TURN_SECONDS": args.turn_seconds}
                if what == "turns"
                else {"ZQ_WORKER_MEMORY_TOTAL_MB": 4000}  # enough for both
            )
            zoiquest = Running(args.backend, url, folder, args.site_port, **limits)
            try:
                zoiquest.migrate()
                zoiquest.empty()
                zoiquest.start()
                if what == "website":
                    found = alone(zoiquest, lambda z=zoiquest: z.crawl(args.pages))
                elif what == "search":
                    found = alone(zoiquest, lambda z=zoiquest: z.search(excel, table))
                else:
                    found = together(zoiquest, args.pages, excel, table, small)
                report["runs"][what] = found
            finally:
                zoiquest.programs.stop()
                zoiquest.empty()
                zoiquest.engine.dispose()
                if what in report["runs"]:  # after a failure, its logs stay
                    shutil.rmtree(folder, ignore_errors=True)
            args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
            print(what, json.dumps(_without_results(found)), flush=True)
    finally:
        site.terminate()
        site.wait(10)
    if args.compare:
        compare(json.loads(args.compare.read_text(encoding="utf-8")), report)


def _without_results(value):
    if isinstance(value, dict):
        return {k: _without_results(v) for k, v in value.items() if k != "results"}
    return [_without_results(v) for v in value] if isinstance(value, list) else value


def compare(old: dict, new: dict) -> None:
    """Every run's results against the older report's results of the same part, done alone."""
    for part in ("website", "search"):
        if (known := old["runs"].get(part)) is None:
            continue
        for what, run in new["runs"].items():
            found = [run] if what == part else run.get(part) or []
            for n, one in enumerate(found if isinstance(found, list) else [found], 1):
                if "results" not in one:
                    continue
                different = differences(known["results"], one["results"])
                print(f"{part} ({what} {n}): {len(one['results'])} results, {len(different)} different")
                for key in different[:10]:
                    print("   ", key)


if __name__ == "__main__":
    main()
