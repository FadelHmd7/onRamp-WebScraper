"""Remember each page's cover image URL.

Kept on ``pages``, beside the ETag, and not in the versioned content: adding
it must not give every stored page a new version. Pages stored before this
migration are filled in from their saved HTML by
``python -m onramp_scraper.storage.covers``.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("cover_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("pages", "cover_url")
