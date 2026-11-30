"""Immutable FM reports and append-only review decisions.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("usage_report",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization", sa.String(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("pdf", sa.LargeBinary(), nullable=False))
    op.create_table("report_decision",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("report_id", sa.Uuid(), sa.ForeignKey("usage_report.id"), nullable=False),
        sa.Column("action_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("author_name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    indexes = [("ix_usage_report_org_created", "usage_report", ["organization", "created_at", "id"]),
               ("ix_report_decision_report_id", "report_decision", ["report_id", "id"])]
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for name, table, columns in indexes:
                op.create_index(name, table, columns, postgresql_concurrently=True)
    else:
        for name, table, columns in indexes:
            op.create_index(name, table, columns)


def downgrade():
    op.drop_table("report_decision")
    op.drop_table("usage_report")
