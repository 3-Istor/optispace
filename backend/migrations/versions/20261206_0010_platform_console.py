"""Platform console: company, subscription, app_user.last_seen_at (additive)."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("company",
        sa.Column("organization", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("signed_on", sa.Date(), nullable=False),
        sa.Column("renewal_on", sa.Date()),
        sa.Column("price_locked_until", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("subscription",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization", sa.String(), sa.ForeignKey("company.organization"), nullable=False),
        sa.Column("plan", sa.String(), nullable=False),
        sa.Column("rooms", sa.Integer(), nullable=False),
        sa.Column("room_price_cents", sa.Integer(), nullable=False),
        sa.Column("one_off_cents", sa.Integer(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date()))
    op.create_index("ix_subscription_organization", "subscription", ["organization"])
    op.add_column("app_user", sa.Column("last_seen_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("app_user", "last_seen_at")
    op.drop_table("subscription")
    op.drop_table("company")
