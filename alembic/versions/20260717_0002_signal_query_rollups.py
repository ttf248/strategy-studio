"""Add Signals search indexes and long-range PnL rollups.

Revision ID: 20260717_0002
Revises: 20260717_0001

``signal_segment_daily_pnl`` remains the source of truth for daily curves.
This revision adds weekly/monthly lossless rollups for chart resolutions that
would otherwise make the API aggregate millions of daily rows.  A statement
level trigger maintains the rollups for every subsequent COPY/INSERT made by
the read-model rebuild pipeline.  Historical rows are intentionally backfilled
by ``tools/backfill_signal_pnl_rollups.py`` outside the Alembic transaction.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260717_0002"
down_revision = "20260717_0001"
branch_labels = None
depends_on = None


_ROLLUP_FUNCTION = """
CREATE OR REPLACE FUNCTION refresh_signal_segment_pnl_rollups()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO signal_segment_pnl_rollups (
        bucket_kind, segment_id, bucket_date, currency,
        pnl_delta, return_delta, entry_count, exit_count, buy_count, sell_count,
        data_version
    )
    SELECT
        bucket.bucket_kind,
        source.segment_id,
        bucket.bucket_date,
        source.currency,
        SUM(source.pnl_delta),
        SUM(source.return_delta),
        SUM(source.entry_count),
        SUM(source.exit_count),
        SUM(source.buy_count),
        SUM(source.sell_count),
        MAX(source.data_version)
    FROM new_daily_pnl AS source
    CROSS JOIN LATERAL (
        VALUES
            ('weekly'::varchar(8), date_trunc('week', source.trade_date)::date),
            ('monthly'::varchar(8), date_trunc('month', source.trade_date)::date)
    ) AS bucket(bucket_kind, bucket_date)
    GROUP BY bucket.bucket_kind, source.segment_id, bucket.bucket_date, source.currency
    ON CONFLICT (bucket_kind, segment_id, bucket_date, currency)
    DO UPDATE SET
        pnl_delta = signal_segment_pnl_rollups.pnl_delta + EXCLUDED.pnl_delta,
        return_delta = signal_segment_pnl_rollups.return_delta + EXCLUDED.return_delta,
        entry_count = signal_segment_pnl_rollups.entry_count + EXCLUDED.entry_count,
        exit_count = signal_segment_pnl_rollups.exit_count + EXCLUDED.exit_count,
        buy_count = signal_segment_pnl_rollups.buy_count + EXCLUDED.buy_count,
        sell_count = signal_segment_pnl_rollups.sell_count + EXCLUDED.sell_count,
        data_version = GREATEST(signal_segment_pnl_rollups.data_version, EXCLUDED.data_version);
    RETURN NULL;
END;
$$;
"""


_AGGREGATE_FUNCTION = """
CREATE OR REPLACE FUNCTION aggregate_signal_segment_pnl(
    p_segment_ids integer[],
    p_bucket_kind varchar(8) DEFAULT 'daily'
)
RETURNS TABLE (
    bucket_date date,
    currency varchar(8),
    pnl_delta double precision,
    return_delta double precision,
    entry_count bigint,
    exit_count bigint,
    buy_count bigint,
    sell_count bigint
)
LANGUAGE sql
STABLE
PARALLEL SAFE
AS $$
    SELECT
        d.trade_date AS bucket_date, d.currency,
        SUM(d.pnl_delta)::double precision, SUM(d.return_delta)::double precision,
        SUM(d.entry_count)::bigint, SUM(d.exit_count)::bigint,
        SUM(d.buy_count)::bigint, SUM(d.sell_count)::bigint
    FROM signal_segment_daily_pnl AS d
    JOIN (
        SELECT DISTINCT unnest(p_segment_ids) AS segment_id
    ) AS requested ON requested.segment_id = d.segment_id
    WHERE p_bucket_kind = 'daily'
    GROUP BY d.trade_date, d.currency

    UNION ALL

    SELECT
        r.bucket_date, r.currency,
        SUM(r.pnl_delta)::double precision, SUM(r.return_delta)::double precision,
        SUM(r.entry_count)::bigint, SUM(r.exit_count)::bigint,
        SUM(r.buy_count)::bigint, SUM(r.sell_count)::bigint
    FROM signal_segment_pnl_rollups AS r
    JOIN (
        SELECT DISTINCT unnest(p_segment_ids) AS segment_id
    ) AS requested ON requested.segment_id = r.segment_id
    WHERE r.bucket_kind = p_bucket_kind
      AND p_bucket_kind IN ('weekly', 'monthly')
    GROUP BY r.bucket_date, r.currency
    ORDER BY bucket_date, currency;
$$;
"""


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # Production uses PostgreSQL-specific JSONB/COPY; test SQLite does not
        # run Alembic migrations.
        return

    op.create_table(
        "signal_segment_pnl_rollups",
        sa.Column("bucket_kind", sa.String(8), nullable=False),
        sa.Column("segment_id", sa.Integer(), nullable=False),
        sa.Column("bucket_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default=""),
        sa.Column("pnl_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("return_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("buy_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sell_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("data_version", sa.BIGINT(), nullable=False, server_default="0"),
        sa.CheckConstraint("bucket_kind IN ('weekly', 'monthly')", name="ck_signal_segment_pnl_rollup_kind"),
        sa.ForeignKeyConstraint(["segment_id"], ["signal_segment_read_models.segment_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("bucket_kind", "segment_id", "bucket_date", "currency"),
    )
    op.create_index(
        "ix_signal_segment_pnl_rollups_lookup",
        "signal_segment_pnl_rollups",
        ["bucket_kind", "segment_id", "bucket_date"],
    )
    op.create_table(
        "signal_segment_pnl_rollup_backfill_state",
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_daily_row_count", sa.BIGINT(), nullable=False),
        sa.Column("rollup_row_count", sa.BIGINT(), nullable=False),
        sa.PrimaryKeyConstraint("series_id"),
    )

    # COPY of a series invokes one grouped UPSERT, not one aggregation per row.
    op.execute(sa.text(_ROLLUP_FUNCTION))
    op.execute(sa.text("""
        CREATE TRIGGER trg_signal_segment_daily_pnl_rollups_insert
        AFTER INSERT ON signal_segment_daily_pnl
        REFERENCING NEW TABLE AS new_daily_pnl
        FOR EACH STATEMENT EXECUTE FUNCTION refresh_signal_segment_pnl_rollups()
    """))
    op.execute(sa.text(_AGGREGATE_FUNCTION))

    # The existing indexes start with signal_key.  They do not cover the common
    # all-signal/date request or market/sector/status-only predicates.
    with op.get_context().autocommit_block():
        op.execute(sa.text("""
            CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_signal_segment_read_search_date_cover
            ON signal_segment_read_models (start_date DESC, segment_id DESC)
            INCLUDE (
                series_id, instrument_id, signal_key, market, currency, symbol,
                instrument_name, sector, signal, signal_status, end_date,
                holding_days, direction_return, is_win, start_price, end_price
            )
        """))
        op.execute(sa.text("""
            CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_signal_segment_read_search_market_date
            ON signal_segment_read_models (market, start_date DESC, segment_id DESC)
        """))
        op.execute(sa.text("""
            CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_signal_segment_read_search_sector_date
            ON signal_segment_read_models (sector, start_date DESC, segment_id DESC)
            WHERE sector <> ''
        """))
        op.execute(sa.text("""
            CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_signal_segment_read_search_status_direction_date
            ON signal_segment_read_models (signal_status, signal, start_date DESC, segment_id DESC)
        """))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS ix_signal_segment_read_search_status_direction_date"))
        op.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS ix_signal_segment_read_search_sector_date"))
        op.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS ix_signal_segment_read_search_market_date"))
        op.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS ix_signal_segment_read_search_date_cover"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aggregate_signal_segment_pnl(integer[], varchar)"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_signal_segment_daily_pnl_rollups_insert ON signal_segment_daily_pnl"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS refresh_signal_segment_pnl_rollups()"))
    op.drop_table("signal_segment_pnl_rollup_backfill_state")
    op.drop_table("signal_segment_pnl_rollups")
