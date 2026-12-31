"""The scripts that prepare a computer for ZoiQuest: scripts/setup-database.ps1 makes a database cluster
and writes .env, and scripts/database.ps1 starts and stops that cluster. They run in a copy of the scripts
folder, with a real cluster of their own in a temporary folder and on a free port."""

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.config import BACKEND_DIR, Settings
from app.services import ServiceSettings

PROGRAMS = Path(r"C:\Program Files\PostgreSQL\18\bin")

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not (PROGRAMS / "initdb.exe").exists(),
    reason="needs a computer with Windows and PostgreSQL 18",
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A backend folder with nothing but the scripts, and no settings from this test run."""
    for name in [n for n in os.environ if n.startswith("ZQ_")]:
        monkeypatch.delenv(name)
    folder = tmp_path / "a copy" / "backend"  # a name with a space, as Windows folders often have
    shutil.copytree(BACKEND_DIR / "scripts", folder / "scripts")
    yield folder
    if (folder.parent / "data").exists():
        subprocess.run(  # noqa: S603 - PostgreSQL's own program, on this test's cluster
            [PROGRAMS / "pg_ctl.exe", "stop", "-D", folder.parent / "data", "-m", "immediate", "-w"],
            capture_output=True,
        )
        shutil.rmtree(folder.parent, ignore_errors=True)


def script(project: Path, name: str, *args) -> tuple[int, str]:
    """(exit code, everything it said, without the line breaks PowerShell adds). It writes to a file, so
    that a database server which kept the output open could not hold this test up."""
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    command += [str(project / "scripts" / name), *map(str, args)]
    log = project.parent.parent / "said.txt"
    with log.open("wb") as said:
        done = subprocess.run(command, stdout=said, stderr=said, timeout=180)  # noqa: S603
    return done.returncode, log.read_text(errors="replace").replace("\n", "")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def ask(url: str, question: str):
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            return connection.scalar(text(question))
    finally:
        engine.dispose()


def test_setup_makes_a_database_and_settings_that_work_as_they_are(project):
    home, port = project.parent, free_port()
    code, said = script(
        project, "setup-database.ps1", "-DataDir", home / "data", "-LogDir", home / "logs",
        "-LocalDir", home / "files", "-Port", port, "-ApiPort", 8123, "-ConsolePort", 3123,
    )  # fmt: skip
    assert code == 0, said

    # Every setting the programs need is there, so nothing has to be added by hand.
    env = project / ".env"
    settings, services = Settings(_env_file=env), ServiceSettings(_env_file=env)
    assert settings.environment == "development"
    assert (settings.local_directory, settings.content_root) == (home / "files", home / "files" / "content")
    assert (services.api_port, services.console_port) == (8123, 3123)
    assert services.dev_identity == "admin@zoiquest.test"
    # It ends with a line break, so a setting added at the end gets a line of its own.
    assert env.read_bytes()[-1:] == b"\n"
    # Both databases answer, for a role without rights over the cluster.
    for url, name in ((settings.database_url, "zoiquest_dev"), (settings.test_database_url, "zoiquest_test")):
        assert ask(url, "SELECT current_database()") == name
        assert ask(url, "SELECT rolsuper FROM pg_roles WHERE rolname = current_user") is False
    # No password was shown, and none was left in the temporary folder.
    written = env.read_text(encoding="utf-8")
    addresses = [line.split("://")[1] for line in written.splitlines() if "://" in line]
    passwords = {address.split("@")[0].split(":")[1] for address in addresses}
    assert len(passwords) == 2 and not [p for p in passwords if p in said]
    assert not list(home.rglob("pw-*.txt"))

    # The database script finds this cluster by itself, not the one in its usual folder.
    assert script(project, "database.ps1", "status")[0] == 0
    assert script(project, "database.ps1", "stop")[0] == 0
    code, said = script(project, "database.ps1", "status")
    assert code != 0 and "no server running" in said
    code, said = script(project, "database.ps1", "start")
    assert code == 0 and str(home / "data") in said.replace("/", "\\"), said
    assert ask(settings.database_url, "SELECT 1") == 1
    # A folder named in the command goes before the one in .env.
    code, said = script(project, "database.ps1", "status", "-DataDir", home / "files")
    assert code != 0 and "is not a database cluster directory" in said

    # A second run refuses, and leaves the first one's work as it is.
    code, said = script(project, "setup-database.ps1", "-DataDir", home / "other", "-Port", free_port())
    assert code != 0 and ".env already exists" in said
    assert env.read_text(encoding="utf-8") == written and not (home / "other").exists()


def test_setup_says_what_to_do_when_a_drive_is_missing(project):
    missing = next(c for c in "QRSTUVWXYZ" if not Path(f"{c}:\\").exists())
    home = project.parent
    given = {"-DataDir": home / "data", "-LogDir": home / "logs", "-LocalDir": home / "files"}
    for name in given:
        folders = given | {name: f"{missing}:\\ZoiQuest\\folder"}
        code, said = script(project, "setup-database.ps1", *[a for pair in folders.items() for a in pair])
        assert code != 0 and f"no drive {missing}:" in said, said
        assert all(option in said for option in given), said
    # It says so before it makes anything.
    assert sorted(p.name for p in home.rglob("*")) == [
        "backend",
        "database.ps1",
        "scripts",
        "services.ps1",
        "setup-database.ps1",
    ]
