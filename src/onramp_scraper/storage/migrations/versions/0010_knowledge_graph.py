"""Knowledge graph (Part C, Track 1): nodes, aliases, edges, evidence,
rejected extractions and the extraction cache.

The types are fixed by graph/ontology.md and enforced by CHECK constraints.
Every node and edge is backed by ``kg_evidence`` rows, each pointing at a
document version and either the chunk (LLM facts) or the field (selector
facts) it came from; exactly one of ``node_id`` and ``edge_id`` is set.

Revision ID: 0010
Revises: 0009
"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels = None
depends_on = None

DIMENSIONS = 384
NODE_TYPES = "type IN ('Anime', 'Franchise', 'Studio', 'Person', 'Genre', 'Season')"
EDGE_TYPES = (
    "type IN ('RELATED_TO', 'PART_OF', 'CREATED', 'WORKED_ON', 'PRODUCED_BY', 'AIRED_IN',"
    " 'HAS_GENRE', 'LINKS_TO')"
)


def _now() -> "sa.Column[datetime]":
    return sa.Column[datetime](
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "kg_node",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "properties",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        _now(),
        sa.PrimaryKeyConstraint("id", name="pk_kg_node"),
        sa.UniqueConstraint("type", "key", name="uq_kg_node_type_key"),
        sa.CheckConstraint(NODE_TYPES, name="ck_kg_node_type"),
    )
    op.create_index(
        "ix_kg_node_embedding",
        "kg_node",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "kg_alias",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("node_id", sa.BigInteger(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("normalized", sa.Text(), nullable=False),
        sa.Column("site_key", sa.String(64), nullable=True),
        sa.Column("rule", sa.String(32), server_default="key", nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_kg_alias"),
        sa.ForeignKeyConstraint(
            ["node_id"], ["kg_node.id"], name="fk_kg_alias_node_id_kg_node", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["site_key"], ["sites.key"], name="fk_kg_alias_site_key_sites"),
        sa.UniqueConstraint("node_id", "alias", name="uq_kg_alias_node_id_alias"),
    )
    op.create_index("ix_kg_alias_normalized", "kg_alias", ["normalized"])
    op.create_table(
        "kg_edge",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("source_id", sa.BigInteger(), nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=False),
        sa.Column("qualifier", sa.Text(), server_default="", nullable=False),
        _now(),
        sa.PrimaryKeyConstraint("id", name="pk_kg_edge"),
        sa.ForeignKeyConstraint(
            ["source_id"], ["kg_node.id"], name="fk_kg_edge_source_id_kg_node", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["kg_node.id"], name="fk_kg_edge_target_id_kg_node", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "type", "source_id", "target_id", "qualifier", name="uq_kg_edge_type_source_target"
        ),
        sa.CheckConstraint(EDGE_TYPES, name="ck_kg_edge_type"),
        sa.CheckConstraint("source_id <> target_id", name="ck_kg_edge_not_self"),
    )
    op.create_index("ix_kg_edge_source_id", "kg_edge", ["source_id"])
    op.create_index("ix_kg_edge_target_id", "kg_edge", ["target_id"])
    op.create_table(
        "kg_evidence",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("node_id", sa.BigInteger(), nullable=True),
        sa.Column("edge_id", sa.BigInteger(), nullable=True),
        sa.Column("version_id", sa.BigInteger(), nullable=False),
        sa.Column("page_id", sa.BigInteger(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("chunk_id", sa.BigInteger(), nullable=True),
        sa.Column("field", sa.Text(), nullable=True),
        sa.Column("span", sa.Text(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("extractor", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        _now(),
        sa.PrimaryKeyConstraint("id", name="pk_kg_evidence"),
        sa.ForeignKeyConstraint(
            ["node_id"], ["kg_node.id"], name="fk_kg_evidence_node_id_kg_node", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["edge_id"], ["kg_edge.id"], name="fk_kg_evidence_edge_id_kg_edge", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name="fk_kg_evidence_version_id_document_versions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], name="fk_kg_evidence_page_id_pages"),
        sa.ForeignKeyConstraint(
            ["chunk_id"], ["chunks.id"], name="fk_kg_evidence_chunk_id_chunks", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("fingerprint", name="uq_kg_evidence_fingerprint"),
        sa.CheckConstraint(
            "(node_id IS NULL) <> (edge_id IS NULL)", name="ck_kg_evidence_one_target"
        ),
        sa.CheckConstraint("source IN ('selector', 'llm')", name="ck_kg_evidence_source"),
        sa.CheckConstraint("char_length(fingerprint) = 64", name="ck_kg_evidence_fingerprint"),
    )
    op.create_index("ix_kg_evidence_node_id", "kg_evidence", ["node_id"])
    op.create_index("ix_kg_evidence_edge_id", "kg_evidence", ["edge_id"])
    op.create_index("ix_kg_evidence_page_id", "kg_evidence", ["page_id"])
    op.create_table(
        "kg_rejections",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("version_id", sa.BigInteger(), nullable=True),
        sa.Column("chunk_hash", sa.String(64), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("raw", sa.Text(), nullable=True),
        _now(),
        sa.PrimaryKeyConstraint("id", name="pk_kg_rejections"),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name="fk_kg_rejections_version_id_document_versions",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_kg_rejections_version_id", "kg_rejections", ["version_id"])
    op.create_table(
        "kg_extraction_cache",
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _now(),
        sa.PrimaryKeyConstraint(
            "model", "prompt_version", "content_hash", name="pk_kg_extraction_cache"
        ),
    )


def downgrade() -> None:
    op.drop_table("kg_extraction_cache")
    op.drop_table("kg_rejections")
    op.drop_table("kg_evidence")
    op.drop_table("kg_edge")
    op.drop_table("kg_alias")
    op.drop_table("kg_node")
