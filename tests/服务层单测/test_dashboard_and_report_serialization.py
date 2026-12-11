from __future__ import annotations

import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains.backtests.service import fetch_backtest_summary
from strategy_studio.domains.reports.queries import fetch_report_initial_detail, fetch_report_library_summary, serialize_report_summary
from strategy_studio.domains.backtests.report_payload import _build_standard_report_metrics
from strategy_studio.domains import dashboard as dashboard_module
from strategy_studio.domains.dashboard import fetch_dashboard_snapshot
from strategy_studio.domains.workbench import fetch_workbench_snapshot


def _build_macro_summary() -> dict[str, object]:
    return {
        "series_count": 6,
        "point_count": 2400,
        "fx_series_count": 2,
        "yield_series_count": 4,
        "latest_data_date": "2026-06-12 00:00:00",
        "latest_ingested_at": "2026-06-12 18:40:00+08:00",
        "missing_count": 0,
        "stale_count": 0,
        "status": "ok",
        "category_counts": [{"key": "yield", "count": 4}, {"key": "fx", "count": 2}],
        "source_counts": [{"key": "ustreasury", "count": 2}, {"key": "yahoo", "count": 2}, {"key": "chinabond", "count": 2}],
    }


def _build_report() -> SimpleNamespace:
    return SimpleNamespace(
        id=7,
        job_id=3,
        instrument=SimpleNamespace(symbol="1810.HK", name="XIAOMI-W", exchange="HK", asset_type="equity"),
        interval="15m",
        strategy_kind="grid",
        report_name="job_7_1810_hk_15m_grid",
        dataset_start=SimpleNamespace(isoformat=lambda sep=" ": "2026-01-01 00:00:00"),
        dataset_end=SimpleNamespace(isoformat=lambda sep=" ": "2026-02-01 00:00:00"),
        created_at=SimpleNamespace(isoformat=lambda sep=" ": "2026-02-01 08:00:00+00:00"),
        summary_metrics_json={"validation": {"NetReturnPct": 3.2}},
        parameters_json={"grid_spacing_pct": 0.03},
        artifacts_json={
            "market_data_provider": "yahoo",
            "market_data_adjustment_kind": "raw",
            "data_source_kind": "market_data_series",
            "data_source_label": "database://market_data_series/yahoo/1810.HK/15m/raw",
            "template_snapshot": {"template_name": "标准网格"},
        },
    )


class DashboardAndReportSerializationTests(unittest.TestCase):
    def test_serialize_report_summary_includes_market_and_data_scope(self) -> None:
        payload = serialize_report_summary(_build_report())

        self.assertEqual(payload["exchange"], "HK")
        self.assertEqual(payload["asset_type"], "equity")
        self.assertEqual(payload["market_data_provider"], "yahoo")
        self.assertEqual(payload["market_data_adjustment_kind"], "raw")
        self.assertEqual(payload["data_source_kind"], "market_data_series")
        self.assertEqual(payload["data_source_label"], "database://market_data_series/yahoo/1810.HK/15m/raw")

    def test_standard_report_metrics_adds_stable_sections(self) -> None:
        payload = _build_standard_report_metrics(
            optimization_summary={"Score": 12.5, "WalkForwardWindowCount": 3},
            validation_summary={
                "NetReturnPct": 8.0,
                "AnnualReturnPct": 5.5,
                "BuyHoldReturnPct": 6.0,
                "MaxDrawdownPct": 4.0,
                "MaxDrawdownBars": 6,
                "VolatilityPct": 9.5,
                "WinRatePct": 55.0,
                "ClosedTrades": 7,
                "AvgWinAmount": 32.0,
                "AvgLossAmount": -14.0,
                "ProfitFactor": 1.8,
                "TransactionCost": 12.3,
                "SlippageCost": 4.5,
            },
            artifacts={"market_data_currency": "HKD", "validation_start": "2024-01-01", "in_sample_window": {"days": 365}},
        )

        self.assertEqual(payload["performance"]["cumulative_return_pct"], 8.0)
        self.assertEqual(payload["performance"]["excess_return_pct"], 2.0)
        self.assertEqual(payload["performance"]["converted_currency"], "CNY")
        self.assertEqual(payload["risk"]["max_drawdown_pct"], 4.0)
        self.assertEqual(payload["risk"]["annual_volatility_pct"], 9.5)
        self.assertEqual(payload["risk"]["drawdown_duration_bars"], 6.0)
        self.assertEqual(payload["trade_quality"]["trade_count"], 7)
        self.assertEqual(payload["trade_quality"]["average_win_amount"], 32.0)
        self.assertEqual(payload["trade_quality"]["average_loss_amount"], -14.0)
        self.assertEqual(payload["trade_quality"]["profit_factor"], 1.8)
        self.assertEqual(payload["validation"]["AnnualVolatilityPct"], 9.5)
        self.assertEqual(payload["validation"]["DrawdownDurationBars"], 6)
        self.assertEqual(payload["explainability"]["parameter_search_summary"]["walk_forward_window_count"], 3)

    def test_fetch_report_initial_detail_preserves_market_and_data_scope(self) -> None:
        report = _build_report()
        with (
            patch("strategy_studio.domains.backtests.service.managed_session", return_value=nullcontext(object())),
            patch("strategy_studio.domains.reports.queries.get_report_summary", return_value=report),
            patch(
                "strategy_studio.domains.reports.data_access.get_report_window_context",
                return_value=(None, []),
            ),
        ):
            payload = fetch_report_initial_detail(7)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["exchange"], "HK")
        self.assertEqual(payload["market_data_provider"], "yahoo")
        self.assertEqual(payload["data_source_kind"], "market_data_series")

    def test_dashboard_snapshot_includes_recent_ingestion_jobs(self) -> None:
        dashboard_module.invalidate_dashboard_snapshot_cache()
        macro_summary = _build_macro_summary()
        stats = {
            "instrument_count": 1,
            "total_bars": 20,
            "by_interval": [{"interval": "1d", "bar_count": 20}],
            "backtest_instrument_count": 1,
            "backtest_total_bars": 20,
            "backtest_by_interval": [{"interval": "1d", "bar_count": 20}],
            "provider_summaries": [],
            "recent_ingestion_jobs": [
                {
                    "id": 18,
                    "provider_key": "yahoo",
                    "provider_name": "Yahoo Finance",
                    "job_type": "yahoo_sync",
                    "status": "running",
                    "targets_total": 1,
                    "targets_completed": 0,
                    "rows_inserted": 0,
                    "rows_updated": 0,
                    "error_count": 0,
                    "requested_at": "2026-06-11 08:00:00+00:00",
                    "completed_at": "",
                    "error_message": "",
                    "target_symbol": "1810.HK",
                    "target_symbol_set": "",
                    "interval": "1d",
                    "requested_via": "api",
                    "summary_json": {},
                }
            ],
            "recent_sync_runs": [],
            # 子任务 5：服务层 fetch_market_data_page_summary 返回的 stats
            # page_summary 自带 coverages / header_summary / management_overview。
            # dashboard 仍复用统计字段，但首页快照不再回传整包 coverages 明细。
            "coverages": [
                {"symbol": "1810.HK", "exchange": "HK", "interval": "1d", "bar_count": 20},
            ],
            "header_summary": {
                "macro_summary": macro_summary,
                "market_counts": [{"key": "HK", "count": 1}],
            },
            "management_overview": {
                "macro_summary": {
                    "health_label": "健康",
                    "status": "ok",
                },
                "price_summary": {"total_symbols": 1},
            },
        }
        with (
            patch("strategy_studio.domains.dashboard.open_session", return_value=nullcontext(object())),
            # 首页快照使用摘要覆盖投影；函数定义在
            # ``strategy_studio.domains.market_data.service``，延迟导入到
            # ``strategy_studio.domains.dashboard`` 的局部命名空间。
            patch(
                "strategy_studio.domains.market_data.service.fetch_dashboard_market_data_summary",
                return_value=stats,
            ),
            patch(
                "strategy_studio.domains.market_data.service.fetch_instrument_coverages",
                return_value=[{"symbol": "1810.HK", "exchange": "HK"}],
            ),
            patch(
                "strategy_studio.domains.backtests.service.fetch_backtest_summary",
                return_value={"active_count": 1, "status_counts": []},
            ),
            patch(
                "strategy_studio.domains.reports.queries.fetch_report_library_summary",
                return_value={"total_count": 1, "market_counts": []},
            ),
            patch("strategy_studio.domains.dashboard.list_backtest_jobs", return_value=[]),
            patch("strategy_studio.domains.dashboard.list_reports", return_value=[]),
        ):
            payload = fetch_dashboard_snapshot(job_limit=6, report_limit=5)

        self.assertEqual(payload["ingestion_jobs"][0]["job_type"], "yahoo_sync")
        self.assertEqual(payload["ingestion_jobs"][0]["target_symbol"], "1810.HK")
        self.assertEqual(payload["stats"]["recent_ingestion_jobs"], [])
        self.assertEqual(payload["stats"]["coverages"], [])
        self.assertEqual(payload["stats"]["backtest_coverages"], [])
        self.assertEqual(payload["stats"]["header_summary"]["market_counts"][0]["key"], "HK")
        self.assertEqual(payload["stats"]["header_summary"]["macro_summary"]["series_count"], 6)
        self.assertIn("management_overview", payload["stats"])
        self.assertEqual(payload["stats"]["management_overview"]["macro_summary"]["health_label"], "健康")
        self.assertIn("reports", payload["header_summary"])
        self.assertNotIn("workflow_runtime", payload)

    def test_dashboard_snapshot_reuses_summary_components_across_limits(self) -> None:
        dashboard_module.invalidate_dashboard_snapshot_cache()
        macro_summary = _build_macro_summary()
        stats = {
            "instrument_count": 1,
            "total_bars": 20,
            "by_interval": [{"interval": "1d", "bar_count": 20}],
            "backtest_instrument_count": 1,
            "backtest_total_bars": 20,
            "backtest_by_interval": [{"interval": "1d", "bar_count": 20}],
            "provider_summaries": [],
            "recent_ingestion_jobs": [],
            "recent_sync_runs": [],
            "coverages": [{"symbol": "1810.HK", "exchange": "HK", "interval": "1d", "bar_count": 20}],
            "header_summary": {"macro_summary": macro_summary, "market_counts": [{"key": "HK", "count": 1}]},
            "management_overview": {"price_summary": {"total_symbols": 1}},
        }
        jobs_payload = [
            {
                "id": 9,
                "status": "running",
                "job_type": "backtest",
                "request_payload": {"symbol": "1810.HK", "interval": "1d", "strategy_kind": "grid"},
                "progress_pct": 30,
                "runtime_details": {},
                "submitted_at": "2026-06-12 08:00:00+00:00",
                "started_at": "2026-06-12 08:01:00+00:00",
                "completed_at": "",
                "error_message": "",
                "reports": [],
            }
        ]
        report_payload = [serialize_report_summary(_build_report())]
        with (
            patch("strategy_studio.domains.dashboard.open_session", return_value=nullcontext(object())),
            patch("strategy_studio.domains.market_data.service.fetch_dashboard_market_data_summary", return_value=stats),
            patch(
                "strategy_studio.domains.backtests.service.fetch_backtest_summary",
                return_value={"active_count": 1, "status_counts": []},
            ) as mock_job_summary,
            patch(
                "strategy_studio.domains.reports.queries.fetch_report_library_summary",
                return_value={"total_count": 1, "market_counts": []},
            ) as mock_report_summary,
            patch("strategy_studio.domains.dashboard.list_backtest_jobs", return_value=["job-a", "job-b"]) as mock_jobs,
            patch("strategy_studio.domains.dashboard.list_reports", return_value=["report-a", "report-b"]) as mock_reports,
            patch("strategy_studio.domains.backtests.service.serialize_backtest_jobs", side_effect=lambda items, _session: [jobs_payload[0] for _ in items]),
            patch("strategy_studio.domains.reports.queries.serialize_report_summary", side_effect=lambda *_args, **_kwargs: report_payload[0]),
        ):
            first = fetch_dashboard_snapshot(job_limit=2, report_limit=2)
            dashboard_module._dashboard_snapshot_cache.invalidate()
            second = fetch_dashboard_snapshot(job_limit=1, report_limit=1)

        self.assertEqual(first["jobs"][0]["id"], 9)
        self.assertEqual(second["jobs"][0]["id"], 9)
        self.assertEqual(first["stats"]["coverages"], [])
        self.assertEqual(second["stats"]["backtest_coverages"], [])
        self.assertEqual(mock_job_summary.call_count, 2)
        self.assertEqual(mock_report_summary.call_count, 2)
        self.assertEqual(mock_jobs.call_count, 2)
        self.assertEqual(mock_reports.call_count, 2)

    def test_workbench_snapshot_aggregates_core_research_payload(self) -> None:
        macro_summary = _build_macro_summary()
        coverages = [
            {"symbol": "1810.HK", "exchange": "HK", "interval": "1d", "bar_count": 100},
            {"symbol": "SPY", "exchange": "US", "interval": "1d", "bar_count": 100},
        ]
        stats = {
            "instrument_count": 2,
            "total_bars": 200,
            "by_interval": [{"interval": "1d", "bar_count": 200}],
            "backtest_instrument_count": 2,
            "backtest_total_bars": 200,
            "backtest_by_interval": [{"interval": "1d", "bar_count": 200}],
            "provider_summaries": [],
            "recent_ingestion_jobs": [],
            "recent_sync_runs": [],
            # 子任务 5：workbench 直接复用服务层 stats 的 coverages /
            # header_summary / management_overview，模拟真实缓存。
            "coverages": coverages,
            "header_summary": {
                "macro_summary": macro_summary,
                "market_counts": [],
            },
            "management_overview": {
                "macro_summary": {
                    "health_label": "健康",
                    "status": "ok",
                },
                "price_summary": {"total_symbols": 2},
            },
        }
        coverages = [
            {"symbol": "1810.HK", "exchange": "HK", "interval": "1d", "bar_count": 100},
            {"symbol": "SPY", "exchange": "US", "interval": "1d", "bar_count": 100},
        ]
        jobs = [
            {
                "id": 9,
                "status": "running",
                "job_type": "backtest",
                "request_payload": {
                    "symbol": "1810.HK",
                    "interval": "1d",
                    "strategy_kind": "grid",
                    "market_data_provider": "yahoo",
                    "market_data_adjustment_kind": "raw",
                },
                "progress_pct": 30,
                "runtime_details": {},
                "submitted_at": "2026-06-12 08:00:00+00:00",
                "started_at": "2026-06-12 08:01:00+00:00",
                "completed_at": "",
                "error_message": "",
                "reports": [],
            }
        ]
        reports = [serialize_report_summary(_build_report())]
        template = SimpleNamespace(
            id=5,
            template_key="grid_default",
            template_name="网格默认模板",
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start="2024-01-01",
            lookback_days=365,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json={},
            parameter_space_json={"spacings": [0.02]},
            description="默认模板",
            is_active=True,
            is_default=True,
            created_at=SimpleNamespace(isoformat=lambda sep=" ": "2026-06-01 00:00:00+00:00"),
            updated_at=SimpleNamespace(isoformat=lambda sep=" ": "2026-06-12 00:00:00+00:00"),
        )
        with (
            patch("strategy_studio.domains.workbench.open_session", return_value=nullcontext(object())),
            patch("strategy_studio.domains.macro_data.service.fetch_macro_chart_summary", return_value=_build_macro_summary()),
            # 子任务 5：workbench 改用带缓存的服务层函数；函数定义在
            # ``strategy_studio.domains.market_data.service``，延迟导入到
            # ``strategy_studio.domains.workbench`` 的局部命名空间。
            patch(
                "strategy_studio.domains.market_data.service.fetch_market_data_page_summary",
                return_value=stats,
            ),
            patch(
                "strategy_studio.domains.market_data.service.fetch_instrument_coverages",
                return_value=coverages,
            ),
            patch("strategy_studio.domains.workbench.list_backtest_coverages", return_value=coverages),
            patch("strategy_studio.domains.workbench.list_backtest_jobs", return_value=["job-a"]),
            patch("strategy_studio.domains.backtests.service.serialize_backtest_jobs", return_value=jobs),
            patch("strategy_studio.domains.workbench.list_reports", return_value=["report-a"]),
            patch("strategy_studio.domains.reports.queries.serialize_report_summary", side_effect=reports),
            # 子任务 2：workbench 不再单独 list_recent_ingestion_jobs 全量拉，
            # 改为复用 stats 切片；同时摘要走 stream_* 投影。
            patch(
                "strategy_studio.domains.workbench.stream_backtest_jobs_for_summary",
                return_value=[
                    {
                        "id": 9,
                        "status": "running",
                        "job_type": "backtest",
                        "interval": "1d",
                        "strategy_kind": "grid",
                        "symbol": "1810.HK",
                        "provider_key": "yahoo",
                        "adjustment_kind": "raw",
                        "submitted_at": "2026-06-12 08:00:00+00:00",
                        "completed_at": None,
                    }
                ],
            ),
            patch("strategy_studio.domains.workbench.stream_reports_for_summary", return_value=[
                {
                    "id": 7,
                    "interval": "1d",
                    "strategy_kind": "grid",
                    "exchange": "HK",
                    "symbol": "1810.HK",
                    "asset_type": "etf",
                    "provider_key": "yahoo",
                    "adjustment_kind": "raw",
                    "data_source_kind": "market_data_series",
                    "created_at": "2026-06-12 00:00:00+00:00",
                    "validation_net_return_pct": 12.5,
                },
            ]),
            patch("strategy_studio.domains.workbench.list_strategy_templates_repo", return_value=[template]),
            patch(
                "strategy_studio.domains.strategies.service.list_strategy_capabilities",
                return_value=[{"strategy_kind": "grid", "display_name": "网格", "supported_intervals": ["1d"]}],
            ),
        ):
            payload = fetch_workbench_snapshot(coverage_limit=1, job_limit=1, report_limit=1, template_limit=1)

        self.assertEqual(payload["coverages"], [coverages[0]])
        self.assertEqual(payload["jobs"][0]["id"], 9)
        self.assertEqual(payload["backtest_summary"]["active_count"], 1)
        self.assertEqual(payload["reports"][0]["id"], 7)
        self.assertEqual(payload["report_summary"]["total_count"], 1)
        self.assertEqual(payload["templates"][0]["template_key"], "grid_default")
        self.assertEqual(payload["strategy_capabilities"][0]["strategy_kind"], "grid")
        self.assertEqual(payload["header_summary"]["data"]["macro_summary"]["yield_series_count"], 4)
        self.assertIn("management_overview", payload["stats"])
        self.assertEqual(payload["stats"]["management_overview"]["price_summary"]["total_symbols"], 2)
        self.assertIn("data", payload["header_summary"])

    def test_fetch_workbench_snapshot_compact_skips_full_coverages(self) -> None:
        compact_summary = {
            "instrument_count": 12,
            "total_bars": 3456,
            "by_interval": [{"interval": "1d", "bar_count": 3456}],
            "backtest_instrument_count": 9,
            "backtest_total_bars": 3000,
            "backtest_by_interval": [{"interval": "1d", "bar_count": 3000}],
            "recent_sync_runs": [],
            "provider_summaries": [{"provider_key": "yahoo", "series_count": 9, "adjustment_kinds": ["raw"]}],
            "recent_ingestion_jobs": [{"id": 21, "status": "running", "job_type": "yahoo_pipeline"}],
        }

        with (
            patch("strategy_studio.domains.workbench.open_session", return_value=nullcontext(object())),
            patch("strategy_studio.domains.workbench.get_market_data_page_summary", return_value=compact_summary),
            patch("strategy_studio.domains.macro_data.service.fetch_macro_chart_summary", return_value=_build_macro_summary()),
            patch("strategy_studio.domains.workbench.list_backtest_coverages", side_effect=AssertionError("compact 模式不应加载全量 backtest_coverages")),
            patch("strategy_studio.domains.workbench.stream_backtest_jobs_for_summary", return_value=[]),
            patch("strategy_studio.domains.workbench.stream_reports_for_summary", return_value=[]),
            patch("strategy_studio.domains.workbench.list_backtest_jobs", return_value=[]),
            patch("strategy_studio.domains.workbench.list_reports", return_value=[]),
            patch("strategy_studio.domains.workbench.list_strategy_templates_repo", return_value=[]),
            patch("strategy_studio.domains.strategies.service.list_strategy_capabilities", return_value=[]),
        ):
            payload = fetch_workbench_snapshot(
                coverage_limit=1,
                job_limit=1,
                report_limit=1,
                template_limit=1,
                compact=True,
            )

        self.assertEqual(payload["coverages"], [])
        self.assertEqual(payload["backtest_coverages"], [])
        self.assertEqual(payload["ingestion_jobs"], compact_summary["recent_ingestion_jobs"])
        self.assertEqual(payload["stats"]["instrument_count"], 12)
        self.assertEqual(payload["header_summary"]["data"]["total_symbols"], 12)
        self.assertIn("management_overview", payload["stats"])

    def test_fetch_backtest_summary_aggregates_status_market_and_data_profile(self) -> None:
        # 子任务 2：fetch_backtest_summary 走 stream_backtest_jobs_for_summary
        # 轻量投影；测试中直接喂扁平化的字段映射。
        jobs = [
            {
                "id": 3,
                "status": "running",
                "job_type": "backtest",
                "interval": "15m",
                "strategy_kind": "grid",
                "symbol": "1810.HK",
                "provider_key": "yahoo",
                "adjustment_kind": "raw",
                "submitted_at": "2026-06-11 08:00:00+00:00",
                "completed_at": None,
            },
            {
                "id": 4,
                "status": "failed",
                "job_type": "backtest",
                "interval": "1d",
                "strategy_kind": "dca",
                "symbol": "SPY",
                "provider_key": "yahoo",
                "adjustment_kind": "raw",
                "submitted_at": "2026-06-11 09:00:00+00:00",
                "completed_at": "2026-06-11 09:05:00+00:00",
            },
        ]
        with (
            patch("strategy_studio.domains.backtests.service.managed_session", return_value=nullcontext(object())),
            patch(
                "strategy_studio.domains.backtests.service.stream_backtest_jobs_for_summary",
                return_value=jobs,
            ),
        ):
            payload = fetch_backtest_summary()

        self.assertEqual(payload["active_count"], 1)
        self.assertEqual(payload["failed_count"], 1)
        self.assertEqual(payload["market_counts"][0]["key"], "HK")
        self.assertEqual(payload["data_profile_counts"][0]["provider_key"], "yahoo")

    def test_fetch_report_library_summary_aggregates_market_and_positive_samples(self) -> None:
        # 子任务 2：fetch_report_library_summary 走 stream_reports_for_summary
        # 轻量投影；测试中直接喂扁平化的字段映射。
        reports = [
            {
                "id": 7,
                "interval": "1d",
                "strategy_kind": "grid",
                "exchange": "HK",
                "symbol": "1810.HK",
                "asset_type": "etf",
                "provider_key": "yahoo",
                "adjustment_kind": "raw",
                "data_source_kind": "market_data_series",
                "created_at": "2026-06-12 00:00:00+00:00",
                "validation_net_return_pct": 12.5,
            },
            {
                "id": 8,
                "interval": "1d",
                "strategy_kind": "grid",
                "exchange": "US",
                "symbol": "SPY",
                "asset_type": "etf",
                "provider_key": "yahoo",
                "adjustment_kind": "raw",
                "data_source_kind": "market_data_series",
                "created_at": "2026-02-02 08:00:00+00:00",
                "validation_net_return_pct": -1.0,
            },
        ]
        with (
            patch("strategy_studio.domains.backtests.service.managed_session", return_value=nullcontext(object())),
            patch(
                "strategy_studio.domains.reports.queries.stream_reports_for_summary",
                return_value=reports,
            ),
        ):
            payload = fetch_report_library_summary()

        self.assertEqual(payload["total_count"], 2)
        self.assertEqual(payload["positive_count"], 1)
        self.assertEqual({item["key"] for item in payload["market_counts"]}, {"HK", "US"})


if __name__ == "__main__":
    unittest.main()
