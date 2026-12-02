"""calendar: app_user.calendar_url, calendar_provider, feed_token_hash

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable columns: the previous release inserts users without them.
    op.add_column("app_user", sa.Column("calendar_url", sa.Text()))
    op.add_column("app_user", sa.Column("calendar_provider", sa.String()))
    op.add_column("app_user", sa.Column("feed_token_hash", sa.String(64)))
    with op.get_context().autocommit_block():
        op.create_index(
            "uq_app_user_feed_token_hash", "app_user", ["feed_token_hash"], unique=True,
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    op.drop_index("uq_app_user_feed_token_hash", "app_user")
    op.drop_column("app_user", "feed_token_hash")
    op.drop_column("app_user", "calendar_provider")
    op.drop_column("app_user", "calendar_url")
