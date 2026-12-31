"""ZoiQuest's programs on this computer: the API, the website worker, the Search worker and the console.

From apps/backend:

    scripts\\services.ps1 start  [names]   starts what is not running yet and waits until it is ready
    scripts\\services.ps1 stop   [names]   asks each program to end; unfinished jobs are handed back
    scripts\\services.ps1 status           what runs, and what the workers do

Without names, all of them: api, website-worker, search-worker and console. The database is started
when it is on this computer and does not answer. It is never stopped: other programs may use it. The
programs, their logs and the watcher that starts a crashed one again are app.core.programs' work; the
logs are in the run folder (<ZQ_LOCAL_DIRECTORY>\\run).

On a server, the server's own service manager runs the same four commands instead.
"""

import argparse
import shutil
import subprocess
import sys
import time

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.background import stop_when_asked
from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.programs import Program, Programs, Refused, Row, python

WEB_DIR = BACKEND_DIR.parent / "web"
NAMES = ("api", "website-worker", "search-worker", "console")


class ServiceSettings(BaseSettings):
    """What only starting needs, read like the other settings."""

    model_config = SettingsConfigDict(
        env_prefix="ZQ_", env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    api_port: int = 8000
    console_port: int = 3000
    # The test identity the console works with until real sign-in exists. Development only.
    dev_identity: str | None = None


def programs(settings: Settings, ports: ServiceSettings, node: str) -> list[Program]:
    exe, env = python()
    folder = settings.local_directory / "temp"  # temporary files too stay off C:
    env = env | {
        "TEMP": str(folder),
        "TMP": str(folder),
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    # One thread for numpy's own library: more only take memory here, and processor time from the others.
    env["OPENBLAS_NUM_THREADS"] = "1"

    def backend(name: str, title: str, module: str, *more: str, **values) -> Program:
        own = {"PGAPPNAME": f"zoiquest-{name}"} | values.pop("env", {})  # as the database shows it
        return Program(name, title, [exe, "-m", module, *more], str(BACKEND_DIR), env | own, **values)

    # The API answers many people at once; a worker does one job at a time and needs few connections.
    pool = {"database_pool_size": 5, "database_max_overflow": 10}
    pool = {f"ZQ_{k.upper()}": str(v) for k, v in pool.items() if k not in settings.model_fields_set}
    api, console = (f"http://127.0.0.1:{port}" for port in (ports.api_port, ports.console_port))
    identity = {"ZQ_DEV_IDENTITY": ports.dev_identity} if ports.dev_identity else {}
    return [
        backend(
            "api",
            "API",
            "app.services",
            "api",
            str(ports.api_port),
            env=pool,
            address=api,
            ready="/health/ready",
        ),
        backend("website-worker", "Website worker", "app.worker"),
        backend("search-worker", "Search worker", "app.search.worker"),
        Program(
            "console",
            "Console",
            [
                node,
                "node_modules/next/dist/bin/next",
                "start",
                "-H",
                "127.0.0.1",
                "-p",
                str(ports.console_port),
            ],
            str(WEB_DIR),
            {"TEMP": str(folder), "TMP": str(folder), "ZQ_API_URL": api} | identity,
            address=console,
            stops_itself=False,  # it holds no work: every answer comes from the API
        ),
    ]


def serve(port: int) -> None:
    """The API, until it is asked to stop. Requests under way are finished first."""
    import uvicorn

    stop_when_asked()
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, timeout_graceful_shutdown=30)


# The database ---------------------------------------------------------------------------------------


def _migration(url: str) -> str | None:
    """The database's migration, or None when it does not answer."""
    engine = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with engine.connect() as connection:
            return connection.scalar(text("SELECT version_num FROM alembic_version")) or "none"
    except SQLAlchemyError:
        return None
    finally:
        engine.dispose()


def _newest_migration() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head() or "none"


def prepare_database(url: str) -> str:
    """Starts this computer's database if it does not answer, and checks that it is up to date."""
    where = make_url(url)
    found = _migration(url)
    if found is None and where.host in ("127.0.0.1", "localhost"):
        script = BACKEND_DIR / "scripts" / "database.ps1"
        powershell = shutil.which("powershell") or "powershell"
        subprocess.run(  # noqa: S603 - this project's own script
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "start"],
            stdout=subprocess.DEVNULL,
        )
        found = _migration(url)
    place = f"{where.host}:{where.port or 5432}/{where.database}"
    if found is None:
        raise Refused(f"The database {place} does not answer. Nothing was started.")
    newest = _newest_migration()
    if found != newest:
        raise Refused(
            f"The database {place} is at migration {found}, and this version of ZoiQuest needs {newest}. "
            "Make a backup, then run: .venv\\Scripts\\python -m alembic upgrade head. Nothing was started."
        )
    return place


def _doing(url: str) -> dict[int, str]:
    """What each worker does now, by its program's number."""
    from app.models import WorkerTurn

    engine = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with engine.connect() as connection:
            rows = connection.execute(select(WorkerTurn.worker, WorkerTurn.state, WorkerTurn.job)).all()
    except SQLAlchemyError:
        return {}
    finally:
        engine.dispose()
    words = {"idle": "no job", "working": "working on: {}", "waiting": "waiting for memory for: {}"}
    return {int(worker.split(":")[1]): words[state].format(job) for worker, state, job in rows}


# The commands ---------------------------------------------------------------------------------------


def _console_is_built() -> None:
    if not (WEB_DIR / ".next" / "BUILD_ID").exists():
        raise Refused("The console is not built yet: run pnpm build first. Nothing was started.")


def start(found: Programs, settings: Settings, names: list[str]) -> bool:
    place = prepare_database(settings.database_url)
    if not names or "console" in names:
        _console_is_built()
    (settings.local_directory / "temp").mkdir(parents=True, exist_ok=True)
    print(f"{'Database':<16} running at {place}")
    ready = found.start(names)
    for program in found.programs:
        if program.address and (not names or program.name in names):
            print(f"{program.title}: {program.address}")
    print(f"Logs: {found.folder}")
    return ready


def status(found: Programs, settings: Settings) -> bool:
    database = _migration(settings.database_url)
    print(f"{'Database':<16} {'running' if database else 'does not answer'}")
    doing = _doing(settings.database_url) if database else {}
    rows = found.status()
    for row in rows:
        print(f"{row.title:<16} {_described(row, doing.get(row.pid or 0))}".rstrip())
    print(f"Logs: {found.folder}")
    return bool(database) and all(row.state == "running" for row in rows)


def _described(row: Row, doing: str | None) -> str:
    if row.pid is None:
        return row.state + (f": it ended by itself {row.crashes} times" if row.crashes else "")
    since = time.strftime("%d %b %H:%M", time.localtime(row.since))
    parts = [f"{row.state} since {since}", f"{row.memory_mb} MB", doing or row.address or ""]
    if row.crashes:
        parts.append(f"started again {row.crashes} times")
    return ", ".join(part for part in parts if part)


def main() -> int:
    parser = argparse.ArgumentParser(prog="services", description=__doc__.split("\n")[0])
    parser.add_argument("action", choices=("start", "stop", "status", "api"))
    parser.add_argument("names", nargs="*", help=", ".join(NAMES))
    args = parser.parse_args()
    if args.action == "api":  # what start runs
        serve(int(args.names[0]))
        return 0
    if sys.platform != "win32":
        parser.error("this is for a computer with Windows; on a server, use its service manager")
    if unknown := set(args.names) - set(NAMES):
        parser.error(f"unknown: {', '.join(sorted(unknown))}. Known: {', '.join(NAMES)}")
    settings = get_settings()
    node = shutil.which("node") or "node"
    found = Programs(settings.local_directory / "run", programs(settings, ServiceSettings(), node))
    try:
        if args.action == "start":
            return 0 if start(found, settings, args.names) else 1
        if args.action == "stop":
            stopped = found.stop(args.names)
            print("Stopped. The database goes on." if stopped else "Not everything has ended; see status.")
            return 0 if stopped else 1
        return 0 if status(found, settings) else 1
    except Refused as refused:
        print(refused)
        return 1


if __name__ == "__main__":
    sys.exit(main())
