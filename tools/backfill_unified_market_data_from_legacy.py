from __future__ import annotations

"""从旧 price_bars 回填统一行情事实表。"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text

from strategy_studio.persistence.repositories.market_data import rebuild_market_data_coverage_summaries
from strategy_studio.persistence.session import open_session, session_scope


@dataclass(frozen=True)
class LegacyScope:
    symbol: str
    interval: str
    row_count: int


@dataclass
class BackfillStats:
    scopes: int = 0
    legacy_rows: int = 0
    aliases_touched: int = 0
    series_touched: int = 0
    bars_touched: int = 0


def list_legacy_scopes(*, symbol: str | None = None, interval: str | None = None) -> list[LegacyScope]:
    conditions: list[str] = []
    params: dict[str, str] = {}
    if symbol:
        conditions.append("instruments.symbol = upper(:symbol)")
        params["symbol"] = symbol
    if interval:
        conditions.append("price_bars.interval = :interval")
        params["interval"] = interval
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with open_session() as session:
        rows = session.execute(
            text(
                f"""
                SELECT instruments.symbol, price_bars.interval, count(*) AS row_count
                FROM price_bars
                JOIN instruments ON instruments.id = price_bars.instrument_id
                {where_clause}
                GROUP BY instruments.symbol, price_bars.interval
                ORDER BY instruments.symbol, price_bars.interval
                """
            ),
            params,
        ).all()
        return [
            LegacyScope(symbol=row.symbol, interval=row.interval, row_count=int(row.row_count or 0))
            for row in rows
        ]


def backfill_scope(scope: LegacyScope) -> BackfillStats:
    stats = BackfillStats(scopes=1, legacy_rows=scope.row_count)
    with session_scope() as session:
        session.execute(_ensure_yahoo_provider_sql())
        alias_result = session.execute(_ensure_alias_sql(), {"symbol": scope.symbol})
        series_result = session.execute(_ensure_series_sql(), {"symbol": scope.symbol, "interval": scope.interval})
        bars_result = session.execute(_upsert_bars_sql(), {"symbol": scope.symbol, "interval": scope.interval})
        metadata_result = session.execute(_refresh_series_metadata_sql(), {"symbol": scope.symbol, "interval": scope.interval})
        stats.aliases_touched += max(0, alias_result.rowcount or 0)
        stats.series_touched += max(0, (series_result.rowcount or 0) + (metadata_result.rowcount or 0))
        stats.bars_touched += max(0, bars_result.rowcount or 0)
    return stats


def rebuild_coverage() -> dict[str, int]:
    with session_scope() as session:
        return rebuild_market_data_coverage_summaries(session)


def merge_stats(stats: list[BackfillStats]) -> BackfillStats:
    total = BackfillStats()
    for item in stats:
        total.scopes += item.scopes
        total.legacy_rows += item.legacy_rows
        total.aliases_touched += item.aliases_touched
        total.series_touched += item.series_touched
        total.bars_touched += item.bars_touched
    return total


def render_stats(stats: BackfillStats, *, dry_run: bool) -> str:
    prefix = "DRY-RUN" if dry_run else "DONE"
    return (
        f"{prefix}: scopes={stats.scopes} legacy_rows={stats.legacy_rows} "
        f"aliases_touched={stats.aliases_touched} series_touched={stats.series_touched} "
        f"bars_touched={stats.bars_touched}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从旧 price_bars 幂等回填统一行情事实表。")
    parser.add_argument("--symbol", default=None, help="可选：只回填单个标的，例如 1810.HK。")
    parser.add_argument("--interval", default=None, help="可选：只回填单个周期，例如 15m。")
    parser.add_argument("--dry-run", action="store_true", help="只统计旧表范围，不写数据库。")
    parser.add_argument("--skip-rebuild-coverage", action="store_true", help="回填后跳过覆盖摘要重建。")
    args = parser.parse_args(argv)

    scopes = list_legacy_scopes(symbol=args.symbol, interval=args.interval)
    if args.dry_run:
        stats = BackfillStats(scopes=len(scopes), legacy_rows=sum(item.row_count for item in scopes))
        print(render_stats(stats, dry_run=True))
        return 0

    stats = merge_stats([backfill_scope(scope) for scope in scopes])
    print(render_stats(stats, dry_run=False))
    if not args.skip_rebuild_coverage:
        coverage = rebuild_coverage()
        print(
            "coverage_rebuilt: "
            f"market_data_series={coverage['market_data_series']} "
            f"total={coverage['total']}"
        )
    return 0


def _ensure_yahoo_provider_sql():
    return text(
        """
        INSERT INTO data_providers (
            provider_key, provider_name, provider_type, transport, status, timezone, config_json
        )
        VALUES ('yahoo', 'Yahoo Finance', 'market_data', 'api', 'active', 'UTC', '{}'::jsonb)
        ON CONFLICT (provider_key) DO UPDATE SET
            provider_name = EXCLUDED.provider_name,
            provider_type = EXCLUDED.provider_type,
            transport = EXCLUDED.transport,
            status = EXCLUDED.status,
            timezone = EXCLUDED.timezone,
            updated_at = now()
        """
    )


def _ensure_alias_sql():
    return text(
        """
        INSERT INTO instrument_aliases (
            instrument_id, provider_id, source_symbol, source_name, market, exchange,
            security_type, currency, timezone, is_primary, metadata_json
        )
        SELECT instruments.id, data_providers.id, instruments.symbol, instruments.name,
               instruments.exchange, instruments.exchange, instruments.asset_type, '', instruments.timezone,
               true, '{}'::jsonb
        FROM instruments
        CROSS JOIN data_providers
        WHERE data_providers.provider_key = 'yahoo'
          AND instruments.symbol = upper(:symbol)
        ON CONFLICT ON CONSTRAINT uq_instrument_aliases_provider_symbol DO UPDATE SET
            instrument_id = EXCLUDED.instrument_id,
            source_name = EXCLUDED.source_name,
            market = EXCLUDED.market,
            exchange = EXCLUDED.exchange,
            security_type = EXCLUDED.security_type,
            timezone = EXCLUDED.timezone,
            is_primary = true,
            updated_at = now()
        """
    )


def _ensure_series_sql():
    return text(
        """
        INSERT INTO market_data_series (
            instrument_id, provider_id, alias_id, market, exchange, interval, bar_type,
            session_type, adjustment_kind, price_type, currency, timezone, is_active,
            metadata_json, first_bar_time, last_bar_time, last_ingested_at
        )
        SELECT instruments.id, data_providers.id, instrument_aliases.id,
               instruments.exchange, instruments.exchange, price_bars.interval, 'time',
               'regular', 'raw', 'trade', '', instruments.timezone, true,
               jsonb_build_object('legacy_backfill', true),
               min(price_bars.bar_time), max(price_bars.bar_time), max(price_bars.ingested_at)
        FROM price_bars
        JOIN instruments ON instruments.id = price_bars.instrument_id
        JOIN data_providers ON data_providers.provider_key = 'yahoo'
        JOIN instrument_aliases
          ON instrument_aliases.provider_id = data_providers.id
         AND instrument_aliases.source_symbol = instruments.symbol
        WHERE instruments.symbol = upper(:symbol)
          AND price_bars.interval = :interval
        GROUP BY instruments.id, data_providers.id, instrument_aliases.id,
                 instruments.exchange, price_bars.interval, instruments.timezone
        ON CONFLICT ON CONSTRAINT uq_market_data_series_scope DO UPDATE SET
            instrument_id = EXCLUDED.instrument_id,
            market = EXCLUDED.market,
            exchange = EXCLUDED.exchange,
            bar_type = EXCLUDED.bar_type,
            timezone = EXCLUDED.timezone,
            is_active = true,
            metadata_json = market_data_series.metadata_json || EXCLUDED.metadata_json,
            first_bar_time = LEAST(market_data_series.first_bar_time, EXCLUDED.first_bar_time),
            last_bar_time = GREATEST(market_data_series.last_bar_time, EXCLUDED.last_bar_time),
            last_ingested_at = GREATEST(market_data_series.last_ingested_at, EXCLUDED.last_ingested_at),
            updated_at = now()
        """
    )


def _upsert_bars_sql():
    return text(
        """
        INSERT INTO market_data_bars (
            series_id, bar_time, open, high, low, close, adj_close, volume,
            turnover_amount, open_interest, trade_count, data_status, payload_json, ingested_at
        )
        SELECT market_data_series.id, price_bars.bar_time,
               price_bars.open, price_bars.high, price_bars.low, price_bars.close,
               price_bars.adj_close, price_bars.volume,
               NULL, NULL, NULL, 'ready', '{}'::jsonb, price_bars.ingested_at
        FROM price_bars
        JOIN instruments ON instruments.id = price_bars.instrument_id
        JOIN data_providers ON data_providers.provider_key = 'yahoo'
        JOIN instrument_aliases
          ON instrument_aliases.provider_id = data_providers.id
         AND instrument_aliases.source_symbol = instruments.symbol
        JOIN market_data_series
          ON market_data_series.provider_id = data_providers.id
         AND market_data_series.alias_id = instrument_aliases.id
         AND market_data_series.interval = price_bars.interval
         AND market_data_series.adjustment_kind = 'raw'
         AND market_data_series.session_type = 'regular'
         AND market_data_series.price_type = 'trade'
        WHERE instruments.symbol = upper(:symbol)
          AND price_bars.interval = :interval
        ON CONFLICT ON CONSTRAINT uq_market_data_bars_series_time DO UPDATE SET
            open = EXCLUDED.open,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            close = EXCLUDED.close,
            adj_close = EXCLUDED.adj_close,
            volume = EXCLUDED.volume,
            data_status = EXCLUDED.data_status,
            payload_json = EXCLUDED.payload_json,
            ingested_at = EXCLUDED.ingested_at
        WHERE market_data_bars.open IS DISTINCT FROM EXCLUDED.open
           OR market_data_bars.high IS DISTINCT FROM EXCLUDED.high
           OR market_data_bars.low IS DISTINCT FROM EXCLUDED.low
           OR market_data_bars.close IS DISTINCT FROM EXCLUDED.close
           OR market_data_bars.adj_close IS DISTINCT FROM EXCLUDED.adj_close
           OR market_data_bars.volume IS DISTINCT FROM EXCLUDED.volume
           OR market_data_bars.data_status IS DISTINCT FROM EXCLUDED.data_status
           OR market_data_bars.payload_json IS DISTINCT FROM EXCLUDED.payload_json
        """
    )


def _refresh_series_metadata_sql():
    return text(
        """
        UPDATE market_data_series
        SET first_bar_time = source.first_bar_time,
            last_bar_time = source.last_bar_time,
            last_ingested_at = source.last_ingested_at,
            updated_at = now()
        FROM (
            SELECT market_data_series.id AS series_id,
                   min(market_data_bars.bar_time) AS first_bar_time,
                   max(market_data_bars.bar_time) AS last_bar_time,
                   max(market_data_bars.ingested_at) AS last_ingested_at
            FROM market_data_series
            JOIN market_data_bars ON market_data_bars.series_id = market_data_series.id
            JOIN instruments ON instruments.id = market_data_series.instrument_id
            JOIN data_providers ON data_providers.id = market_data_series.provider_id
            WHERE data_providers.provider_key = 'yahoo'
              AND market_data_series.adjustment_kind = 'raw'
              AND market_data_series.session_type = 'regular'
              AND market_data_series.price_type = 'trade'
              AND instruments.symbol = upper(:symbol)
              AND market_data_series.interval = :interval
            GROUP BY market_data_series.id
        ) AS source
        WHERE market_data_series.id = source.series_id
        """
    )


if __name__ == "__main__":
    raise SystemExit(main())
