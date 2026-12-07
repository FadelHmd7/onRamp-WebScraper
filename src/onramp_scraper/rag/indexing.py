"""Indexing jobs: chunk one document version, embed its chunks, store them.

A worker stores a new version, then sends ``index.version`` for it to the
``index`` queue (separate from crawling, so a crawl never waits behind
embedding work). The backfill CLI sends the same job for existing versions.

One job:

1. loads the version and skips it if it is no longer the page's current one
   (a newer version's job does the work) or already has its chunks;
2. chunks it with every configured setting (rag/chunker.py);
3. takes the embeddings of texts seen before from ``embedding_cache`` and
   embeds only the rest, outside any transaction (it is the slow part);
4. in one transaction: locks the page, checks the version is still current,
   stores the new embeddings in the cache, drops the page's older chunks
   and inserts the new ones;
5. with a graph configured, writes the version's graph facts: selector
   fields, then LLM extraction of its relation chunks (graph/jobs.py).

A job that runs twice changes nothing and calls no model the second time.
A failure is retried with the Phase 1 backoff; after the last attempt the
job goes to the dead-letter queue, where an admin can send it again.

This module knows nothing about Celery: ``worker/app.py`` wraps it.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.graph.jobs import GraphResult, GraphSettings, graph_version
from onramp_scraper.rag.chunker import SETTINGS, ChunkDraft, chunk_document
from onramp_scraper.sites import SiteConfig
from onramp_scraper.storage import chunks as store
from onramp_scraper.storage import dead_letters
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from onramp_scraper.worker.retry import RetryPolicy

log = logging.getLogger(__name__)

EMBED_PURPOSE = "embed:chunks"


@dataclass(frozen=True)
class IndexJob:
    version_id: int
    attempt: int = 1

    def to_message(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_message(cls, message: Mapping[str, Any]) -> "IndexJob":
        return cls(**message)


# Sends an indexing job, optionally after a delay in seconds.
SendIndexJob = Callable[[IndexJob, float], None]


@dataclass
class IndexContext:
    sessions: sessionmaker[Session]
    models: ModelClient
    sites: dict[str, SiteConfig]
    send: SendIndexJob
    settings: Sequence[str] = ("small", "large")
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    graph: GraphSettings | None = None  # None: no knowledge graph

    def __post_init__(self) -> None:
        if self.models.embedding_dim != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"{self.models.embedding_model} makes {self.models.embedding_dim}-dimension "
                f"vectors; the chunks table stores {EMBEDDING_DIMENSIONS} (a migration is needed)"
            )


@dataclass(frozen=True)
class IndexResult:
    status: str  # indexed, skipped, stale, missing, retrying, dead
    chunks: int = 0
    embedded: int = 0  # texts sent to the model (the rest came from the cache)
    reason: str = ""
    graph: GraphResult | None = None


def index_version(ctx: IndexContext, version_id: int) -> IndexResult:
    """Do the work once; raises on failure (``process_index_job`` handles retries)."""
    with ctx.sessions() as session:
        found = store.load_version(session, version_id)
    if found is None:
        return IndexResult("missing", reason="no such version")
    if not found.current:
        return IndexResult("stale", reason="not the page's current version")
    todo = [s for s in ctx.settings if s not in found.indexed_settings]
    if not todo:
        return IndexResult("skipped", reason="already indexed")

    site = ctx.sites.get(found.source.site_key)
    index_fields = site.index_fields if site is not None else None
    drafts: list[ChunkDraft] = [
        d for s in todo for d in chunk_document(found.source, SETTINGS[s], index_fields)
    ]
    model = ctx.models.embedding_model
    with ctx.sessions() as session:
        vectors = store.cached_embeddings(session, model, (d.content_hash for d in drafts))
    missing = {d.content_hash: d.text for d in drafts if d.content_hash not in vectors}
    new_vectors: dict[str, list[float]] = {}
    if missing:
        hashes = list(missing)
        embedded = ctx.models.embed([missing[h] for h in hashes], purpose=EMBED_PURPOSE)
        new_vectors = dict(zip(hashes, embedded, strict=True))
    with ctx.sessions.begin() as session:
        if not store.lock_current(session, found.source.page_id, found.source.version):
            return IndexResult("stale", reason="a newer version arrived while embedding")
        store.save_embeddings(session, model, new_vectors)
        stored = store.replace_chunks(session, drafts, {**vectors, **new_vectors}, model)
        dead_letters.resolve_index(session, version_id)  # if it was a dead-letter retry
    return IndexResult("indexed", chunks=stored, embedded=len(new_vectors))


def process_index_job(job: IndexJob, ctx: IndexContext) -> IndexResult:
    """``index_version`` with the Phase 1 retry policy and the dead-letter queue."""
    try:
        result = index_version(ctx, job.version_id)
        if ctx.graph is not None and result.status in ("indexed", "skipped"):
            graph = graph_version(ctx.sessions, ctx.models, ctx.graph, job.version_id)
            result = replace(result, graph=graph)
    except Exception as exc:  # a model or database error, or a bug: a failed attempt
        log.exception("indexing version %s failed", job.version_id)
        return _retry_or_bury(job, ctx, f"{type(exc).__name__}: {exc}")
    log.info(
        "version %s: %s (%d chunks, %d embedded)",
        job.version_id,
        result.status,
        result.chunks,
        result.embedded,
    )
    if result.status in ("missing", "stale", "skipped"):
        with ctx.sessions.begin() as session:  # nothing left to do: not a dead letter any more
            dead_letters.resolve_index(session, job.version_id)
    return result


def _retry_or_bury(job: IndexJob, ctx: IndexContext, reason: str) -> IndexResult:
    if ctx.retry.should_retry(job.attempt):
        delay = ctx.retry.delay(job.attempt)
        ctx.send(replace(job, attempt=job.attempt + 1), delay)
        log.warning("indexing %s: attempt %d failed; retry in %.1fs", job.version_id,
                    job.attempt, delay)  # fmt: skip
        return IndexResult("retrying", reason=f"{reason}; retry in {delay:.1f}s")
    with ctx.sessions.begin() as session:
        found = store.load_version(session, job.version_id)
        if found is None:
            return IndexResult("missing", reason=reason)
        dead_letters.bury_index(
            session,
            version_id=job.version_id,
            site_key=found.source.site_key,
            url=found.source.url,
            attempts=job.attempt,
            error=reason,
        )
    log.error("indexing %s is dead after %d attempts: %s", job.version_id, job.attempt, reason)
    return IndexResult("dead", reason=reason)
