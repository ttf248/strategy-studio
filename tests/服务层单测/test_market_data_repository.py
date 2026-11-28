from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from sqlalchemy.dialects import postgresql

from strategy_studio.persistence.repositories.market_data import (
    get_latest_local_bar_time,
    list_backtest_coverages,
    list_market_tickers,
    load_backtest_price_frame_from_database,
    rebuild_market_data_coverage_summaries,
    replace_market_data_frame_window,
    upsert_market_data_frame,
)


class _ExecuteResult:
    def __init__(self, rows: list[object], rowcount: int = 0) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def __iter__(self):
        return iter(self._rows)

    def all(self) -> list[object]:
        return list(self._rows)

    def one(self) -> object:
        return self._rows[0]


class _SessionDouble:
    def __init__(self, execute_results: list[list[object] | _ExecuteResult]) -> None:
        self._execute_results = list(execute_results)
        self.execute_calls = 0

    def execute(self, _statement: object) -> _ExecuteResult:
        self.execute_calls += 1
        result = self._execute_results.pop(0)
        if isinstance(result, _ExecuteResult):
            return result
        return _ExecuteResult(result)

    def scalars(self, _statement: object) -> object:
        raise AssertionError("统一 K 线 upsert 不应再为统计数量预查已存在时间戳。")


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def all(self) -> list[object]:
        return list(self._rows)


class _BacktestSessionDouble:
    def __init__(
        self,
        execute_results: list[list[object]] | None = None,
        scalars_results: list[list[object]] | None = None,
    ) -> None:
        self._execute_results = list(execute_results or [])
        self._scalars_results = list(scalars_results or [])

    def execute(self, _statement: object) -> _ExecuteResult:
        return _ExecuteResult(self._execute_results.pop(0))

    def scalars(self, _statement: object) -> _ScalarRows:
        return _ScalarRows(self._scalars_results.pop(0))


class _ScalarSessionDouble:
    def __init__(self, scalar_results: list[object]) -> None:
        self._scalar_results = list(scalar_results)

    def scalar(self, _statement: object) -> object:
        return self._scalar_results.pop(0)


class _CoverageRebuildSessionDouble:
    def __init__(self, execute_results: list[list[object]], scalar_results: list[object]) -> None:
        self._execute_results = list(execute_results)
        self._scalar_results = list(scalar_results)
        self.added: list[object] = []
        self.flushed = False
        self.execute_calls = 0

    def execute(self, _statement: object) -> _ExecuteResult:
        self.execute_calls += 1
        return _ExecuteResult(self._execute_results.pop(0))

    def scalar(self, _statement: object) -> object:
        return self._scalar_results.pop(0)

    def add(self, item: object) -> None:
        self.added.append(item)

    def flush(self) -> None:
        self.flushed = True


class MarketDataRepositoryTests(unittest.TestCase):
    """覆盖统一 K 线仓储的批量写入和回测读取行为。"""

    def test_get_latest_local_bar_time_reads_unified_series_summary(self) -> None:
        session = _ScalarSessionDouble(
            scalar_results=[
                datetime(2026, 6, 8, 15, 0),
            ]
        )

        latest = get_latest_local_bar_time(
            session,
            symbol="spy",
            provider_key="yahoo",
            interval="1d",
        )

        self.assertEqual(latest, datetime(2026, 6, 8, 15, 0))

    def test_upsert_market_data_frame_uses_returning_counts_without_prequery(self) -> None:
        session = _SessionDouble(
            execute_results=[
                [
                    SimpleNamespace(inserted=True),
                    SimpleNamespace(inserted=False),
                ]
            ]
        )
        series = SimpleNamespace(
            id=17,
            first_bar_time=None,
            last_bar_time=None,
            last_ingested_at=None,
            content_revision=1,
            content_dirty_from=None,
            content_change_kind="clean",
        )
        frame = pd.DataFrame(
            [
                {
                    "Date": "2026-05-28",
                    "Open": 10.0,
                    "High": 10.5,
                    "Low": 9.8,
                    "Close": 10.2,
                    "Volume": 100,
                    "Amount": 1000.0,
                },
                {
                    "Date": "2026-05-29",
                    "Open": 10.3,
                    "High": 10.7,
                    "Low": 10.1,
                    "Close": 10.6,
                    "Volume": 110,
                    "Amount": 1100.0,
                },
            ]
        )

        with patch("strategy_studio.persistence.repositories.market_data.lock_series_for_raw_write"):
            inserted_count, updated_count = upsert_market_data_frame(session, series, frame)

        self.assertEqual(inserted_count, 1)
        self.assertEqual(updated_count, 1)
        self.assertEqual(session.execute_calls, 2)
        self.assertEqual(series.first_bar_time, datetime(2026, 5, 28, 0, 0))
        self.assertEqual(series.last_bar_time, datetime(2026, 5, 29, 0, 0))
        self.assertIsNotNone(series.last_ingested_at)
        self.assertEqual(series.content_revision, 2)
        self.assertEqual(series.content_dirty_from, datetime(2026, 5, 28))
        self.assertEqual(series.content_change_kind, "correction")

    def test_upsert_market_data_frame_accumulates_returning_counts_across_batches(self) -> None:
        session = _SessionDouble(
            execute_results=[
                [SimpleNamespace(inserted=True) for _ in range(1500)],
                [SimpleNamespace(inserted=False)],
            ]
        )
        series = SimpleNamespace(
            id=18,
            first_bar_time=datetime(2026, 5, 1, 0, 0),
            last_bar_time=datetime(2026, 5, 15, 0, 0),
            last_ingested_at=None,
            content_revision=4,
            content_dirty_from=None,
            content_change_kind="clean",
        )
        frame = pd.DataFrame(
            [
                {
                    "Date": f"2026-05-{(index % 28) + 1:02d}",
                    "Open": 20.0 + index,
                    "High": 20.5 + index,
                    "Low": 19.5 + index,
                    "Close": 20.1 + index,
                    "Volume": 1000 + index,
                    "Amount": 5000.0 + index,
                }
                for index in range(1501)
            ]
        )

        with patch("strategy_studio.persistence.repositories.market_data.lock_series_for_raw_write"):
            inserted_count, updated_count = upsert_market_data_frame(session, series, frame)

        self.assertEqual(inserted_count, 1500)
        self.assertEqual(updated_count, 1)
        self.assertEqual(session.execute_calls, 3)
        self.assertEqual(series.first_bar_time, datetime(2026, 5, 1, 0, 0))
        self.assertEqual(series.last_bar_time, datetime(2026, 5, 28, 0, 0))
        self.assertIsNotNone(series.last_ingested_at)
        self.assertEqual(series.content_revision, 5)

    def test_upsert_market_data_frame_skips_conflict_update_when_values_unchanged(self) -> None:
        session = _SessionDouble(execute_results=[[]])
        series = SimpleNamespace(
            id=19,
            first_bar_time=datetime(2026, 5, 1, 0, 0),
            last_bar_time=datetime(2026, 5, 10, 0, 0),
            last_ingested_at=None,
            content_revision=7,
            content_dirty_from=None,
            content_change_kind="clean",
        )
        frame = pd.DataFrame(
            [
                {
                    "Date": "2026-05-09",
                    "Open": 8.0,
                    "High": 8.3,
                    "Low": 7.9,
                    "Close": 8.1,
                    "Volume": 80,
                    "Amount": 810.0,
                },
                {
                    "Date": "2026-05-10",
                    "Open": 8.2,
                    "High": 8.4,
                    "Low": 8.0,
                    "Close": 8.3,
                    "Volume": 82,
                    "Amount": 830.0,
                },
            ]
        )

        with patch("strategy_studio.persistence.repositories.market_data.lock_series_for_raw_write"):
            inserted_count, updated_count = upsert_market_data_frame(session, series, frame)

        self.assertEqual(inserted_count, 0)
        self.assertEqual(updated_count, 0)
        self.assertEqual(session.execute_calls, 2)
        self.assertEqual(series.first_bar_time, datetime(2026, 5, 1, 0, 0))
        self.assertEqual(series.last_bar_time, datetime(2026, 5, 10, 0, 0))
        self.assertIsNotNone(series.last_ingested_at)
        self.assertEqual(series.content_revision, 7)
        self.assertIsNone(series.content_dirty_from)

    def test_upsert_market_data_frame_marks_new_tail_as_append(self) -> None:
        changed_at = datetime(2026, 5, 11)
        session = _SessionDouble(
            execute_results=[[SimpleNamespace(inserted=True, bar_time=changed_at)]]
        )
        series = SimpleNamespace(
            id=21,
            first_bar_time=datetime(2026, 5, 1),
            last_bar_time=datetime(2026, 5, 10),
            last_ingested_at=None,
            content_revision=3,
            content_dirty_from=None,
            content_change_kind="clean",
        )
        frame = pd.DataFrame(
            [{"Date": changed_at, "Open": 9.0, "High": 9.3, "Low": 8.9, "Close": 9.2, "Volume": 90}]
        )

        with patch("strategy_studio.persistence.repositories.market_data.lock_series_for_raw_write"):
            inserted_count, updated_count = upsert_market_data_frame(session, series, frame)

        self.assertEqual((inserted_count, updated_count), (1, 0))
        self.assertEqual(series.content_revision, 4)
        self.assertEqual(series.content_dirty_from, changed_at)
        self.assertEqual(series.content_change_kind, "append")

    def test_replace_market_data_frame_window_deletes_missing_bars_inside_download_window(self) -> None:
        session = _SessionDouble(
            execute_results=[
                _ExecuteResult([], rowcount=2),
                [
                    SimpleNamespace(
                        bar_count=3,
                        first_bar_time=datetime(2026, 5, 1, 0, 0),
                        last_bar_time=datetime(2026, 5, 3, 0, 0),
                        last_ingested_at=datetime(2026, 5, 3, 8, 0),
                    )
                ],
                [SimpleNamespace(bar_count=3, first_bar_time=datetime(2026, 5, 1), last_bar_time=datetime(2026, 5, 3), last_ingested_at=datetime(2026, 5, 3, 8, 0))],
            ]
        )
        series = SimpleNamespace(
            id=20,
            first_bar_time=datetime(2026, 4, 30, 0, 0),
            last_bar_time=datetime(2026, 5, 4, 0, 0),
            last_ingested_at=None,
            content_revision=10,
            content_dirty_from=None,
            content_change_kind="clean",
        )
        frame = pd.DataFrame(
            [
                {"Date": "2026-05-01", "Open": 10.0, "High": 10.5, "Low": 9.8, "Close": 10.2, "Volume": 100},
                {"Date": "2026-05-03", "Open": 11.0, "High": 11.5, "Low": 10.8, "Close": 11.2, "Volume": 120},
            ]
        )

        with patch("strategy_studio.persistence.repositories.market_data.upsert_market_data_frame", return_value=(1, 1)):
            inserted_count, updated_count, deleted_count = replace_market_data_frame_window(session, series, frame)

        self.assertEqual((inserted_count, updated_count, deleted_count), (1, 1, 2))
        self.assertEqual(session.execute_calls, 3)
        self.assertEqual(series.first_bar_time, datetime(2026, 5, 1, 0, 0))
        self.assertEqual(series.last_bar_time, datetime(2026, 5, 3, 0, 0))
        # upsert 已推进一次 revision；窗口删除与同一批变更合并，不重复推进。
        self.assertEqual(series.content_revision, 10)
        self.assertEqual(series.content_change_kind, "correction")

    def test_load_backtest_price_frame_reads_unique_market_data_series(self) -> None:
        session = _BacktestSessionDouble(
            execute_results=[
                [
                    SimpleNamespace(bar_time=datetime(2026, 5, 28, 0, 0), open=12.0, high=12.4, low=11.8, close=12.2, adj_close=6.1, volume=200),
                    SimpleNamespace(bar_time=datetime(2026, 5, 29, 0, 0), open=12.3, high=12.8, low=12.1, close=12.7, adj_close=6.35, volume=220),
                ],
            ]
        )
        series = SimpleNamespace(
            id=31,
            provider=SimpleNamespace(provider_key="yahoo"),
            instrument=SimpleNamespace(symbol="SPY"),
            adjustment_kind="raw",
            currency="USD",
            first_bar_time=datetime(2026, 5, 28, 0, 0),
            last_bar_time=datetime(2026, 5, 29, 0, 0),
        )

        with patch("strategy_studio.persistence.repositories.market_data.get_active_market_data_series_for_symbol", return_value=series):
            snapshot = load_backtest_price_frame_from_database(session, "SPY", "1d")

        self.assertEqual(snapshot.source_kind, "market_data_series")
        self.assertEqual(snapshot.series_id, 31)
        self.assertEqual(snapshot.provider_key, "yahoo")
        self.assertEqual(snapshot.adjustment_kind, "raw")
        self.assertEqual(snapshot.source_label, "database://market_data_series/yahoo/SPY/1d/raw")
        self.assertEqual(snapshot.frame.iloc[0]["Open"], 12.0)
        self.assertEqual(snapshot.frame.iloc[0]["AdjClose"], 6.1)

    def test_load_backtest_price_frame_reports_missing_unified_series(self) -> None:
        session = _BacktestSessionDouble()

        with patch("strategy_studio.persistence.repositories.market_data.get_active_market_data_series_for_symbol", return_value=None):
            with self.assertRaisesRegex(ValueError, "数据库中没有匹配的统一行情序列"):
                load_backtest_price_frame_from_database(session, "SPY", "1d")

    def test_list_backtest_coverages_unified_mode_uses_only_unambiguous_series(self) -> None:
        session = _BacktestSessionDouble(
            scalars_results=[
                [
                    SimpleNamespace(
                        instrument_symbol="AAA",
                        instrument_name="Alpha",
                        instrument_exchange="US",
                        interval="1d",
                        bar_count=10,
                        first_bar_time=datetime(2026, 1, 1),
                        last_bar_time=datetime(2026, 1, 10),
                        last_ingested_at=datetime(2026, 1, 10, 8, 0),
                        provider_key="yahoo",
                        adjustment_kind="raw",
                        series_id=101,
                    ),
                    SimpleNamespace(
                        instrument_symbol="BBB",
                        instrument_name="Beta",
                        instrument_exchange="US",
                        interval="1d",
                        bar_count=10,
                        first_bar_time=datetime(2026, 1, 1),
                        last_bar_time=datetime(2026, 1, 10),
                        last_ingested_at=datetime(2026, 1, 10, 8, 0),
                        provider_key="yahoo",
                        adjustment_kind="raw",
                        series_id=201,
                    ),
                    SimpleNamespace(
                        instrument_symbol="BBB",
                        instrument_name="Beta",
                        instrument_exchange="US",
                        interval="1d",
                        bar_count=10,
                        first_bar_time=datetime(2026, 1, 1),
                        last_bar_time=datetime(2026, 1, 10),
                        last_ingested_at=datetime(2026, 1, 10, 8, 0),
                        provider_key="yahoo",
                        adjustment_kind="raw",
                        series_id=202,
                    ),
                ],
            ]
        )

        coverages = list_backtest_coverages(session)

        self.assertEqual([item["symbol"] for item in coverages], ["AAA"])
        self.assertEqual(coverages[0]["backtest_source_kind"], "market_data_series")

    def test_list_market_tickers_aggregates_recent_bars_per_series(self) -> None:
        latest = datetime(2026, 1, 10, 8, 0)
        ticker_row = SimpleNamespace(
            _mapping={
                "instrument_id": 17,
                "symbol": "AAA",
                "name": "Alpha",
                "exchange": "US",
                "market": "US",
                "interval": "1d",
                "last_ingested_at": latest,
                "sample_size": 2,
                "avg_volume": 150.0,
                "avg_turnover": 1500.0,
                "latest_bar_time": latest,
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.5,
                "latest_volume": 200,
                "previous_close": 10.0,
            }
        )

        class _MarketTickerSession:
            def __init__(self) -> None:
                self.statements: list[object] = []

            def execute(self, statement: object) -> object:
                self.statements.append(statement)
                if len(self.statements) == 1:
                    return SimpleNamespace(scalar_one=lambda: 1)
                if len(self.statements) == 2:
                    return SimpleNamespace(all=lambda: [ticker_row])
                return SimpleNamespace(all=lambda: [(17, "1d"), (17, "15m"), (17, "1d")])

        session = _MarketTickerSession()

        result = list_market_tickers(session, market="US", interval="1d", lookback=20, page=1, page_size=10)

        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["page"], 1)
        self.assertEqual(result["page_size"], 10)
        self.assertEqual(result["items"], [
            {
                "symbol": "AAA",
                "name": "Alpha",
                "exchange": "US",
                "market": "US",
                "interval": "1d",
                "latest_bar_time": "2026-01-10 08:00:00",
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.5,
                "previous_close": 10.0,
                "change_pct": 5.000000000000004,
                "latest_volume": 200,
                "avg_volume_20d": 150.0,
                "avg_turnover_20d": 1500.0,
                "sample_size": 2,
                "lookback": 20,
                "last_ingested_at": "2026-01-10 08:00:00",
                "intervals": ["1d", "15m"],
            }
        ])

        sql = str(session.statements[1].compile(dialect=postgresql.dialect())).upper()
        self.assertIn("JOIN LATERAL", sql)
        self.assertIn("FROM LATERAL", sql)
        self.assertNotIn("GROUP BY", sql)
        self.assertNotIn("FROM MARKET_DATA_BARS,", sql)

    def test_rebuild_market_data_coverage_summaries_recreates_series_rows(self) -> None:
        session = _CoverageRebuildSessionDouble(
            execute_results=[
                [],
                [
                    SimpleNamespace(
                        series_id=9,
                        instrument_id=3,
                        provider_id=5,
                        interval="1d",
                        adjustment_kind="raw",
                        is_active=True,
                        instrument_symbol="AAA",
                        instrument_name="Alpha",
                        instrument_exchange="US",
                        provider_key="yahoo",
                        bar_count=2,
                        first_bar_time=datetime(2026, 1, 1),
                        last_bar_time=datetime(2026, 1, 2),
                        last_ingested_at=datetime(2026, 1, 2, 8, 0),
                    )
                ],
                [],
            ],
            scalar_results=[],
        )

        result = rebuild_market_data_coverage_summaries(session)

        self.assertEqual(result, {"market_data_series": 1, "total": 1})
        self.assertTrue(session.flushed)
        self.assertEqual(session.execute_calls, 3)
        self.assertEqual([item.summary_key for item in session.added], ["market_data_series:9"])
        self.assertEqual([item.source_kind for item in session.added], ["market_data_series"])
        self.assertEqual([item.bar_count for item in session.added], [2])

    def test_load_backtest_price_frame_rejects_retired_provider(self) -> None:
        session = _BacktestSessionDouble()
        with self.assertRaisesRegex(ValueError, "当前仅支持从 yahoo 读取回测行情"):
            load_backtest_price_frame_from_database(session, "SPY", "1d", provider_key="tdx_qfq")


if __name__ == "__main__":
    unittest.main()
