"""Backfill weekly/monthly Signals PnL rollups in resumable series transactions.

Run after ``python -m alembic upgrade head``.  New daily PnL rows are covered
by the database trigger; this utility only migrates rows that existed before
the migration.  A successfully completed series is recorded and skipped on
the next run unless explicitly requested with ``--force``.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text

from strategy_studio.core.runtime_config import load_and_activate_default_runtime_config
from strategy_studio.persistence.session import open_session


_SERIES_SQL = text("""
    SELECT DISTINCT r.series_id
    FROM signal_segment_read_models AS r
    LEFT JOIN signal_segment_pnl_rollup_backfill_state AS state
      ON state.series_id = r.series_id
    WHERE (:force OR state.series_id IS NULL)
    ORDER BY r.series_id
""")


def _backfill_series(series_id: int) -> tuple[int, int]:
    """Replace one series' rollups atomically and return source/result counts."""

    with open_session() as session, session.begin():
        # Serialises duplicate invocations for a series.  Ordinary pipeline
        # rebuilds write a complete series in one transaction, whose INSERT
        # trigger keeps future rows in sync.
        session.execute(
            text("SELECT pg_advisory_xact_lock(20260717, :series_id)"),
            {"series_id": series_id},
        )
        session.execute(text("""
            DELETE FROM signal_segment_pnl_rollups AS rollup
            USING signal_segment_read_models AS model
            WHERE rollup.segment_id = model.segment_id
              AND model.series_id = :series_id
        """), {"series_id": series_id})
        session.execute(text("""
            INSERT INTO signal_segment_pnl_rollups (
                bucket_kind, segment_id, bucket_date, currency,
                pnl_delta, return_delta, entry_count, exit_count, buy_count, sell_count,
                data_version
            )
            SELECT
                bucket.bucket_kind, daily.segment_id, bucket.bucket_date, daily.currency,
                SUM(daily.pnl_delta), SUM(daily.return_delta),
                SUM(daily.entry_count), SUM(daily.exit_count),
                SUM(daily.buy_count), SUM(daily.sell_count), MAX(daily.data_version)
            FROM signal_segment_daily_pnl AS daily
            JOIN signal_segment_read_models AS model
              ON model.segment_id = daily.segment_id
            CROSS JOIN LATERAL (
                VALUES
                    ('weekly'::varchar(8), date_trunc('week', daily.trade_date)::date),
                    ('monthly'::varchar(8), date_trunc('month', daily.trade_date)::date)
            ) AS bucket(bucket_kind, bucket_date)
            WHERE model.series_id = :series_id
            GROUP BY bucket.bucket_kind, daily.segment_id, bucket.bucket_date, daily.currency
        """), {"series_id": series_id})
        source_count = int(session.scalar(text("""
            SELECT COUNT(*)
            FROM signal_segment_daily_pnl AS daily
            JOIN signal_segment_read_models AS model ON model.segment_id = daily.segment_id
            WHERE model.series_id = :series_id
        """), {"series_id": series_id}) or 0)
        rollup_count = int(session.scalar(text("""
            SELECT COUNT(*)
            FROM signal_segment_pnl_rollups AS rollup
            JOIN signal_segment_read_models AS model ON model.segment_id = rollup.segment_id
            WHERE model.series_id = :series_id
        """), {"series_id": series_id}) or 0)
        session.execute(text("""
            INSERT INTO signal_segment_pnl_rollup_backfill_state (
                series_id, completed_at, source_daily_row_count, rollup_row_count
            ) VALUES (:series_id, :completed_at, :source_count, :rollup_count)
            ON CONFLICT (series_id) DO UPDATE SET
                completed_at = EXCLUDED.completed_at,
                source_daily_row_count = EXCLUDED.source_daily_row_count,
                rollup_row_count = EXCLUDED.rollup_row_count
        """), {
            "series_id": series_id,
            "completed_at": datetime.now(UTC),
            "source_count": source_count,
            "rollup_count": rollup_count,
        })
        return source_count, rollup_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", type=int, action="append", help="only backfill this series; may be repeated")
    parser.add_argument("--limit", type=int, default=None, help="maximum number of series to process")
    parser.add_argument("--force", action="store_true", help="rebuild already recorded series")
    args = parser.parse_args()
    load_and_activate_default_runtime_config(None)

    with open_session() as session:
        if session.get_bind().dialect.name != "postgresql":
            raise RuntimeError("signal PnL rollup backfill requires PostgreSQL")
        if args.series_id:
            series_ids = sorted(set(args.series_id))
        else:
            series_ids = [int(value) for value in session.scalars(_SERIES_SQL, {"force": args.force})]
    if args.limit is not None:
        series_ids = series_ids[:max(args.limit, 0)]

    for index, series_id in enumerate(series_ids, start=1):
        source_count, rollup_count = _backfill_series(series_id)
        print(f"[{index}/{len(series_ids)}] series_id={series_id}: daily={source_count}, rollups={rollup_count}")
    print(f"completed {len(series_ids)} series")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
