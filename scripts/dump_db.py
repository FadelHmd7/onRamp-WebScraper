"""Dump the compose database, and check that a dump restores (H3).

    uv run python scripts/dump_db.py dump             # backups/onramp-scraper-<date>.dump
    uv run python scripts/dump_db.py check FILE.dump  # restore it into a throwaway database

``dump`` streams ``pg_dump --format=custom`` out of the running ``postgres``
service into ``backups/`` (git-ignored). ``check`` starts an empty pgvector
container on the compose network, restores the dump into it, prints the row
counts, then starts a second API against it on port 9061, logs in and asks it
for a search, a document and a graph node. Both containers are removed after.

Restoring by hand into an empty database (for example a fresh ``docker
compose up -d postgres`` with no volume):

    docker compose cp FILE.dump postgres:/tmp/restore.dump
    docker compose exec postgres pg_restore -U scraper -d scraper --no-owner /tmp/restore.dump
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKUPS = ROOT / "backups"
IMAGE = "pgvector/pgvector:0.8.7-pg16"  # the compose database's image
NETWORK = "onramp-scraper_default"
DB = "onramp-restore-check"
API = "onramp-restore-api"
API_URL = "http://127.0.0.1:9061"
LOGIN = {"username": "viewer", "password": "viewer-dev-password"}  # the dev viewer login
COUNTS = """
SELECT 'pages', count(*) FROM pages
UNION ALL SELECT 'versions', count(*) FROM document_versions
UNION ALL SELECT 'chunks', count(*) FROM chunks
UNION ALL SELECT 'kg_node', count(*) FROM kg_node
UNION ALL SELECT 'kg_edge', count(*) FROM kg_edge
UNION ALL SELECT 'kg_evidence', count(*) FROM kg_evidence
UNION ALL SELECT 'users', count(*) FROM users
"""  # rows restored, one line per table
IN_CONTAINER = "/restore.dump"  # where the dump is copied inside the throwaway database


def run(*args: str, check: bool = True) -> str:
    done = subprocess.run(args, capture_output=True, text=True, check=False, cwd=ROOT)  # noqa: S603
    if check and done.returncode != 0:
        sys.exit(f"{' '.join(args[:4])} ... failed:\n{done.stderr.strip()}")
    return done.stdout.strip()


def dump() -> Path:
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"onramp-scraper-{datetime.now(UTC):%Y%m%d}.dump"
    started = time.monotonic()
    with target.open("wb") as out:
        done = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres",  # noqa: S607
             "pg_dump", "-U", "scraper", "-d", "scraper", "--format=custom", "--no-owner"],
            stdout=out, stderr=subprocess.PIPE, cwd=ROOT, check=False,
        )  # fmt: skip
    if done.returncode != 0:
        target.unlink(missing_ok=True)
        sys.exit(f"pg_dump failed:\n{done.stderr.decode(errors='replace')}")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    size = target.stat().st_size / 1e6
    print(f"{target.relative_to(ROOT)}: {size:.0f} MB in {time.monotonic() - started:.0f} s")
    print(f"sha256 {digest}")
    return target


def _psql(sql: str) -> str:
    return run("docker", "exec", DB, "psql", "-U", "scraper", "-d", "scraper", "-Atc", sql)


def _get(path: str, token: str) -> Any:
    request = urllib.request.Request(  # noqa: S310
        API_URL + path, headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


def _wait(what: str, ready: Any, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while not ready():
        if time.monotonic() > deadline:
            sys.exit(f"timed out waiting for {what}")
        time.sleep(2)


def _api_up() -> bool:
    try:
        with urllib.request.urlopen(API_URL + "/health", timeout=5):  # noqa: S310
            return True
    except OSError:
        return False


def check(path: Path) -> int:
    if not path.is_file():
        sys.exit(f"no such dump: {path}")
    run("docker", "rm", "-f", DB, API, check=False)
    try:
        run("docker", "run", "-d", "--name", DB, "--network", NETWORK,
            "-e", "POSTGRES_USER=scraper", "-e", "POSTGRES_PASSWORD=scraper",
            "-e", "POSTGRES_DB=scraper", IMAGE)  # fmt: skip
        _wait("the empty database", lambda: run(
            "docker", "exec", DB, "pg_isready", "-U", "scraper", "-d", "scraper", check=False
        ).endswith("accepting connections"))  # fmt: skip
        tables = _psql("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
        print(f"empty database: {tables} tables")
        started = time.monotonic()
        run("docker", "cp", str(path), f"{DB}:{IN_CONTAINER}")
        run("docker", "exec", DB, "pg_restore", "-U", "scraper", "-d", "scraper",
            "--no-owner", IN_CONTAINER)  # fmt: skip
        print(f"restored in {time.monotonic() - started:.0f} s")
        for line in _psql(COUNTS).splitlines():
            table, count = line.split("|")
            print(f"  {table:12} {count}")

        url = "postgresql://scraper:scraper@" + DB + ":5432/scraper"
        run("docker", "compose", "run", "-d", "--rm", "--no-deps", "--name", API,
            "-p", "127.0.0.1:9061:8000", "-e", f"DATABASE_URL={url}", "api")  # fmt: skip
        _wait("the API on the restored database", _api_up)
        form = urllib.parse.urlencode(LOGIN).encode()
        with urllib.request.urlopen(API_URL + "/auth/token", data=form, timeout=10) as r:  # noqa: S310
            token = json.load(r)["access_token"]
        search = _get("/search?q=one+piece&limit=3", token)
        first = search["items"][0]
        print(f"API /search 'one piece': {search['total']} results, first: {first['url']}")
        document = _get(f"/documents/{first['id']}", token)
        print(f"API /documents/{first['id']}: {document['title']!r}")
        nodes = _get("/graph/nodes?q=naruto&limit=3", token)
        print(f"API /graph/nodes 'naruto': {[n['name'] for n in nodes['items']]}")
        print("PASS: the dump restores into an empty database and the API answers from it")
        return 0
    finally:
        run("docker", "rm", "-f", API, DB, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("dump", help="dump the compose database into backups/")
    checking = commands.add_parser("check", help="restore a dump into a throwaway database")
    checking.add_argument("file", type=Path)
    args = parser.parse_args()
    if args.command == "dump":
        dump()
        return 0
    return check(args.file)


if __name__ == "__main__":
    sys.exit(main())
