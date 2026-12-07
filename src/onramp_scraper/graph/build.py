"""Selector facts for one document version, written to the graph (G3).

Runs in the indexing job after a version's chunks are stored, and from the
graph CLI for versions indexed before the graph existed. No model is called.
"""

from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.graph.selectors import selector_facts
from onramp_scraper.graph.store import Page, WriteResult, write_facts
from onramp_scraper.storage import chunks as chunk_store

SELECTOR = "selector"


def build_selector_facts(sessions: sessionmaker[Session], version_id: int) -> WriteResult | None:
    """None when the version is missing or no longer its page's current one."""
    with sessions() as session:
        found = chunk_store.load_version(session, version_id)
    if found is None or not found.current:
        return None
    source = found.source
    facts = selector_facts(source.site_key, source.title, source.blocks, source.fields)
    page = Page(source.version_id, source.page_id, source.url, source.site_key)
    with sessions.begin() as session:
        if not chunk_store.lock_current(session, source.page_id, source.version):
            return None
        return write_facts(session, page, facts, source="selector", extractor=SELECTOR)
