"""Database tables. The design and its reasons are in docs/phase1/DATA_MODEL.md.

Every table has a natural unique key, so workers can write with
``INSERT ... ON CONFLICT`` and a job that runs twice changes nothing.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Predictable constraint names, so migrations can refer to them.
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

CRAWL_MODES = ("full", "incremental")
CRAWL_STATUSES = ("queued", "running", "finished", "failed")
URL_STATUSES = ("queued", "fetched", "unchanged", "skipped", "failed", "dead")
PAGE_STATUSES = ("active", "removed")
DEAD_LETTER_STATUSES = ("dead", "retried", "resolved")
DEAD_LETTER_KINDS = ("crawl", "index")
ROLES = ("admin", "viewer")

# The embedding model's output size: BAAI/bge-small-en-v1.5 (config.embedding_model).
# A model of another size needs a migration, since the HNSW index needs fixed dimensions.
EMBEDDING_DIMENSIONS = 384
CHUNK_SEARCH_VECTOR = "to_tsvector('english'::regconfig, text)"

SEARCH_VECTOR = (
    "setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(text_content, '')), 'B')"
)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Site(Base):
    __tablename__ = "sites"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    base_url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_one_of("role", ROLES), name="role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = _now()


class Crawl(Base):
    __tablename__ = "crawls"
    __table_args__ = (
        CheckConstraint(_one_of("mode", CRAWL_MODES), name="mode"),
        CheckConstraint(_one_of("status", CRAWL_STATUSES), name="status"),
        CheckConstraint("max_depth >= 0", name="max_depth"),
        Index("ix_crawls_site_key_created_at", "site_key", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    site_key: Mapped[str] = mapped_column(ForeignKey("sites.key"))
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL: the site's configured seeds. A list: custom seeds (a demo, a retry);
    # such a crawl never marks unreached pages as removed (migration 0002).
    seeds: Mapped[list[str] | None] = mapped_column(JSONB)
    # NULL: the site's max_depth. Lower values crawl less deep (migration 0003).
    max_depth: Mapped[int | None] = mapped_column(Integer)


class CrawlUrl(Base):
    """One URL's state inside one crawl. Progress = counts of these by status."""

    __tablename__ = "crawl_urls"
    __table_args__ = (
        CheckConstraint(_one_of("status", URL_STATUSES), name="status"),
        CheckConstraint("depth >= 0", name="depth"),
        Index("ix_crawl_urls_crawl_id_status", "crawl_id", "status"),
    )

    crawl_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("crawls.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str] = mapped_column(Text, primary_key=True)
    depth: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = _now()


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        CheckConstraint(_one_of("status", PAGE_STATUSES), name="status"),
        Index("ix_pages_site_key_status", "site_key", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    site_key: Mapped[str] = mapped_column(ForeignKey("sites.key"))
    url: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    current_version: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    # The show's cover image on the site, from the last fetched copy. Page
    # metadata like the ETag: not part of the versioned content.
    cover_url: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Fetch(Base):
    """Raw data: the HTML, status code and time of one page's fetch in one crawl."""

    __tablename__ = "fetches"
    __table_args__ = (UniqueConstraint("crawl_id", "page_id", name="uq_fetches_crawl_id_page_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_code: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    html: Mapped[str | None] = mapped_column(Text)
    headers: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    elapsed_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)


class DocumentVersion(Base):
    """One cleaned, validated version of a page. Never updated after insert."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("page_id", "version", name="uq_document_versions_page_id_version"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("char_length(content_hash) = 64", name="content_hash"),
        Index("ix_document_versions_search", "search", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"))
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    text_content: Mapped[str] = mapped_column(Text, server_default="")
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(SEARCH_VECTOR, persisted=True))
    crawl_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("crawls.id", ondelete="SET NULL"))
    fetch_id: Mapped[int | None] = mapped_column(ForeignKey("fetches.id", ondelete="SET NULL"))
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Link(Base):
    """A link on one version of a page: source (the version), target URL, link text."""

    __tablename__ = "links"
    __table_args__ = (Index("ix_links_target_url", "target_url"),)

    version_id: Mapped[int] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_url: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, server_default="")
    nofollow: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Inside the site's `follow` selectors: a 304 re-crawl follows the same links.
    followable: Mapped[bool] = mapped_column(Boolean, server_default="true")


class DeadLetter(Base):
    """A job that failed every attempt. Admins can retry it.

    ``kind`` says which: ``crawl`` (a URL in a crawl, keyed on crawl and URL)
    or ``index`` (chunking and embedding one document version, keyed on the
    version; ``crawl_id`` is empty and ``url`` is the page's).
    """

    __tablename__ = "dead_letters"
    __table_args__ = (
        UniqueConstraint("crawl_id", "url", name="uq_dead_letters_crawl_id_url"),
        UniqueConstraint("version_id", name="uq_dead_letters_version_id"),
        CheckConstraint(_one_of("status", DEAD_LETTER_STATUSES), name="status"),
        CheckConstraint(_one_of("kind", DEAD_LETTER_KINDS), name="kind"),
        CheckConstraint(
            "(kind = 'crawl' AND crawl_id IS NOT NULL) "
            "OR (kind = 'index' AND version_id IS NOT NULL)",
            name="kind_key",
        ),
        Index("ix_dead_letters_status_failed_at", "status", "failed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), server_default="crawl")
    crawl_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    version_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE")
    )
    site_key: Mapped[str] = mapped_column(ForeignKey("sites.key"))
    url: Mapped[str] = mapped_column(Text)
    depth: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer)
    last_error: Mapped[str] = mapped_column(Text)
    last_status: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), server_default="dead")
    failed_at: Mapped[datetime] = _now()
    retried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelCall(Base):
    """One call to a language or embedding model, for the cost report (ai/ledger.py).

    Append-only: a call is a fact that happened, failed or not, so a job that
    runs twice records two calls. That is the truth about quota and cost.
    """

    __tablename__ = "model_calls"
    __table_args__ = (Index("ix_model_calls_purpose_called_at", "purpose", "called_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    called_at: Mapped[datetime] = _now()
    provider: Mapped[str] = mapped_column(String(32))  # gemini, groq, local, ...
    model: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(String(64))  # embed:chunks, extract, answer, ...
    items: Mapped[int] = mapped_column(Integer, server_default="1")
    tokens_in: Mapped[int] = mapped_column(Integer, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    elapsed_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text)


class Chunk(Base):
    """One retrievable piece of one document version, with its embedding (Phase 2).

    A version is chunked once per chunking setting; ``(version_id, setting,
    position)`` is the natural key, so an indexing job that runs twice writes
    nothing new. Source details are copied in so a search result can cite its
    page without a join: URL, site, version number and heading path.
    """

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint(
            "version_id", "setting", "position", name="uq_chunks_version_id_setting_position"
        ),
        CheckConstraint("char_length(content_hash) = 64", name="content_hash"),
        CheckConstraint("position >= 0", name="position"),
        Index("ix_chunks_page_id", "page_id"),
        Index("ix_chunks_search", "search", postgresql_using="gin"),
        Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"))
    version: Mapped[int] = mapped_column(Integer)
    site_key: Mapped[str] = mapped_column(ForeignKey("sites.key"))
    url: Mapped[str] = mapped_column(Text)
    setting: Mapped[str] = mapped_column(String(32))  # the chunking setting, e.g. small, large
    position: Mapped[int] = mapped_column(Integer)  # order within the version
    heading_path: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    text: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))  # of the text; the embedding cache key
    embedding_model: Mapped[str] = mapped_column(Text)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(CHUNK_SEARCH_VECTOR, persisted=True))
    created_at: Mapped[datetime] = _now()


class EmbeddingCache(Base):
    """An embedding already computed for a text, so the same text is never embedded twice.

    Keyed on the model and the text's hash: a chunk that comes out the same in
    a new version reuses its vector. No fixed size, since it is keyed by model.
    """

    __tablename__ = "embedding_cache"

    model: Mapped[str] = mapped_column(Text, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    embedding: Mapped[Any] = mapped_column(Vector())
    created_at: Mapped[datetime] = _now()


# ------------------------------------------------------------ knowledge graph
# The ontology is graph/ontology.md; graph/ontology.py holds the same types
# for code. The CHECK constraints keep any other type out of the tables.
KG_NODE_TYPES = ("Anime", "Franchise", "Studio", "Person", "Genre", "Season")
KG_EDGE_TYPES = (
    "RELATED_TO",
    "PART_OF",
    "CREATED",
    "WORKED_ON",
    "PRODUCED_BY",
    "AIRED_IN",
    "HAS_GENRE",
    "LINKS_TO",  # G9: a link between two stored pages, between their subjects
)


class KgNode(Base):
    """An entity. ``key`` is the identity rule's output, so ``(type, key)`` is unique:
    two mentions with the same key are the same node."""

    __tablename__ = "kg_node"
    __table_args__ = (
        UniqueConstraint("type", "key", name="uq_kg_node_type_key"),
        CheckConstraint(_one_of("type", KG_NODE_TYPES), name="type"),
        Index(
            "ix_kg_node_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)  # display name: the first name it was found under
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    # The name's embedding, to find a question's entities by meaning (G7).
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    created_at: Mapped[datetime] = _now()


class KgAlias(Base):
    """A name a node was found under, as written, and its normalized form."""

    __tablename__ = "kg_alias"
    __table_args__ = (
        UniqueConstraint("node_id", "alias", name="uq_kg_alias_node_id_alias"),
        Index("ix_kg_alias_normalized", "normalized"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("kg_node.id", ondelete="CASCADE"))
    alias: Mapped[str] = mapped_column(Text)
    normalized: Mapped[str] = mapped_column(Text)
    site_key: Mapped[str | None] = mapped_column(ForeignKey("sites.key"))
    # Which identity rule put this name on this node: "key" (same key), "source"
    # (the page gives it as another name), "alias", "yearless", "looser-title", ...
    rule: Mapped[str] = mapped_column(String(32), server_default="key")


class KgEdge(Base):
    """A typed relation. ``qualifier`` is the edge's ``kind`` or ``role`` ('' if it has none)."""

    __tablename__ = "kg_edge"
    __table_args__ = (
        UniqueConstraint(
            "type", "source_id", "target_id", "qualifier", name="uq_kg_edge_type_source_target"
        ),
        CheckConstraint(_one_of("type", KG_EDGE_TYPES), name="type"),
        CheckConstraint("source_id <> target_id", name="not_self"),
        Index("ix_kg_edge_source_id", "source_id"),
        Index("ix_kg_edge_target_id", "target_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[int] = mapped_column(ForeignKey("kg_node.id", ondelete="CASCADE"))
    target_id: Mapped[int] = mapped_column(ForeignKey("kg_node.id", ondelete="CASCADE"))
    qualifier: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = _now()


class KgEvidence(Base):
    """Why a node or an edge exists: a document version, its URL, the chunk
    (LLM facts) or field (selector facts), and the supporting text.

    Exactly one of ``node_id`` and ``edge_id`` is set. ``fingerprint`` hashes
    what the row says, so storing the same evidence twice changes nothing.
    A fact whose last evidence is deleted is deleted too (graph/store.py).
    """

    __tablename__ = "kg_evidence"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_kg_evidence_fingerprint"),
        CheckConstraint("(node_id IS NULL) <> (edge_id IS NULL)", name="one_target"),
        CheckConstraint("source IN ('selector', 'llm')", name="source"),
        CheckConstraint("char_length(fingerprint) = 64", name="fingerprint"),
        Index("ix_kg_evidence_node_id", "node_id"),
        Index("ix_kg_evidence_edge_id", "edge_id"),
        Index("ix_kg_evidence_page_id", "page_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    node_id: Mapped[int | None] = mapped_column(ForeignKey("kg_node.id", ondelete="CASCADE"))
    edge_id: Mapped[int | None] = mapped_column(ForeignKey("kg_edge.id", ondelete="CASCADE"))
    version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"))
    url: Mapped[str] = mapped_column(Text)
    # SET NULL: re-chunking a page must not drop evidence before its graph job re-extracts.
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    field: Mapped[str | None] = mapped_column(Text)  # the selector field, for selector facts
    span: Mapped[str] = mapped_column(Text)  # the supporting text, found in the chunk or field
    source: Mapped[str] = mapped_column(String(16))  # selector or llm
    extractor: Mapped[str] = mapped_column(Text)  # "selector" or provider:model
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _now()


class KgRejection(Base):
    """An LLM extraction answer, or part of one, that failed validation (G4)."""

    __tablename__ = "kg_rejections"
    __table_args__ = (Index("ix_kg_rejections_version_id", "version_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL")
    )
    chunk_hash: Mapped[str | None] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(32))  # bad_json, unknown_type, direction, span, ...
    detail: Mapped[str] = mapped_column(Text)
    raw: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class KgExtractionCache(Base):
    """A chunk's validated extraction, so the same text is never sent twice
    to the same model with the same prompt."""

    __tablename__ = "kg_extraction_cache"

    model: Mapped[str] = mapped_column(Text, primary_key=True)
    prompt_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()


class KgCommunity(Base):
    """A group of nodes more connected to each other than to the rest (C4,
    graph/communities.py), and its report: a title, a summary and findings
    written by the ``summarize`` model from the facts SQL computed (``facts``).

    ``facts_hash`` lets a rebuild keep a report whose facts did not change.
    ``page_id`` is the central work's page, which the report is cited as.
    """

    __tablename__ = "kg_community"
    __table_args__ = (
        Index("ix_kg_community_central_node_id", "central_node_id"),
        Index("ix_kg_community_page_id", "page_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)  # 1 = the largest
    size: Mapped[int] = mapped_column(Integer)
    central_node_id: Mapped[int | None] = mapped_column(
        ForeignKey("kg_node.id", ondelete="SET NULL")
    )
    page_id: Mapped[int | None] = mapped_column(ForeignKey("pages.id", ondelete="SET NULL"))
    facts: Mapped[str] = mapped_column(Text)
    facts_hash: Mapped[str] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    model: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    built_at: Mapped[datetime] = _now()


class KgCommunityMember(Base):
    """A node of a community (each node is in one community at most)."""

    __tablename__ = "kg_community_member"
    __table_args__ = (Index("ix_kg_community_member_node_id", "node_id"),)

    community_id: Mapped[int] = mapped_column(
        ForeignKey("kg_community.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[int] = mapped_column(
        ForeignKey("kg_node.id", ondelete="CASCADE"), primary_key=True
    )
