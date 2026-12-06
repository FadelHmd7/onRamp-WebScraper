"""Reads and writes for retrieval chunks and the embedding cache (Phase 2).

Writing a version's chunks is one transaction that also deletes the chunks
of the page's older versions, so a search never sees two versions of a page
(R4). The page row is locked first: two indexing jobs of the same page (an
old version's job arriving late) run one after the other, and the second one
sees that its version is no longer current.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from onramp_scraper.rag.chunker import ChunkDraft, SourceDocument
from onramp_scraper.storage.models import Chunk, DocumentVersion, EmbeddingCache, Page


@dataclass(frozen=True)
class VersionToIndex:
    source: SourceDocument
    current: bool  # the page's current version, on an active page
    indexed_settings: frozenset[str]


def load_version(session: Session, version_id: int) -> VersionToIndex | None:
    row = session.execute(
        select(DocumentVersion, Page)
        .join(Page, Page.id == DocumentVersion.page_id)
        .where(DocumentVersion.id == version_id)
    ).one_or_none()
    if row is None:
        return None
    version, page = row
    settings = session.scalars(
        select(Chunk.setting).where(Chunk.version_id == version_id).distinct()
    ).all()
    return VersionToIndex(
        source=SourceDocument(
            page_id=page.id,
            version_id=version.id,
            version=version.version,
            url=page.url,
            site_key=page.site_key,
            title=version.title,
            blocks=version.blocks,
            fields=version.fields or {},
        ),
        current=page.current_version == version.version and page.status == "active",
        indexed_settings=frozenset(settings),
    )


def cached_embeddings(
    session: Session, model: str, hashes: Iterable[str]
) -> dict[str, list[float]]:
    wanted = sorted(set(hashes))
    if not wanted:
        return {}
    rows = session.execute(
        select(EmbeddingCache.content_hash, EmbeddingCache.embedding).where(
            EmbeddingCache.model == model, EmbeddingCache.content_hash.in_(wanted)
        )
    )
    return {content_hash: [float(x) for x in vector] for content_hash, vector in rows}


def save_embeddings(session: Session, model: str, vectors: dict[str, list[float]]) -> None:
    if not vectors:
        return
    session.execute(
        insert(EmbeddingCache)
        .values([{"model": model, "content_hash": h, "embedding": v} for h, v in vectors.items()])
        .on_conflict_do_nothing()
    )


def lock_current(session: Session, page_id: int, version: int) -> bool:
    """Lock the page row; True if ``version`` is still its current one and it is active."""
    page = session.scalars(select(Page).where(Page.id == page_id).with_for_update()).one()
    return page.current_version == version and page.status == "active"


def replace_chunks(
    session: Session,
    drafts: Sequence[ChunkDraft],
    vectors: dict[str, list[float]],
    model: str,
) -> int:
    """Store a version's chunks and drop the page's chunks of other versions.

    Call after ``lock_current`` in the same transaction. Idempotent: a chunk
    already stored (same version, setting and position) is left as it is.
    """
    if not drafts:
        return 0
    first = drafts[0]
    session.execute(
        delete(Chunk).where(Chunk.page_id == first.page_id, Chunk.version_id != first.version_id)
    )
    rows: list[dict[str, Any]] = [
        {
            "version_id": d.version_id,
            "page_id": d.page_id,
            "version": d.version,
            "site_key": d.site_key,
            "url": d.url,
            "setting": d.setting,
            "position": d.position,
            "heading_path": list(d.heading_path),
            "text": d.text,
            "token_count": d.token_count,
            "content_hash": d.content_hash,
            "embedding_model": model,
            "embedding": vectors[d.content_hash],
        }
        for d in drafts
    ]
    session.execute(insert(Chunk).values(rows).on_conflict_do_nothing())
    return len(rows)


def versions_to_index(
    session: Session, settings: Sequence[str], site_keys: Sequence[str] | None = None
) -> list[int]:
    """Current versions of active pages that miss chunks for any of ``settings``."""
    indexed = (
        select(func.count(func.distinct(Chunk.setting)))
        .where(Chunk.version_id == DocumentVersion.id, Chunk.setting.in_(settings))
        .scalar_subquery()
    )
    query = (
        select(DocumentVersion.id)
        .join(
            Page,
            (Page.id == DocumentVersion.page_id)
            & (Page.current_version == DocumentVersion.version),
        )
        .where(Page.status == "active", indexed < len(settings))
        .order_by(DocumentVersion.id)
    )
    if site_keys:
        query = query.where(Page.site_key.in_(site_keys))
    return list(session.scalars(query))


def index_status(session: Session, setting: str) -> list[tuple[str, int, int, int]]:
    """Per site: active pages, pages with chunks in ``setting``, and those chunks."""
    rows = session.execute(
        select(
            Page.site_key,
            func.count(func.distinct(Page.id)),
            func.count(func.distinct(Chunk.page_id)),
            func.count(Chunk.id),
        )
        .outerjoin(
            Chunk,
            (Chunk.page_id == Page.id)
            & (Chunk.version == Page.current_version)
            & (Chunk.setting == setting),
        )
        .where(Page.status == "active")
        .group_by(Page.site_key)
        .order_by(Page.site_key)
    )
    return [(site, pages, indexed, chunks) for site, pages, indexed, chunks in rows]
