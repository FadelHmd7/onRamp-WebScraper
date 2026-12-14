"""Resend crawl jobs that were lost, so a crawl cannot stall forever.

``worker/pipeline.py`` turns every failure inside a job into a retry, but a
job can still be lost outside it:

- Celery's hard time limit kills the process and Celery acknowledges the
  message (``task_acks_on_failure_or_timeout``), so it is not redelivered;
- a job is published on a connection RabbitMQ has already dropped (an
  overloaded machine misses its heartbeats), and the broker never gets it.

Either way the URL stays ``queued`` in ``crawl_urls`` with no message for it,
and the crawl never finishes (seen on 14 December 2026, after the laptop
slept and while it ran at 100% CPU).

The check: once a minute one worker (a Redis lock) asks RabbitMQ whether the
crawl queue is empty, with nothing waiting, nothing running and no retry
waiting for its time. If so, every URL of a running crawl that has been
``queued`` for longer than ``stalled_job_after`` has no job on its way, and
is sent again as a new attempt (which also resends the children of a run
that died after accepting them). While the queue is busy nothing is sent,
so a long backlog is never doubled.
"""

import logging
import socket
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from redis import Redis
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.storage import crawls
from onramp_scraper.worker.pipeline import Enqueue, Job

log = logging.getLogger(__name__)

LOCK_KEY = "worker:reconcile"


def resend_stalled(
    sessions: sessionmaker[Session],
    enqueue: Enqueue,
    *,
    older_than: float,
    now: datetime | None = None,
) -> list[Job]:
    """Send again the jobs of URLs queued for longer than ``older_than`` seconds.

    Call it only when the crawl queue is empty: otherwise a URL can be
    queued simply because its job is still waiting in the queue.
    """
    now = now or datetime.now(UTC)
    with sessions() as session:
        rows = crawls.stalled(session, now - timedelta(seconds=older_than))
    jobs = [
        # A new attempt: it counts towards the retry limit, and an attempt
        # after the first resends the children an earlier run accepted.
        Job(str(row.crawl_id), site_key, row.url, row.depth, attempt=max(row.attempts, 1) + 1)
        for row, site_key in rows
    ]
    if not jobs:
        return []
    enqueue(jobs, 0.0)  # sent first: a crash before the touch only sends them again later
    with sessions.begin() as session:
        by_crawl: dict[uuid.UUID, list[str]] = {}
        for row, _ in rows:
            by_crawl.setdefault(row.crawl_id, []).append(row.url)
        for crawl_id, urls in by_crawl.items():
            crawls.touch(session, crawl_id, urls, now)
    log.warning("resent %d stalled crawl jobs: %s", len(jobs), ", ".join(j.url for j in jobs[:5]))
    return jobs


class Reconciler:
    """Runs ``check`` every ``interval`` seconds on one worker at a time."""

    def __init__(
        self,
        redis: Redis,
        *,
        check: Callable[[], list[Job]],
        queue_is_idle: Callable[[], bool],
        interval: float = 60.0,
        name: str | None = None,
    ) -> None:
        self.redis = redis
        self.check = check
        self.queue_is_idle = queue_is_idle
        self.interval = interval
        self.name = name or socket.gethostname()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> bool:
        """One check, if this worker holds the lock and the queue is empty. True if it ran."""
        try:
            # The lock expires on its own: no worker has to release it, and a
            # killed worker cannot hold it for more than one interval.
            if not self.redis.set(LOCK_KEY, self.name, nx=True, ex=max(1, int(self.interval))):
                return False
            if not self.queue_is_idle():
                return False
            self.check()
            return True
        except Exception:  # Redis, RabbitMQ or the database: the next tick tries again
            log.exception("the stalled-job check failed; trying again in %.0fs", self.interval)
            return False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="reconcile", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.tick()
