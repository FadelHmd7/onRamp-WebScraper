"""The graph step of an indexing job: selector facts, then LLM facts (G3, G4, G6).

``index.version`` (rag/indexing.py) runs this after the version's chunks are
stored, so a new version of a page replaces its graph facts too: its old
evidence is deleted, its chunks are extracted again (unchanged chunk texts
come from the cache), and edges no page supports any more are removed.

LLM extraction reads only the chunks that carry relations (``wanted``): the
free tier's daily tokens cannot cover every chunk, and most chunks are
release lists, characters or reviews. A rate limit that clears within
``WAIT_LIMIT`` seconds is waited out here; a longer one (a spent daily quota)
fails the job, which the Phase 1 retry policy sends again later.
"""

import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelRateLimited
from onramp_scraper.graph import extract
from onramp_scraper.graph.build import build_selector_facts
from onramp_scraper.graph.ontology import Extraction, Mention
from onramp_scraper.graph.selectors import selector_facts
from onramp_scraper.graph.store import Page, write_facts
from onramp_scraper.storage import chunks as chunk_store

log = logging.getLogger(__name__)

WAIT_LIMIT = 90.0  # seconds: wait out a per-minute limit, fail on a longer one


@dataclass
class GraphSettings:
    setting: str = "large"  # the chunks LLM extraction reads
    llm_sites: Sequence[str] = ("ann", "anisearch")
    sleep: Callable[[float], None] = field(default=time.sleep)


@dataclass(frozen=True)
class GraphResult:
    selector_evidence: int = 0
    llm_chunks: int = 0  # chunks that carry relations
    llm_calls: int = 0  # requests sent (the rest came from the cache)
    llm_evidence: int = 0
    rejected: int = 0


# ANN's related-anime list: "- Title (2000-03-04, sequel)", one per line.
_ANN_RELATION_LINE = re.compile(
    r"^- .+\(\d{4}(?:-\d{2}){0,2}(?: to [^)]*)?(?:, [a-z -]+)?\)\s*$", re.MULTILINE
)


def wanted(site_key: str, heading_path: Sequence[str], chunk_text: str) -> bool:
    """Does this chunk carry relations worth an LLM request?"""
    if site_key == "ann":
        return (
            "Related anime" in chunk_text
            or "adapted from" in chunk_text
            or len(_ANN_RELATION_LINE.findall(chunk_text)) >= 2
        )
    if site_key == "anisearch":
        return "Relations" in heading_path
    return False


def graph_version(
    sessions: sessionmaker[Session], models: ModelClient, settings: GraphSettings, version_id: int
) -> GraphResult:
    built = build_selector_facts(sessions, version_id)
    if built is None:
        return GraphResult()
    llm = extract_version(sessions, models, settings, version_id)
    return GraphResult(
        selector_evidence=built.evidence,
        llm_chunks=llm.llm_chunks,
        llm_calls=llm.llm_calls,
        llm_evidence=llm.llm_evidence,
        rejected=llm.rejected,
    )


def extract_version(
    sessions: sessionmaker[Session], models: ModelClient, settings: GraphSettings, version_id: int
) -> GraphResult:
    with sessions() as session:
        found = chunk_store.load_version(session, version_id)
        if found is None or not found.current or found.source.site_key not in settings.llm_sites:
            return GraphResult()
        rows = session.execute(
            text(
                "SELECT id, position, text, content_hash, token_count, heading_path FROM chunks "
                "WHERE version_id = :v AND setting = :s ORDER BY position"
            ),
            {"v": version_id, "s": settings.setting},
        ).all()
    source = found.source
    page = page_subject(source.site_key, source.title, source.blocks, source.fields)
    if page is None:  # not a page about one work (an aniSearch index page)
        return GraphResult()
    chunks = [
        extract.ChunkToExtract(r.id, r.position, r.text, r.content_hash, r.token_count)
        for r in rows
        if wanted(source.site_key, r.heading_path, r.text)
    ]
    if not chunks:
        return GraphResult()
    model = models.model_for("extract")
    with sessions() as session:
        cached = extract.cached_results(session, model, [c.content_hash for c in chunks])
    todo = [c for c in chunks if c.content_hash not in cached]
    calls = rejected = 0
    for batch in extract.batches(todo):
        results, rejections = _ask_waiting(models, page, source.site_key, batch, settings)
        calls += 1
        rejected += len(rejections)
        with sessions.begin() as session:  # kept even if a later request fails
            extract.save_results(
                session, model, results, rejections, version_id=version_id, url=source.url
            )
        cached.update({h: c.cached() for h, c in results.items()})

    facts = Extraction()
    for chunk in chunks:
        facts.extend(extract.facts_from(cached[chunk.content_hash], chunk.chunk_id, page))
    target = Page(source.version_id, source.page_id, source.url, source.site_key)
    with sessions.begin() as session:
        if not chunk_store.lock_current(session, source.page_id, source.version):
            return GraphResult(llm_chunks=len(chunks), llm_calls=calls, rejected=rejected)
        written = write_facts(session, target, facts, source="llm", extractor=model)
    return GraphResult(
        llm_chunks=len(chunks), llm_calls=calls, llm_evidence=written.evidence, rejected=rejected
    )


def _ask_waiting(
    models: ModelClient,
    page: Mention,
    site: str,
    batch: Sequence[extract.ChunkToExtract],
    settings: GraphSettings,
) -> tuple[dict[str, extract.Checked], list[tuple[str | None, extract.Rejection, str | None]]]:
    for _ in range(5):
        try:
            return extract.ask(models, page, site, batch)
        except ModelRateLimited as exc:
            wait = exc.retry_after or WAIT_LIMIT + 1
            if wait > WAIT_LIMIT:
                raise
            log.info("extraction rate-limited; waiting %.0fs", wait)
            settings.sleep(wait + 1)
    return extract.ask(models, page, site, batch)


def page_subject(
    site_key: str, title: str, blocks: Sequence[Mapping[str, Any]], fields: Mapping[str, Any]
) -> Mention | None:
    """The work a page is about, as its selector facts name it (None for list pages)."""
    facts = selector_facts(site_key, title, blocks, fields)
    if facts.nodes and facts.nodes[0].mention.type == "Anime" and site_key != "anichart":
        return facts.nodes[0].mention
    return None
