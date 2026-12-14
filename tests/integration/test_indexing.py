"""R3/R4: indexing jobs on real crawls of the test site's editable pages.

Crawl jobs run on threads (harness.py); the pipeline's "index this version"
calls are collected and then run through ``process_index_job`` with a fake
384-dimension embedder, so the database work is real and no model is called.
"""

from collections.abc import Sequence

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import HttpUrl
from redis import Redis
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.indexing import IndexContext, IndexJob, process_index_job
from onramp_scraper.storage import chunks as chunk_store
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from onramp_scraper.worker.pipeline import CrawlContext
from onramp_scraper.worker.retry import RetryPolicy
from onramp_scraper.worker.runs import retry_dead_letter, start_crawl
from onramp_scraper.worker.runtime import build_context
from onramp_testsite import app as testsite
from tests.integration.conftest import ADMIN, login
from tests.integration.harness import LocalCrawl, local_site

pytestmark = pytest.mark.integration


class IndexingCrawl(LocalCrawl):
    """Crawls whose new versions are collected for indexing, as the worker sends them."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.sent: list[int] = []

    def context(self) -> CrawlContext:
        return build_context(
            self.settings, self.sites, self.engine, self.redis, self.enqueue, self.sent.append
        )


class FlakyEmbedder(FakeEmbedder):
    """Fails while ``broken`` is set, like a model that is down."""

    def __init__(self) -> None:
        super().__init__(dim=EMBEDDING_DIMENSIONS)
        self.broken = False

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.broken:
            raise RuntimeError("model down")
        return super().embed(texts)


@pytest.fixture
def editable(live_testsite: str, pg_engine: Engine, redis_client: Redis) -> IndexingCrawl:
    testsite.state.reset()
    site = local_site(
        live_testsite,
        seeds=[HttpUrl(f"{live_testsite}/editable")],
        include=[r"^/editable(/[a-z0-9-]+)?$"],
    )
    return IndexingCrawl(pg_engine, redis_client, site)


@pytest.fixture
def embedder() -> FlakyEmbedder:
    return FlakyEmbedder()


@pytest.fixture
def ledger() -> MemoryLedger:
    return MemoryLedger()


@pytest.fixture
def indexer(
    editable: IndexingCrawl,
    sessions: sessionmaker[Session],
    embedder: FlakyEmbedder,
    ledger: MemoryLedger,
) -> IndexContext:
    sent: list[IndexJob] = []
    ctx = IndexContext(
        sessions=sessions,
        models=ModelClient({}, embedder, ledger),
        sites=editable.sites,
        send=lambda job, delay: sent.append(job),
        settings=("small", "large"),
        retry=RetryPolicy(max_attempts=2, base_delay=0),
    )
    ctx.sent = sent  # type: ignore[attr-defined]  # retries, for assertions
    return ctx


def crawl(local: IndexingCrawl, mode: str) -> None:
    start_crawl(local.context(), "testsite", mode)  # type: ignore[arg-type]
    local.run(workers=2)


def index_all(ctx: IndexContext, version_ids: Sequence[int]) -> list[str]:
    return [process_index_job(IndexJob(v), ctx).status for v in version_ids]


def chunk_rows(sessions: sessionmaker[Session]) -> list[tuple[int, str, int, str, str]]:
    with sessions() as session:
        rows = session.execute(
            text("SELECT id, url, version, setting, text FROM chunks ORDER BY id")
        )
        return [tuple(r) for r in rows]  # type: ignore[misc]


def embed_calls(ledger: MemoryLedger) -> int:
    return sum(1 for call in ledger.calls if call.purpose == "embed:chunks")


# ---------------------------------------------------------------- R3


def test_new_versions_are_sent_for_indexing_and_indexed_once(
    editable: IndexingCrawl,
    indexer: IndexContext,
    sessions: sessionmaker[Session],
    ledger: MemoryLedger,
) -> None:
    crawl(editable, "full")
    assert len(editable.sent) == 4  # one new version per page

    assert index_all(indexer, editable.sent) == ["indexed"] * 4
    rows = chunk_rows(sessions)
    assert {(url.rsplit("/", 1)[-1], setting) for _, url, _, setting, _ in rows} >= {
        ("pricing", "small"),
        ("pricing", "large"),
    }
    calls = embed_calls(ledger)
    assert calls == 4

    # Twice: nothing to do, no model call.
    assert index_all(indexer, editable.sent) == ["skipped"] * 4
    assert embed_calls(ledger) == calls
    assert chunk_rows(sessions) == rows
    with sessions() as session:
        assert chunk_store.versions_to_index(session, ["small", "large"]) == []


def test_chunk_texts_seen_before_come_from_the_cache(
    editable: IndexingCrawl,
    indexer: IndexContext,
    sessions: sessionmaker[Session],
    ledger: MemoryLedger,
) -> None:
    crawl(editable, "full")
    index_all(indexer, editable.sent)
    calls = embed_calls(ledger)
    with sessions.begin() as session:
        session.execute(text("DELETE FROM chunks"))  # as if the chunks were lost
        missing = chunk_store.versions_to_index(session, ["small", "large"])
    assert sorted(missing) == sorted(editable.sent)

    assert index_all(indexer, missing) == ["indexed"] * 4
    assert embed_calls(ledger) == calls  # every text was in embedding_cache
    assert len(chunk_rows(sessions)) > 0


def test_a_failing_model_ends_in_the_dead_letter_queue_and_retries_from_it(
    editable: IndexingCrawl,
    indexer: IndexContext,
    embedder: FlakyEmbedder,
    sessions: sessionmaker[Session],
    api: TestClient,
) -> None:
    crawl(editable, "full")
    version_id = editable.sent[0]
    embedder.broken = True

    first = process_index_job(IndexJob(version_id), indexer)
    assert first.status == "retrying"
    assert indexer.sent == [IndexJob(version_id, attempt=2)]  # type: ignore[attr-defined]
    last = process_index_job(IndexJob(version_id, attempt=2), indexer)
    assert last.status == "dead" and "model down" in last.reason

    headers = login(api, ADMIN)
    listed = api.get("/dlq", headers=headers).json()["items"]
    assert [(d["kind"], d["version_id"], d["crawl_id"]) for d in listed] == [
        ("index", version_id, None)
    ]
    assert listed[0]["retryable"] and "model down" in listed[0]["last_error"]

    # The admin retries it: the job is sent again and, with the model back, succeeds.
    embedder.broken = False
    resent: list[int] = []
    ctx = editable.context()
    ctx.index = resent.append
    assert retry_dead_letter(ctx, listed[0]["id"])
    assert resent == [version_id]
    assert api.get("/dlq", headers=headers).json()["items"] == []  # status: retried
    assert process_index_job(IndexJob(version_id), indexer).status == "indexed"
    with sessions() as session:
        status = session.scalar(text("SELECT status FROM dead_letters"))
    assert status == "resolved"


# ---------------------------------------------------------------- R4


def edit(base: str, slug: str, *paragraphs: str) -> None:
    body = {"title": slug.capitalize(), "paragraphs": list(paragraphs)}
    httpx.put(f"{base}/_admin/editable/{slug}", json=body).raise_for_status()


def keyword_search(sessions: sessionmaker[Session], words: str) -> list[str]:
    """URLs of the chunks that match, through the chunks' own full-text index."""
    with sessions() as session:
        rows = session.scalars(
            text(
                "SELECT DISTINCT url FROM chunks "
                "WHERE search @@ websearch_to_tsquery('english', :q)"
            ),
            {"q": words},
        )
        return sorted(rows)


def test_a_new_version_replaces_only_that_pages_chunks(
    editable: IndexingCrawl,
    indexer: IndexContext,
    sessions: sessionmaker[Session],
    live_testsite: str,
) -> None:
    crawl(editable, "full")
    index_all(indexer, editable.sent)
    before = chunk_rows(sessions)
    pricing = f"{live_testsite}/editable/pricing"
    old_text = {t for _, url, _, _, t in before if url == pricing}
    assert old_text

    edit(live_testsite, "pricing", "The basic plan now costs twelve doubloons per month.")
    editable.sent.clear()
    crawl(editable, "incremental")
    assert len(editable.sent) == 1  # only the edited page has a new version
    assert index_all(indexer, editable.sent) == ["indexed"]

    after = chunk_rows(sessions)
    others_before = [row for row in before if row[1] != pricing]
    others_after = [row for row in after if row[1] != pricing]
    assert others_after == others_before  # same ids, same text: untouched
    new = [row for row in after if row[1] == pricing]
    assert new and {version for _, _, version, _, _ in new} == {2}
    assert not old_text & {t for _, _, _, _, t in new}
    assert keyword_search(sessions, "doubloons") == [pricing]
    # The old price ("$10") no longer finds the page: its old chunks are gone.
    assert any("$10" in t for t in old_text)
    assert pricing not in keyword_search(sessions, "10")


def test_a_late_job_for_an_old_version_changes_nothing(
    editable: IndexingCrawl,
    indexer: IndexContext,
    sessions: sessionmaker[Session],
    live_testsite: str,
) -> None:
    crawl(editable, "full")
    old_versions = list(editable.sent)
    edit(live_testsite, "team", "A new team page.")
    editable.sent.clear()
    crawl(editable, "incremental")
    index_all(indexer, editable.sent)  # the new version first
    rows = chunk_rows(sessions)

    team = f"{live_testsite}/editable/team"
    with sessions() as session:
        old_team = session.scalar(
            text(
                "SELECT v.id FROM document_versions v JOIN pages p ON p.id = v.page_id "
                "WHERE p.url = :url AND v.version = 1"
            ),
            {"url": team},
        )
    assert old_team in old_versions
    assert process_index_job(IndexJob(old_team), indexer).status == "stale"
    assert chunk_rows(sessions) == rows


def test_a_dead_letter_is_resolved_when_a_later_job_indexes_its_version(
    editable: IndexingCrawl,
    indexer: IndexContext,
    embedder: FlakyEmbedder,
    sessions: sessionmaker[Session],
) -> None:
    crawl(editable, "full")
    version_id = editable.sent[0]
    embedder.broken = True
    assert process_index_job(IndexJob(version_id, attempt=2), indexer).status == "dead"
    embedder.broken = False
    assert process_index_job(IndexJob(version_id), indexer).status == "indexed"  # a backfill
    with sessions() as session:
        assert session.scalar(text("SELECT status FROM dead_letters")) == "resolved"
