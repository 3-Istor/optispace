"""opening hours: org_settings.open_hour, close_hour, open_days

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Server defaults: the previous release inserts rows without these columns.
    op.add_column("org_settings", sa.Column("open_hour", sa.Integer(), nullable=False, server_default="9"))
    op.add_column("org_settings", sa.Column("close_hour", sa.Integer(), nullable=False, server_default="18"))
    op.add_column("org_settings", sa.Column("open_days", sa.String(), nullable=False, server_default="12345"))


def downgrade() -> None:
    op.drop_column("org_settings", "open_days")
    op.drop_column("org_settings", "close_hour")
    op.drop_column("org_settings", "open_hour")
