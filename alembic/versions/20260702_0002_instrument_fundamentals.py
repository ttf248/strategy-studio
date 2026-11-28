"""Add instrument profile and fundamentals tables.

Revision ID: 20260702_0002
Revises: 20260702_0001
Create Date: 2026-07-02

把 Yahoo 等外部渠道的标的基础资料、估值快照、财务三表、持有人结构和事件
从 K 线下载链路中拆出来，作为独立可配置任务写入独立表。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260702_0002"
down_revision = "20260702_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "instrument_profiles",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.Integer(), nullable=False),
        sa.Column("alias_id", sa.Integer(), nullable=True),
        sa.Column("short_name", sa.String(length=256), nullable=False),
        sa.Column("long_name", sa.String(length=256), nullable=False),
        sa.Column("display_name", sa.String(length=256), nullable=False),
        sa.Column("quote_type", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("full_exchange_name", sa.String(length=128), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("country", sa.String(length=64), nullable=False),
        sa.Column("sector", sa.String(length=128), nullable=False),
        sa.Column("industry", sa.String(length=128), nullable=False),
        sa.Column("website", sa.String(length=512), nullable=False),
        sa.Column("business_summary", sa.Text(), nullable=False),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alias_id"], ["instrument_aliases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["provider_id"], ["data_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id", "instrument_id", name="uq_instrument_profiles_provider_instrument"),
    )
    op.create_index("ix_instrument_profiles_instrument_id", "instrument_profiles", ["instrument_id"])
    op.create_index("ix_instrument_profiles_provider_fetched", "instrument_profiles", ["provider_id", "fetched_at"])
    op.create_index("ix_instrument_profiles_sector_industry", "instrument_profiles", ["sector", "industry"])
    op.create_index("ix_instrument_profiles_alias_id", "instrument_profiles", ["alias_id"])
    op.create_index("ix_instrument_profiles_fetched_at", "instrument_profiles", ["fetched_at"])

    op.create_table(
        "instrument_quote_metrics",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.Integer(), nullable=False),
        sa.Column("alias_id", sa.Integer(), nullable=True),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("market_cap", sa.Float(), nullable=True),
        sa.Column("shares", sa.Float(), nullable=True),
        sa.Column("trailing_pe", sa.Float(), nullable=True),
        sa.Column("forward_pe", sa.Float(), nullable=True),
        sa.Column("dividend_yield", sa.Float(), nullable=True),
        sa.Column("beta", sa.Float(), nullable=True),
        sa.Column("fifty_two_week_high", sa.Float(), nullable=True),
        sa.Column("fifty_two_week_low", sa.Float(), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alias_id"], ["instrument_aliases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["provider_id"], ["data_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id", "instrument_id", "as_of_date", name="uq_instrument_quote_metrics_scope"),
    )
    op.create_index("ix_instrument_quote_metrics_instrument_date", "instrument_quote_metrics", ["instrument_id", "as_of_date"])
    op.create_index("ix_instrument_quote_metrics_instrument_id", "instrument_quote_metrics", ["instrument_id"])
    op.create_index("ix_instrument_quote_metrics_provider_id", "instrument_quote_metrics", ["provider_id"])
    op.create_index("ix_instrument_quote_metrics_alias_id", "instrument_quote_metrics", ["alias_id"])
    op.create_index("ix_instrument_quote_metrics_fetched_at", "instrument_quote_metrics", ["fetched_at"])

    op.create_table(
        "instrument_financial_statements",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.Integer(), nullable=False),
        sa.Column("alias_id", sa.Integer(), nullable=True),
        sa.Column("statement_type", sa.String(length=32), nullable=False),
        sa.Column("period_type", sa.String(length=16), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("line_item", sa.String(length=128), nullable=False),
        sa.Column("raw_label", sa.String(length=256), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alias_id"], ["instrument_aliases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["provider_id"], ["data_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider_id",
            "instrument_id",
            "statement_type",
            "period_type",
            "period_end",
            "line_item",
            name="uq_instrument_financial_statement_line",
        ),
    )
    op.create_index(
        "ix_instrument_financial_statement_lookup",
        "instrument_financial_statements",
        ["instrument_id", "statement_type", "period_type", "period_end"],
    )
    op.create_index("ix_instrument_financial_statements_instrument_id", "instrument_financial_statements", ["instrument_id"])
    op.create_index("ix_instrument_financial_statements_provider_id", "instrument_financial_statements", ["provider_id"])
    op.create_index("ix_instrument_financial_statements_alias_id", "instrument_financial_statements", ["alias_id"])
    op.create_index("ix_instrument_financial_statements_fetched_at", "instrument_financial_statements", ["fetched_at"])

    op.create_table(
        "instrument_holder_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.Integer(), nullable=False),
        sa.Column("alias_id", sa.Integer(), nullable=True),
        sa.Column("holder_type", sa.String(length=32), nullable=False),
        sa.Column("holder_name", sa.String(length=256), nullable=False),
        sa.Column("pct_held", sa.Float(), nullable=True),
        sa.Column("shares", sa.Float(), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("reported_at", sa.Date(), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alias_id"], ["instrument_aliases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["provider_id"], ["data_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_instrument_holder_snapshots_lookup", "instrument_holder_snapshots", ["instrument_id", "holder_type", "reported_at"])
    op.create_index("ix_instrument_holder_snapshots_instrument_id", "instrument_holder_snapshots", ["instrument_id"])
    op.create_index("ix_instrument_holder_snapshots_provider_id", "instrument_holder_snapshots", ["provider_id"])
    op.create_index("ix_instrument_holder_snapshots_alias_id", "instrument_holder_snapshots", ["alias_id"])
    op.create_index("ix_instrument_holder_snapshots_fetched_at", "instrument_holder_snapshots", ["fetched_at"])

    op.create_table(
        "instrument_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.Integer(), nullable=False),
        sa.Column("alias_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alias_id"], ["instrument_aliases.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["provider_id"], ["data_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id", "instrument_id", "event_type", "event_date", "event_key", name="uq_instrument_events_scope"),
    )
    op.create_index("ix_instrument_events_lookup", "instrument_events", ["instrument_id", "event_type", "event_date"])
    op.create_index("ix_instrument_events_instrument_id", "instrument_events", ["instrument_id"])
    op.create_index("ix_instrument_events_provider_id", "instrument_events", ["provider_id"])
    op.create_index("ix_instrument_events_alias_id", "instrument_events", ["alias_id"])
    op.create_index("ix_instrument_events_fetched_at", "instrument_events", ["fetched_at"])


def downgrade() -> None:
    op.drop_index("ix_instrument_events_fetched_at", table_name="instrument_events")
    op.drop_index("ix_instrument_events_alias_id", table_name="instrument_events")
    op.drop_index("ix_instrument_events_provider_id", table_name="instrument_events")
    op.drop_index("ix_instrument_events_instrument_id", table_name="instrument_events")
    op.drop_index("ix_instrument_events_lookup", table_name="instrument_events")
    op.drop_table("instrument_events")

    op.drop_index("ix_instrument_holder_snapshots_fetched_at", table_name="instrument_holder_snapshots")
    op.drop_index("ix_instrument_holder_snapshots_alias_id", table_name="instrument_holder_snapshots")
    op.drop_index("ix_instrument_holder_snapshots_provider_id", table_name="instrument_holder_snapshots")
    op.drop_index("ix_instrument_holder_snapshots_instrument_id", table_name="instrument_holder_snapshots")
    op.drop_index("ix_instrument_holder_snapshots_lookup", table_name="instrument_holder_snapshots")
    op.drop_table("instrument_holder_snapshots")

    op.drop_index("ix_instrument_financial_statements_fetched_at", table_name="instrument_financial_statements")
    op.drop_index("ix_instrument_financial_statements_alias_id", table_name="instrument_financial_statements")
    op.drop_index("ix_instrument_financial_statements_provider_id", table_name="instrument_financial_statements")
    op.drop_index("ix_instrument_financial_statements_instrument_id", table_name="instrument_financial_statements")
    op.drop_index("ix_instrument_financial_statement_lookup", table_name="instrument_financial_statements")
    op.drop_table("instrument_financial_statements")

    op.drop_index("ix_instrument_quote_metrics_fetched_at", table_name="instrument_quote_metrics")
    op.drop_index("ix_instrument_quote_metrics_alias_id", table_name="instrument_quote_metrics")
    op.drop_index("ix_instrument_quote_metrics_provider_id", table_name="instrument_quote_metrics")
    op.drop_index("ix_instrument_quote_metrics_instrument_id", table_name="instrument_quote_metrics")
    op.drop_index("ix_instrument_quote_metrics_instrument_date", table_name="instrument_quote_metrics")
    op.drop_table("instrument_quote_metrics")

    op.drop_index("ix_instrument_profiles_fetched_at", table_name="instrument_profiles")
    op.drop_index("ix_instrument_profiles_alias_id", table_name="instrument_profiles")
    op.drop_index("ix_instrument_profiles_sector_industry", table_name="instrument_profiles")
    op.drop_index("ix_instrument_profiles_provider_fetched", table_name="instrument_profiles")
    op.drop_index("ix_instrument_profiles_instrument_id", table_name="instrument_profiles")
    op.drop_table("instrument_profiles")
