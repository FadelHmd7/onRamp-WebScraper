"""Graph communities and their reports (C4, GraphRAG global search).

``kg_community`` holds one row per community found by Louvain over the work
and people edges, with the facts SQL computed for it and the report the
``summarize`` model wrote from them; ``kg_community_member`` maps nodes to it.
Both are rebuilt as a whole by ``graph.cli communities``.

Revision ID: 0011
Revises: 0010
"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels = None
depends_on = None

DIMENSIONS = 384


def upgrade() -> None:
    op.create_table(
        "kg_community",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("central_node_id", sa.BigInteger(), nullable=True),
        sa.Column("page_id", sa.BigInteger(), nullable=True),
        sa.Column("facts", sa.Text(), nullable=False),
        sa.Column("facts_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "findings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("embedding", Vector(DIMENSIONS), nullable=True),
        sa.Column[datetime](
            "built_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_kg_community"),
        sa.ForeignKeyConstraint(
            ["central_node_id"],
            ["kg_node.id"],
            name="fk_kg_community_central_node_id_kg_node",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["page_id"], ["pages.id"], name="fk_kg_community_page_id_pages", ondelete="SET NULL"
        ),
    )
    op.create_index("ix_kg_community_central_node_id", "kg_community", ["central_node_id"])
    op.create_index("ix_kg_community_page_id", "kg_community", ["page_id"])
    op.create_table(
        "kg_community_member",
        sa.Column("community_id", sa.BigInteger(), nullable=False),
        sa.Column("node_id", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("community_id", "node_id", name="pk_kg_community_member"),
        sa.ForeignKeyConstraint(
            ["community_id"],
            ["kg_community.id"],
            name="fk_kg_community_member_community_id_kg_community",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["node_id"],
            ["kg_node.id"],
            name="fk_kg_community_member_node_id_kg_node",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_kg_community_member_node_id", "kg_community_member", ["node_id"])


def downgrade() -> None:
    op.drop_table("kg_community_member")
    op.drop_table("kg_community")
