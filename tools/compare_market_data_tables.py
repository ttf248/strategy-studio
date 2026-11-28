from __future__ import annotations

"""比对旧 price_bars 与统一行情事实表的回填一致性。"""

import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text
from sqlalchemy.orm import Session

from strategy_studio.persistence.session import open_session


@dataclass(frozen=True)
class ScopeSummary:
    symbol: str
    interval: str
    row_count: int
    first_bar_time: datetime | None
    last_bar_time: datetime | None
    series_count: int = 1


@dataclass(frozen=True)
class ScopeDiff:
    symbol: str
    interval: str
    issue: str
    legacy: str
    unified: str


BarSignature = tuple[float, float, float, float, int]


def collect_legacy_summaries(session: Session) -> dict[tuple[str, str], ScopeSummary]:
    rows = session.execute(
        text(
            """
            SELECT instruments.symbol,
                   price_bars.interval,
                   count(price_bars.id) AS row_count,
                   min(price_bars.bar_time) AS first_bar_time,
                   max(price_bars.bar_time) AS last_bar_time
            FROM price_bars
            JOIN instruments ON instruments.id = price_bars.instrument_id
            GROUP BY instruments.symbol, price_bars.interval
            ORDER BY instruments.symbol, price_bars.interval
            """
        )
    ).all()
    return {
        (row.symbol, row.interval): ScopeSummary(
            symbol=row.symbol,
            interval=row.interval,
            row_count=int(row.row_count or 0),
            first_bar_time=row.first_bar_time,
            last_bar_time=row.last_bar_time,
        )
        for row in rows
    }


def collect_unified_summaries(session: Session) -> dict[tuple[str, str], ScopeSummary]:
    rows = session.execute(
        text(
            """
            SELECT instruments.symbol,
                   market_data_series.interval,
                   count(market_data_bars.id) AS row_count,
                   min(market_data_bars.bar_time) AS first_bar_time,
                   max(market_data_bars.bar_time) AS last_bar_time,
                   count(DISTINCT market_data_series.id) AS series_count
            FROM market_data_series
            JOIN instruments ON instruments.id = market_data_series.instrument_id
            JOIN data_providers ON data_providers.id = market_data_series.provider_id
            JOIN market_data_bars ON market_data_bars.series_id = market_data_series.id
            WHERE data_providers.provider_key = 'yahoo'
              AND market_data_series.adjustment_kind = 'raw'
              AND market_data_series.is_active = true
            GROUP BY instruments.symbol, market_data_series.interval
            ORDER BY instruments.symbol, market_data_series.interval
            """
        )
    ).all()
    return {
        (row.symbol, row.interval): ScopeSummary(
            symbol=row.symbol,
            interval=row.interval,
            row_count=int(row.row_count or 0),
            first_bar_time=row.first_bar_time,
            last_bar_time=row.last_bar_time,
            series_count=int(row.series_count or 0),
        )
        for row in rows
    }


def compare_scope_summaries(
    legacy: dict[tuple[str, str], ScopeSummary],
    unified: dict[tuple[str, str], ScopeSummary],
) -> list[ScopeDiff]:
    diffs: list[ScopeDiff] = []
    for key in sorted(set(legacy) | set(unified)):
        legacy_row = legacy.get(key)
        unified_row = unified.get(key)
        symbol, interval = key
        if legacy_row is None:
            diffs.append(ScopeDiff(symbol, interval, "legacy_missing", "", _summary_text(unified_row)))
            continue
        if unified_row is None:
            diffs.append(ScopeDiff(symbol, interval, "unified_missing", _summary_text(legacy_row), ""))
            continue
        if unified_row.series_count != 1:
            diffs.append(ScopeDiff(symbol, interval, "unified_ambiguous", _summary_text(legacy_row), _summary_text(unified_row)))
        if legacy_row.row_count != unified_row.row_count:
            diffs.append(ScopeDiff(symbol, interval, "row_count", str(legacy_row.row_count), str(unified_row.row_count)))
        if legacy_row.first_bar_time != unified_row.first_bar_time:
            diffs.append(ScopeDiff(symbol, interval, "first_bar_time", _time_text(legacy_row.first_bar_time), _time_text(unified_row.first_bar_time)))
        if legacy_row.last_bar_time != unified_row.last_bar_time:
            diffs.append(ScopeDiff(symbol, interval, "last_bar_time", _time_text(legacy_row.last_bar_time), _time_text(unified_row.last_bar_time)))
    return diffs


def compare_sample_bars(session: Session, scopes: list[ScopeSummary], sample_size: int) -> list[ScopeDiff]:
    if sample_size <= 0 or not scopes:
        return []
    position_filter = (
        "legacy_ranked.rn = 1"
        if sample_size == 1
        else "legacy_ranked.rn IN (1, legacy_ranked.total_count)"
        if sample_size == 2
        else "legacy_ranked.rn IN (1, ceil(legacy_ranked.total_count / 2.0)::bigint, legacy_ranked.total_count)"
    )
    rows = session.execute(
        text(
            f"""
            WITH unified_scope AS (
                SELECT
                    instruments.symbol,
                    market_data_series.interval,
                    min(market_data_series.id) AS series_id,
                    count(DISTINCT market_data_series.id) AS series_count
                FROM market_data_series
                JOIN instruments ON instruments.id = market_data_series.instrument_id
                JOIN data_providers ON data_providers.id = market_data_series.provider_id
                WHERE data_providers.provider_key = 'yahoo'
                  AND market_data_series.adjustment_kind = 'raw'
                  AND market_data_series.is_active = true
                GROUP BY instruments.symbol, market_data_series.interval
                HAVING count(DISTINCT market_data_series.id) = 1
            ),
            legacy_ranked AS (
                SELECT
                    instruments.symbol,
                    price_bars.interval,
                    price_bars.bar_time,
                    price_bars.open AS legacy_open,
                    price_bars.high AS legacy_high,
                    price_bars.low AS legacy_low,
                    price_bars.close AS legacy_close,
                    price_bars.volume AS legacy_volume,
                    row_number() OVER (
                        PARTITION BY instruments.symbol, price_bars.interval
                        ORDER BY price_bars.bar_time
                    ) AS rn,
                    count(*) OVER (
                        PARTITION BY instruments.symbol, price_bars.interval
                    ) AS total_count
                FROM price_bars
                JOIN instruments ON instruments.id = price_bars.instrument_id
                JOIN unified_scope
                  ON unified_scope.symbol = instruments.symbol
                 AND unified_scope.interval = price_bars.interval
            )
            SELECT
                legacy_ranked.symbol,
                legacy_ranked.interval,
                legacy_ranked.bar_time,
                legacy_ranked.legacy_open,
                legacy_ranked.legacy_high,
                legacy_ranked.legacy_low,
                legacy_ranked.legacy_close,
                legacy_ranked.legacy_volume,
                market_data_bars.open AS unified_open,
                market_data_bars.high AS unified_high,
                market_data_bars.low AS unified_low,
                market_data_bars.close AS unified_close,
                market_data_bars.volume AS unified_volume
            FROM legacy_ranked
            JOIN unified_scope
              ON unified_scope.symbol = legacy_ranked.symbol
             AND unified_scope.interval = legacy_ranked.interval
            LEFT JOIN market_data_bars
              ON market_data_bars.series_id = unified_scope.series_id
             AND market_data_bars.bar_time = legacy_ranked.bar_time
            WHERE {position_filter}
            ORDER BY legacy_ranked.symbol, legacy_ranked.interval, legacy_ranked.bar_time
            """
        )
    ).all()
    diffs: list[ScopeDiff] = []
    for row in rows:
        legacy_bar = _signature(row.legacy_open, row.legacy_high, row.legacy_low, row.legacy_close, row.legacy_volume)
        unified_bar = None
        if row.unified_open is not None:
            unified_bar = _signature(row.unified_open, row.unified_high, row.unified_low, row.unified_close, row.unified_volume)
        if legacy_bar != unified_bar:
            diffs.append(
                ScopeDiff(
                    row.symbol,
                    row.interval,
                    f"sample_ohlcv@{_time_text(row.bar_time)}",
                    str(legacy_bar),
                    str(unified_bar),
                )
            )
    return diffs


def render_markdown(diffs: list[ScopeDiff]) -> str:
    if not diffs:
        return "旧 price_bars 与统一行情事实表未发现差异。\n"
    lines = [
        "| symbol | interval | issue | legacy | unified |",
        "| --- | --- | --- | --- | --- |",
    ]
    for diff in diffs:
        lines.append(f"| {diff.symbol} | {diff.interval} | {diff.issue} | {diff.legacy} | {diff.unified} |")
    return "\n".join(lines) + "\n"


def run_compare(sample_size: int) -> list[ScopeDiff]:
    with open_session() as session:
        legacy = collect_legacy_summaries(session)
        unified = collect_unified_summaries(session)
        diffs = compare_scope_summaries(legacy, unified)
        comparable_scopes = [unified[key] for key in sorted(set(legacy) & set(unified)) if unified[key].series_count == 1]
        diffs.extend(compare_sample_bars(session, comparable_scopes, sample_size=sample_size))
        return diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="比对 price_bars 与 market_data_bars 的回填一致性。")
    parser.add_argument("--sample-size", type=int, default=3, help="每个标的/周期抽样 K 线数量，默认 3；设为 0 时只做汇总比对。")
    parser.add_argument("--output", type=Path, default=None, help="可选：把 Markdown 差异报告写入指定路径。")
    args = parser.parse_args(argv)

    diffs = run_compare(sample_size=max(0, int(args.sample_size)))
    report = render_markdown(diffs)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 1 if diffs else 0


def _signature(open_price: float, high: float, low: float, close: float, volume: int) -> BarSignature:
    return (round(float(open_price), 8), round(float(high), 8), round(float(low), 8), round(float(close), 8), int(volume))


def _summary_text(summary: ScopeSummary | None) -> str:
    if summary is None:
        return ""
    return f"rows={summary.row_count}, first={_time_text(summary.first_bar_time)}, last={_time_text(summary.last_bar_time)}, series={summary.series_count}"


def _time_text(value: datetime | None) -> str:
    return value.isoformat(sep=" ") if value else ""


if __name__ == "__main__":
    raise SystemExit(main())
