"""Add macro data foundation tables.

Revision ID: 20260613_0012
Revises: 20260613_0011
Create Date: 2026-06-13
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260613_0012"
down_revision = "20260613_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "macro_data_series",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_key", sa.String(length=64), nullable=False),
        sa.Column("series_name", sa.String(length=128), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("frequency", sa.String(length=16), nullable=False),
        sa.Column("source_key", sa.String(length=32), nullable=False),
        sa.Column("source_symbol", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_data_date", sa.DateTime(timezone=False), nullable=True),
        sa.Column("last_ingested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_key", name="uq_macro_data_series_key"),
    )
    op.create_index("ix_macro_data_series_series_key", "macro_data_series", ["series_key"], unique=False)

    op.create_table(
        "macro_data_points",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("data_date", sa.DateTime(timezone=False), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["macro_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_id", "data_date", name="uq_macro_data_points_series_date"),
    )
    op.create_index("ix_macro_data_points_data_date", "macro_data_points", ["data_date"], unique=False)
    op.create_index("ix_macro_data_points_series_id", "macro_data_points", ["series_id"], unique=False)

    op.create_table(
        "macro_data_ingestion_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("series_key", sa.String(length=64), nullable=False),
        sa.Column("source_key", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows_inserted", sa.Integer(), nullable=False),
        sa.Column("rows_updated", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["macro_data_series.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_macro_data_ingestion_runs_series_id", "macro_data_ingestion_runs", ["series_id"], unique=False)
    op.create_index("ix_macro_data_ingestion_runs_series_key", "macro_data_ingestion_runs", ["series_key"], unique=False)
    op.create_index("ix_macro_data_ingestion_runs_status", "macro_data_ingestion_runs", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_macro_data_ingestion_runs_status", table_name="macro_data_ingestion_runs")
    op.drop_index("ix_macro_data_ingestion_runs_series_key", table_name="macro_data_ingestion_runs")
    op.drop_index("ix_macro_data_ingestion_runs_series_id", table_name="macro_data_ingestion_runs")
    op.drop_table("macro_data_ingestion_runs")

    op.drop_index("ix_macro_data_points_series_id", table_name="macro_data_points")
    op.drop_index("ix_macro_data_points_data_date", table_name="macro_data_points")
    op.drop_table("macro_data_points")

    op.drop_index("ix_macro_data_series_series_key", table_name="macro_data_series")
    op.drop_table("macro_data_series")
