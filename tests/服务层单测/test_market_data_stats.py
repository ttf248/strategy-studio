from __future__ import annotations

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.persistence.repositories.market_data import (
    get_market_data_chart_summary,
    get_market_data_overview,
    get_market_data_page_summary,
    get_market_data_stats,
    get_symbol_diagnostics,
)


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def all(self) -> list[object]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, *, scalar_results: list[object], execute_results: list[list[object]], scalars_results: list[list[object]]) -> None:
        self._scalar_results = list(scalar_results)
        self._execute_results = list(execute_results)
        self._scalars_results = list(scalars_results)

    def scalar(self, _statement: object) -> object:
        return self._scalar_results.pop(0)

    def execute(self, _statement: object) -> _ScalarRows:
        return _ScalarRows(self._execute_results.pop(0))

    def scalars(self, _statement: object) -> _ScalarRows:
        return _ScalarRows(self._scalars_results.pop(0))


class MarketDataStatsTests(unittest.TestCase):
    def test_get_market_data_overview_uses_lightweight_backtest_totals(self) -> None:
        session = _FakeSession(
            scalar_results=[4, 120],
            execute_results=[
                [SimpleNamespace(interval="1d", bar_count=80), SimpleNamespace(interval="15m", bar_count=40)],
                [SimpleNamespace(symbol="1810.HK", interval="1d", bar_count=80)],
                [SimpleNamespace(symbol="1810.HK", interval="1d", series_count=1, bar_count=80)],
            ],
            scalars_results=[
                [
                    SimpleNamespace(
                        id=9,
                        job_type="manual",
                        status="succeeded",
                        started_at=datetime(2026, 5, 29, 12, 30, tzinfo=UTC),
                        requested_at=datetime(2026, 5, 29, 12, 30, tzinfo=UTC),
                        completed_at=datetime(2026, 5, 29, 12, 30, tzinfo=UTC),
                        targets_total=1,
                        rows_inserted=30,
                        rows_updated=0,
                        error_message="",
                        target_scope_json={"symbols": ["1810.HK"], "interval": "1d"},
                        summary_json={"symbols_total": 1},
                        requested_via="manual",
                    )
                ],
            ],
        )

        with patch("strategy_studio.persistence.repositories.market_data._build_backtest_coverage_totals", return_value=(1, 80, [{"interval": "1d", "bar_count": 80}])):
            overview = get_market_data_overview(session)

        self.assertEqual(overview["instrument_count"], 4)
        self.assertEqual(overview["total_bars"], 120)
        self.assertEqual(overview["backtest_instrument_count"], 1)
        self.assertEqual(overview["backtest_total_bars"], 80)
        self.assertEqual(overview["recent_sync_runs"][0]["status"], "succeeded")

    def test_get_market_data_stats_includes_yahoo_provider_summary(self) -> None:
        now = datetime(2026, 5, 29, 12, 30, tzinfo=UTC)
        session = _FakeSession(
            scalar_results=[3],
            execute_results=[
                [
                    SimpleNamespace(
                        provider_key="yahoo",
                        provider_name="Yahoo Finance",
                        provider_type="market_data",
                        status="active",
                        series_count=1,
                        bars_count=6314,
                        intervals=["1d", "15m"],
                        adjustment_kinds=["raw"],
                        series_last_ingested_at=now,
                        latest_bar_time=datetime(2026, 5, 28, 0, 0),
                        job_id=18,
                        latest_job_status="succeeded",
                        latest_job_requested_at=now,
                        latest_job_completed_at=now,
                    )
                ],
                # list_recent_ingestion_jobs 内部两段查询：父任务 + 子任务。
                [],
                [
                    (
                        SimpleNamespace(
                            id=18,
                            provider_id=3,
                            job_type="yahoo_sync",
                            status="succeeded",
                            targets_total=1,
                            targets_completed=1,
                            rows_inserted=80,
                            rows_updated=0,
                            error_count=0,
                            requested_at=now,
                            completed_at=now,
                            error_message="",
                            target_scope_json={"symbol": "1810.HK", "interval": "1d"},
                            requested_via="manual",
                        ),
                        "yahoo",
                        "Yahoo Finance",
                    ),
                ],
            ],
            scalars_results=[[]],
        )

        with (
            patch("strategy_studio.persistence.repositories.market_data.list_instrument_coverages", return_value=[]),
            patch("strategy_studio.persistence.repositories.market_data.list_backtest_coverages", return_value=[]),
        ):
            stats = get_market_data_stats(session)

        self.assertEqual(stats["provider_summaries"][0]["provider_key"], "yahoo")
        self.assertEqual(stats["provider_summaries"][0]["adjustment_kinds"], ["raw"])
        self.assertEqual(stats["recent_ingestion_jobs"][0]["provider_key"], "yahoo")
        self.assertEqual(stats["recent_ingestion_jobs"][0]["target_symbol"], "1810.HK")

    def test_get_market_data_page_summary_excludes_coverage_details(self) -> None:
        now = datetime(2026, 5, 29, 12, 30, tzinfo=UTC)
        session = _FakeSession(
            scalar_results=[3, 120],
            execute_results=[
                [SimpleNamespace(interval="1d", bar_count=80), SimpleNamespace(interval="15m", bar_count=40)],
                [
                    SimpleNamespace(
                        provider_key="yahoo",
                        provider_name="Yahoo Finance",
                        provider_type="market_data",
                        status="active",
                        series_count=2,
                        bars_count=6314,
                        intervals=["1d", "15m"],
                        adjustment_kinds=["raw"],
                        series_last_ingested_at=now,
                        latest_bar_time=datetime(2026, 5, 28, 0, 0),
                        job_id=18,
                        latest_job_status="succeeded",
                        latest_job_requested_at=now,
                        latest_job_completed_at=now,
                    )
                ],
                # list_recent_ingestion_jobs 内部两段查询：父任务 + 子任务。
                [],
                [
                    (
                        SimpleNamespace(
                            id=18,
                            provider_id=3,
                            job_type="yahoo_sync",
                            status="succeeded",
                            targets_total=1,
                            targets_completed=1,
                            rows_inserted=80,
                            rows_updated=0,
                            error_count=0,
                            requested_at=now,
                            completed_at=now,
                            error_message="",
                            target_scope_json={"symbol": "1810.HK", "interval": "1d"},
                            requested_via="manual",
                        ),
                        "yahoo",
                        "Yahoo Finance",
                    ),
                ],
            ],
            scalars_results=[
                [
                    SimpleNamespace(
                        id=9,
                        job_type="manual",
                        status="succeeded",
                        started_at=now,
                        requested_at=now,
                        completed_at=now,
                        targets_total=1,
                        rows_inserted=30,
                        rows_updated=0,
                        error_message="",
                        target_scope_json={"symbols": ["1810.HK"], "interval": "1d"},
                        summary_json={"symbols_total": 1},
                        requested_via="manual",
                    )
                ],
            ],
        )

        with patch("strategy_studio.persistence.repositories.market_data._build_backtest_coverage_totals", return_value=(0, 0, [])):
            summary = get_market_data_page_summary(session)

        self.assertEqual(summary["provider_summaries"][0]["provider_key"], "yahoo")
        self.assertEqual(summary["recent_ingestion_jobs"][0]["target_symbol"], "1810.HK")
        self.assertNotIn("coverages", summary)
        self.assertNotIn("backtest_coverages", summary)

    def test_get_symbol_diagnostics_includes_recent_jobs_and_series(self) -> None:
        session = _FakeSession(scalar_results=[], execute_results=[], scalars_results=[])
        series_rows = [
            {
                "series_id": 101,
                "provider_key": "yahoo",
                "instrument_symbol": "1810.HK",
                "interval": "1d",
                "adjustment_kind": "raw",
                "last_ingested_at": "2026-05-29 15:00:00+00:00",
                "metadata_summary": {"source_period": "day"},
            }
        ]

        with (
            patch("strategy_studio.persistence.repositories.market_data.get_instrument_by_symbol", return_value=SimpleNamespace(symbol="1810.HK", name="XIAOMI-W", exchange="HK")),
            patch("strategy_studio.persistence.repositories.market_data.list_provider_series", return_value=series_rows),
            patch("strategy_studio.persistence.repositories.market_data._list_recent_ingestion_jobs_for_symbol", return_value=[{"id": 501}]),
        ):
            payload = get_symbol_diagnostics(session, symbol="1810.HK", limit=12)

        self.assertEqual(payload["summary"]["series_count"], 1)
        self.assertEqual(payload["summary"]["recent_job_count"], 1)
        self.assertEqual(payload["series_rows"][0]["provider_key"], "yahoo")
        self.assertEqual(payload["recent_ingestion_jobs"][0]["id"], 501)

    def test_get_market_data_chart_summary_groups_available_intervals(self) -> None:
        session = _FakeSession(scalar_results=[], execute_results=[], scalars_results=[])
        series_rows = [
            {
                "series_id": 101,
                "provider_key": "yahoo",
                "provider_name": "Yahoo Finance",
                "instrument_name": "XIAOMI-W",
                "exchange": "HK",
                "interval": "15m",
                "adjustment_kind": "raw",
                "bar_count": 620,
                "first_bar_time": "2026-01-01 09:30:00",
                "last_bar_time": "2026-02-01 15:45:00",
                "last_ingested_at": "2026-06-12 01:00:00+08:00",
                "is_active": True,
            },
            {
                "series_id": 102,
                "provider_key": "yahoo",
                "provider_name": "Yahoo Finance",
                "instrument_name": "XIAOMI-W",
                "exchange": "HK",
                "interval": "1d",
                "adjustment_kind": "raw",
                "bar_count": 1200,
                "first_bar_time": "2021-01-01 00:00:00",
                "last_bar_time": "2026-02-01 00:00:00",
                "last_ingested_at": "2026-06-12 01:02:00+08:00",
                "is_active": True,
            },
        ]

        with (
            patch("strategy_studio.persistence.repositories.market_data.get_instrument_by_symbol", return_value=SimpleNamespace(symbol="1810.HK", name="XIAOMI-W", exchange="HK", asset_type="equity")),
            patch("strategy_studio.persistence.repositories.market_data.list_provider_series", return_value=series_rows),
        ):
            payload = get_market_data_chart_summary(session, "1810.HK")

        assert payload is not None
        self.assertEqual(payload["symbol"], "1810.HK")
        self.assertEqual(payload["default_interval"], "1d")
        self.assertEqual([item["interval"] for item in payload["intervals"]], ["1d", "15m"])
        self.assertEqual(payload["latest_ingested_at"], "2026-06-12 01:02:00+08:00")


if __name__ == "__main__":
    unittest.main()
