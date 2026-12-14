"""Index existing documents and see how far indexing is.

    docker compose exec worker python -m onramp_scraper.rag.cli index [--site ann] [--wait]
    docker compose exec worker python -m onramp_scraper.rag.cli status

``index`` sends one ``index.version`` job per current version that still
misses chunks for a configured setting; workers do the work in parallel.
Running it again sends only what is still missing, and a version whose
chunk texts were all seen before costs no model call (embedding cache).
"""

import argparse
import sys
import time

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from onramp_scraper.config import get_settings
from onramp_scraper.storage import chunks as store
from onramp_scraper.storage.db import get_engine
from onramp_scraper.storage.models import DeadLetter


def _status(setting: str) -> list[tuple[str, int, int, int]]:
    with sessionmaker(bind=get_engine())() as session:
        return store.index_status(session, setting)


def print_status(setting: str) -> None:
    print(f"setting {setting!r}: site, active pages, indexed pages, chunks")
    for site, pages, indexed, chunks in _status(setting):
        print(f"  {site:10} {pages:6} {indexed:6} {chunks:8}")


def missing(sites: list[str] | None) -> list[int]:
    settings = get_settings()
    with sessionmaker(bind=get_engine())() as session:
        return store.versions_to_index(session, settings.chunk_settings, sites)


def dead_index_jobs() -> int:
    with sessionmaker(bind=get_engine())() as session:
        return (
            session.scalar(
                select(func.count())
                .select_from(DeadLetter)
                .where(DeadLetter.kind == "index", DeadLetter.status == "dead")
            )
            or 0
        )


def index(sites: list[str] | None, wait: bool, every: float) -> int:
    from onramp_scraper.worker.app import index_new_version

    todo = missing(sites)
    for version_id in todo:
        index_new_version(version_id)
    print(f"sent {len(todo)} indexing jobs")
    if not wait:
        return 0
    started = time.monotonic()
    while (left := len(missing(sites))) > (dead := dead_index_jobs()):
        print(f"{left} versions left after {time.monotonic() - started:.0f}s", flush=True)
        time.sleep(every)
    if dead:
        print(f"{dead} indexing jobs are in the dead-letter queue (GET /dlq)")
    print(f"all indexed in {time.monotonic() - started:.0f}s")
    print_status(get_settings().retrieval_setting)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("index", help="send indexing jobs for versions without chunks")
    run.add_argument("--site", action="append", help="only this site (repeatable)")
    run.add_argument("--wait", action="store_true", help="wait until every version is indexed")
    run.add_argument("--every", type=float, default=10.0, help="seconds between progress lines")
    status = commands.add_parser("status", help="indexed pages and chunks per site")
    status.add_argument("--setting", default=None)
    args = parser.parse_args(argv)
    if args.command == "index":
        return index(args.site, args.wait, args.every)
    print_status(args.setting or get_settings().retrieval_setting)
    return 0


if __name__ == "__main__":
    sys.exit(main())
