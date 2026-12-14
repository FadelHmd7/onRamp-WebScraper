"""Celery application shared by every worker container.

The settings below are what make a killed worker safe:

- ``task_acks_late``: a job is acknowledged only after it finishes, so a job
  whose worker dies is still unacknowledged in RabbitMQ.
- ``task_reject_on_worker_lost``: if the worker process dies, the job goes
  back to the queue instead of being marked failed.
- ``worker_prefetch_multiplier = 1``: a worker holds one job at a time, so a
  crash loses at most that one job, and RabbitMQ redelivers it.
- ``broker_heartbeat = 5``: RabbitMQ re-queues a dead worker's job as soon as
  its TCP connection closes. A killed container does not always get to close
  it (the network vanishes first); then only missed AMQP heartbeats reveal the
  death. Celery's default of 120 s would leave the job stuck for minutes; at
  5 s it is back in the queue within about 10-15 s.

Celery still acknowledges a job that raises or hits its time limit. The
pipeline turns every exception into a retry of its own, and a job lost even
so (the hard time limit, a publish on a dropped connection) is resent by the
stalled-job check each worker runs (``worker/reconcile.py``).

The crawl work itself is in ``worker/pipeline.py``; this module only adapts
it to Celery. Phase 2 adds two queues:

- ``index`` (``rag/indexing.py``): each new document version is chunked and
  embedded there, apart from crawling;
- ``query``: work the API waits for (embedding a search query, writing an
  answer). These tasks return a result, kept in Redis for the API to collect;
  every other task's result is ignored, as in Phase 1.
"""

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from celery import Celery, Task
from celery.signals import (
    task_postrun,
    task_prerun,
    worker_process_init,
    worker_process_shutdown,
)
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError

from onramp_scraper.config import get_settings
from onramp_scraper.rag.indexing import IndexContext, IndexJob, process_index_job
from onramp_scraper.sites import load_sites
from onramp_scraper.storage.db import get_engine
from onramp_scraper.worker.heartbeat import Heartbeat
from onramp_scraper.worker.pipeline import CrawlContext, Job, process
from onramp_scraper.worker.reconcile import Reconciler, resend_stalled
from onramp_scraper.worker.runtime import build_context

if TYPE_CHECKING:
    from onramp_scraper.rag.service import LocalQueryRunner

CRAWL_QUEUE = "crawl"
INDEX_QUEUE = "index"
QUERY_QUEUE = "query"

settings = get_settings()
app = Celery("onramp_scraper", broker=settings.broker_url)
app.conf.update(
    task_default_queue=CRAWL_QUEUE,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=1,
    broker_heartbeat=5,
    broker_connection_retry_on_startup=True,
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,  # results live in PostgreSQL, not in a Celery backend
    # A job that hangs is interrupted (counts as a failed attempt), then killed.
    task_soft_time_limit=settings.task_soft_time_limit,
    task_time_limit=settings.task_soft_time_limit + 30,
    task_routes={"index.version": {"queue": INDEX_QUEUE}, "rag.*": {"queue": QUERY_QUEUE}},
    # Only the query tasks keep a result: the API is waiting for it.
    result_backend=settings.redis_url,
    result_expires=600,
)

# Errors of our own infrastructure, not of the page: PostgreSQL or Redis is
# briefly unreachable. The pipeline cannot even record an attempt, so Celery
# publishes the job again later. Page errors never get here; the pipeline
# retries those itself and moves them to the dead-letter queue.
INFRASTRUCTURE_ERRORS = (OperationalError, InterfaceError, RedisError)


def send_jobs(jobs: list[Job], delay: float = 0.0) -> None:
    for job in jobs:
        crawl_page.apply_async(kwargs={"job": job.to_message()}, countdown=max(delay, 0.0))


@lru_cache
def context() -> CrawlContext:
    """Built on the first job, after Celery has forked the worker process."""
    from redis import Redis

    return build_context(
        settings,
        load_sites(),
        get_engine(),
        Redis.from_url(settings.redis_url),
        send_jobs,
        index_new_version,
    )


def send_index_job(job: IndexJob, delay: float = 0.0) -> None:
    index_version.apply_async(kwargs={"job": job.to_message()}, countdown=max(delay, 0.0))


def index_new_version(version_id: int) -> None:
    send_index_job(IndexJob(version_id))


@lru_cache
def index_context() -> IndexContext:
    """The embedding model loads on the first job that needs it (a few seconds)."""
    from redis import Redis
    from sqlalchemy.orm import sessionmaker

    from onramp_scraper.ai.factory import build_client
    from onramp_scraper.graph.jobs import GraphSettings

    engine = get_engine()
    return IndexContext(
        sessions=sessionmaker(bind=engine, expire_on_commit=False),
        models=build_client(settings, engine=engine, redis=Redis.from_url(settings.redis_url)),
        sites=load_sites(),
        send=send_index_job,
        settings=tuple(settings.chunk_settings),
        retry=context().retry,
        graph=GraphSettings(settings.graph_chunk_setting, tuple(settings.graph_llm_sites))
        if settings.graph_enabled
        else None,
    )


@app.task(
    name="crawl.page",
    bind=True,
    autoretry_for=INFRASTRUCTURE_ERRORS,
    retry_backoff=5,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=12,
)
def crawl_page(self: Task[Any, Any], job: dict[str, Any]) -> dict[str, Any]:
    """Crawl one URL. RabbitMQ marks a message redelivered when its worker died."""
    redelivered = bool((self.request.delivery_info or {}).get("redelivered"))
    result = process(Job.from_message(job), context(), redelivered=redelivered)
    return {"status": result.status, "reason": result.reason, "children": len(result.children)}


@app.task(
    name="index.version",
    soft_time_limit=settings.index_time_limit,
    time_limit=settings.index_time_limit + 30,
    autoretry_for=INFRASTRUCTURE_ERRORS,
    retry_backoff=5,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=12,
)
def index_version(job: dict[str, Any]) -> dict[str, Any]:
    """Chunk and embed one document version (rag/indexing.py)."""
    result = process_index_job(IndexJob.from_message(job), index_context())
    graph = result.graph
    return {
        "status": result.status,
        "chunks": result.chunks,
        "embedded": result.embedded,
        "graph_calls": graph.llm_calls if graph else 0,
        "graph_evidence": (graph.selector_evidence + graph.llm_evidence) if graph else 0,
    }


@lru_cache
def query_runner() -> "LocalQueryRunner":
    from redis import Redis

    from onramp_scraper.rag.service import LocalQueryRunner

    ctx = index_context()
    return LocalQueryRunner(
        ctx.sessions,
        ctx.models,
        settings.retrieval_setting,
        progress_store=Redis.from_url(settings.redis_url),  # the steps of each answer, live
        min_similarity=settings.min_similarity,
    )


@app.task(name="rag.embed_query", ignore_result=False)
def embed_query(query: str) -> dict[str, Any]:
    """A search query's vector, for GET /search/hybrid (the API waits for it)."""
    return {"vector": query_runner().embed_query(query)}


@app.task(name="rag.ask", ignore_result=False)
def ask(request: dict[str, Any]) -> dict[str, Any]:
    """A cited answer, for POST /ask; a model failure is returned, not raised."""
    from onramp_scraper.rag.service import QueryUnavailable

    try:
        return query_runner().ask(request)
    except QueryUnavailable as exc:
        return {"error": str(exc)}


# ---------------------------------------------------------------- heartbeat
# worker_process_init runs in the process that executes jobs, after the fork.

_heartbeat: Heartbeat | None = None
_reconciler: Reconciler | None = None


@worker_process_init.connect
def start_heartbeat(**_: Any) -> None:
    global _heartbeat, _reconciler
    from redis import Redis
    from sqlalchemy.orm import sessionmaker

    redis = Redis.from_url(settings.redis_url)
    _heartbeat = Heartbeat(redis, ttl=settings.heartbeat_ttl, interval=settings.heartbeat_interval)
    _heartbeat.start()
    sessions = sessionmaker(bind=get_engine())
    _reconciler = Reconciler(
        redis,
        check=lambda: resend_stalled(sessions, send_jobs, older_than=settings.stalled_job_after),
        queue_is_idle=crawl_queue_is_idle,
        interval=settings.reconcile_interval,
    )
    _reconciler.start()


def crawl_queue_is_idle() -> bool:
    """Nothing waiting, nothing running, no retry waiting for its time."""
    from onramp_scraper.queue_stats import queue_depth

    return queue_depth(settings, CRAWL_QUEUE).backlog == 0


@worker_process_shutdown.connect
def stop_heartbeat(**_: Any) -> None:
    if _reconciler is not None:
        _reconciler.stop()
    if _heartbeat is not None:
        _heartbeat.stop(clean=True)  # a clean stop leaves at once; a kill expires


@task_prerun.connect(sender=crawl_page)
def job_started(kwargs: dict[str, Any] | None = None, **_: Any) -> None:
    if _heartbeat is not None:
        _heartbeat.working_on((kwargs or {}).get("job", {}).get("url"))


@task_postrun.connect(sender=crawl_page)
def job_finished(**_: Any) -> None:
    if _heartbeat is not None:
        _heartbeat.working_on(None)


@app.task(name="worker.ping")
def ping() -> str:
    """Proves a worker consumes from the queue (used by CI's smoke test)."""
    return "pong"
