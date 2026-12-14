"""Dead letters for indexing jobs as well as crawl jobs.

An indexing job (chunk and embed one document version) that fails every
attempt goes to the same dead-letter queue as a failed URL, so an admin
retries both in one place. Such a row has ``kind = 'index'``, the version's
id and no crawl. Existing rows are crawl jobs.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dead_letters",
        sa.Column("kind", sa.String(16), server_default="crawl", nullable=False),
    )
    op.add_column("dead_letters", sa.Column("version_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_dead_letters_version_id_document_versions",
        "dead_letters",
        "document_versions",
        ["version_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint("uq_dead_letters_version_id", "dead_letters", ["version_id"])
    op.alter_column("dead_letters", "crawl_id", nullable=True)
    op.create_check_constraint("ck_dead_letters_kind", "dead_letters", "kind IN ('crawl', 'index')")
    op.create_check_constraint(
        "ck_dead_letters_kind_key",
        "dead_letters",
        "(kind = 'crawl' AND crawl_id IS NOT NULL) OR (kind = 'index' AND version_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.execute("DELETE FROM dead_letters WHERE kind = 'index'")
    op.drop_constraint("ck_dead_letters_kind_key", "dead_letters", type_="check")
    op.drop_constraint("ck_dead_letters_kind", "dead_letters", type_="check")
    op.alter_column("dead_letters", "crawl_id", nullable=False)
    op.drop_constraint("uq_dead_letters_version_id", "dead_letters", type_="unique")
    op.drop_constraint(
        "fk_dead_letters_version_id_document_versions", "dead_letters", type_="foreignkey"
    )
    op.drop_column("dead_letters", "version_id")
    op.drop_column("dead_letters", "kind")
