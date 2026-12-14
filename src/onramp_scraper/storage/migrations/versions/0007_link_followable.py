"""Remember which links lie inside a site's ``follow`` selectors.

A site can limit link following to parts of its pages (aniSearch: a show's
"Relations" box). A 304 re-crawl follows the stored links of a page, so the
decision is stored with each link. Existing rows had no such limit: true.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "links", sa.Column("followable", sa.Boolean(), server_default="true", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("links", "followable")
