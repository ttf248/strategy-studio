from __future__ import annotations
from strategy_studio.domains.backtests import report_payload as backtests_report_payload
import strategy_studio.domains.backtests.execution as backtests_execution


from contextlib import AbstractContextManager
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import pandas as pd

from strategy_studio.runtime.cancellation import BacktestCancelled
from strategy_studio.domains.backtests import service as backtests
from strategy_studio.domains.templates import service as template_service
from strategy_studio.domains.backtests.service import BacktestRequest
from strategy_studio.domains.reports import queries as report_queries
from strategy_studio.domains.signals.backtest import run_signal_event_backtest
from strategy_studio.core.strategy.sampling import DeclineWindow
from strategy_studio.core.strategy.sampling import split_in_sample_and_validation
from strategy_studio.core.settings import ExecutionConfig


class _SessionContext(AbstractContextManager):
    """模拟 managed_session 的上下文管理器行为。"""

    def __init__(self, session: object) -> None:
        self.session = session

    def __enter__(self) -> object:
        return self.session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


def _managed_session_factory(session: object):
    """返回一个工厂函数，每次调用创建新的 _SessionContext。"""
    def _factory():
        return _SessionContext(session)
    return _factory


class _SessionDouble:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def flush(self) -> None:
        return None

    def refresh(self, job: object) -> None:
        return None


def _job(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        id=7,
        status="queued",
        progress_pct=0.0,
        started_at=None,
        completed_at=None,
        error_message="",
        request_payload_json=payload,
        runtime_details_json={},
    )


class BacktestServiceTests(unittest.TestCase):
    def test_interval_validation_uses_yahoo_intraday_whitelist(self) -> None:
        self.assertEqual(backtests._validate_backtest_interval("1d"), "1d")
        self.assertEqual(backtests._validate_backtest_interval("15m"), "15m")
        self.assertEqual(backtests._validate_backtest_interval("1m"), "1m")
        with self.assertRaisesRegex(ValueError, "不支持的回测周期"):
            backtests._validate_backtest_interval("3m")

    def test_submit_rejects_bad_interval_before_opening_database_session(self) -> None:
        with patch("strategy_studio.domains.backtests.service.managed_session") as mock_session:
            with self.assertRaisesRegex(ValueError, "不支持的回测周期"):
                backtests.submit_backtest(BacktestRequest(symbol="1810.HK", interval="3m"))
        mock_session.assert_not_called()

    def test_market_backtest_propagates_signal_contract_to_every_run(self) -> None:
        entries = [
            {"symbol": "SPY", "name": "SPDR S&P 500 ETF"},
            {"symbol": "QQQ", "name": "Invesco QQQ"},
        ]
        submitted = {"id": 19, "runs": [{"id": 1}, {"id": 2}]}
        with (
            patch(
                "strategy_studio.domains.market_data.universe_service.list_market_universe_entries",
                return_value=entries,
            ),
            patch(
                "strategy_studio.domains.backtests.experiments.submit_strategy_experiment",
                return_value=submitted,
            ) as mock_submit,
            patch("strategy_studio.domains.backtests.service.invalidate_summary_cache"),
        ):
            result = backtests.submit_market_backtest(
                market_code="US",
                interval="1d",
                backtest_mode="signal",
                signal_key="ema_cross_20_100",
                signal_parameters={"fast_window": 20, "slow_window": 100},
                entry_event_types=["golden_cross"],
                exit_event_types=["death_cross"],
                validation_start="2025-12-27",
                validation_end="2026-06-27",
                max_symbols=2,
            )

        self.assertEqual(result, submitted)
        run_requests = mock_submit.call_args.kwargs["run_requests"]
        self.assertEqual([item.symbol for item in run_requests], ["SPY", "QQQ"])
        for item in run_requests:
            self.assertEqual(item.backtest_mode, "signal")
            self.assertEqual(item.strategy_kind, "signal_event")
            self.assertEqual(item.signal_key, "ema_cross_20_100")
            self.assertEqual(item.entry_event_types, ["golden_cross"])
            self.assertEqual(item.exit_event_types, ["death_cross"])
            self.assertEqual(item.validation_start, "2025-12-27")
            self.assertEqual(item.validation_end, "2026-06-27")

    def test_market_signal_backtest_requires_signal_key(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.universe_service.list_market_universe_entries",
            return_value=[{"symbol": "SPY"}],
        ):
            with self.assertRaisesRegex(ValueError, "signal_key"):
                backtests.submit_market_backtest(
                    market_code="US",
                    backtest_mode="signal",
                    signal_key="",
                )

    def test_enqueue_backtest_request_returns_job_with_runtime(self) -> None:
        session = _SessionDouble()
        job = _job({"symbol": "SPY", "interval": "1d", "jobs": 2})
        request = BacktestRequest(symbol="SPY", interval="1d", strategy_kind="grid", jobs=2)
        with (
            patch("strategy_studio.domains.backtests.service.resolve_backtest_request_payload", return_value=job.request_payload_json),
            patch("strategy_studio.domains.backtests.service.create_backtest_job", return_value=job),
        ):
            result = backtests.enqueue_backtest_request(session, request)

        self.assertIs(result, job)
        self.assertEqual(job.runtime_details_json["stage_key"], "queued")
        self.assertEqual(job.runtime_details_json["requested_parallelism"], 2)

    def test_enqueue_signal_backtest_returns_job_with_runtime(self) -> None:
        session = _SessionDouble()
        job = _job({"symbol": "SPY", "interval": "1d", "backtest_mode": "signal", "jobs": 1})
        request = BacktestRequest(symbol="SPY", interval="1d", backtest_mode="signal", signal_key="ema")
        with (
            patch("strategy_studio.domains.backtests.service.resolve_backtest_request_payload", return_value=job.request_payload_json),
            patch("strategy_studio.domains.backtests.service.create_backtest_job", return_value=job),
        ):
            result = backtests.enqueue_backtest_request(session, request)

        self.assertIs(result, job)
        self.assertEqual(job.runtime_details_json["stage_key"], "queued")

    def test_execute_marks_bad_payload_failed_without_unbound_payload(self) -> None:
        session = _SessionDouble()
        job = _job({"jobs": 3, "interval": "1d"})

        def _mark_failed(_session: object, target_job: SimpleNamespace, error_message: str) -> None:
            target_job.status = "failed"
            target_job.error_message = error_message

        with (
            patch("strategy_studio.domains.backtests.execution.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.execution.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.job_runtime.mark_job_progress", side_effect=lambda _s, target_job, pct: setattr(target_job, "progress_pct", pct)),
            patch("strategy_studio.domains.backtests.execution.mark_job_failed", side_effect=_mark_failed),
        ):
            result = backtests_execution.execute_next_job(preferred_job_id=7, worker_name="unit-test-worker")

        self.assertIsNone(result)
        self.assertEqual(job.status, "failed")
        self.assertIn("BacktestRequest", job.error_message)
        self.assertNotIn("UnboundLocalError", job.error_message)
        self.assertEqual(job.runtime_details_json["requested_parallelism"], 3)
        self.assertEqual(session.rollbacks, 0)

    def test_execute_marks_cancelled_when_workflow_raises_cancelled(self) -> None:
        session = _SessionDouble()
        job = _job({"symbol": "1810.HK", "interval": "1d", "jobs": 2})
        price_snapshot = SimpleNamespace(
            frame=object(),
            source_label="database://unit-test",
            source_kind="market_data_series",
            provider_key="yahoo",
            adjustment_kind="raw",
            currency="HKD",
        )

        with (
            patch("strategy_studio.domains.backtests.execution.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.execution.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.job_runtime.mark_job_progress", side_effect=lambda _s, target_job, pct: setattr(target_job, "progress_pct", pct)),
            patch("strategy_studio.domains.backtests.execution.load_backtest_price_frame_from_database", return_value=price_snapshot),
            patch("strategy_studio.domains.backtests.execution.get_instrument_by_symbol", return_value=SimpleNamespace(id=1)),
            patch("strategy_studio.domains.backtests.execution.run_full_workflow", side_effect=BacktestCancelled("stop")) as mock_workflow,
            patch("strategy_studio.domains.backtests.execution.create_backtest_report") as mock_create_report,
        ):
            result = backtests_execution.execute_next_job(preferred_job_id=7, worker_name="unit-test-worker")

        self.assertEqual(result, 7)
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(job.runtime_details_json["stage_key"], "cancelled")
        self.assertEqual(job.runtime_details_json["requested_parallelism"], 2)
        self.assertEqual(job.runtime_details_json["effective_parallelism"], 2)
        mock_workflow.assert_called_once()
        workflow_kwargs = mock_workflow.call_args.kwargs
        self.assertIn("should_cancel", workflow_kwargs)
        self.assertIn("on_progress", workflow_kwargs)
        mock_create_report.assert_not_called()

    def test_execute_writes_standard_report_metric_groups(self) -> None:
        session = _SessionDouble()
        job = _job(
            {
                "symbol": "1810.HK",
                "interval": "1d",
                "jobs": 1,
                "validation_start": "2024-01-03",
                "strategy_kind": "ma_cross",
            }
        )
        price_snapshot = SimpleNamespace(
            frame=pd.DataFrame({"Close": [10.0, 10.8]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"])),
            source_label="database://unit-test",
            source_kind="market_data_series",
            provider_key="yahoo",
            adjustment_kind="raw",
            currency="HKD",
        )
        workflow_result = {
            "optimization": {
                "best_run": {
                    "summary": {
                        "StartDate": "2024-01-02",
                        "Score": 9.8,
                        "WalkForwardWindowCount": 2,
                    }
                },
                "decline_window": DeclineWindow(
                    peak_date="2024-01-02",
                    peak_price=10.8,
                    entry_date="2024-01-02",
                    entry_price=10.0,
                    sample_start="2024-01-02",
                    sample_end="2024-01-02",
                    validation_start="2024-01-03",
                ),
            },
            "validation": {
                "run": {
                    "summary": {
                        "EndDate": "2024-01-05",
                        "NetReturnPct": 5.0,
                        "AnnualReturnPct": 4.2,
                        "BuyHoldReturnPct": 2.5,
                        "MaxDrawdownPct": 1.8,
                        "AnnualVolatilityPct": 6.3,
                        "ClosedTrades": 2,
                        "TransactionCost": 3.0,
                        "SlippageCost": 1.2,
                        "TotalCapital": 100000.0,
                    },
                    "equity_curve": pd.DataFrame(
                        {"Equity": [100000.0, 104000.0, 103200.0, 105000.0], "DrawdownPct": [0.0, -0.01, -0.018, 0.0]},
                        index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]),
                    ),
                    "trades": pd.DataFrame(
                        [
                            {
                                "ExitTime": "2024-01-03",
                                "Size": 100,
                                "ExitPrice": 10.8,
                                "Commission": 3.0,
                                "SlippageCost": 1.2,
                                "Tag": "ma_cross",
                                "PnL": 500.0,
                            },
                            {
                                "ExitTime": "2024-01-04",
                                "Size": 100,
                                "ExitPrice": 10.2,
                                "Commission": 0.0,
                                "SlippageCost": 0.0,
                                "Tag": "ma_cross",
                                "PnL": -120.0,
                            }
                        ]
                    ),
                    "events": pd.DataFrame(
                        [
                            {
                                "Date": "2024-01-02",
                                "EventType": "ma_cross_buy",
                                "Price": 10.0,
                                "Note": "cross",
                            }
                        ]
                    ),
                }
            },
        }
        created_report = SimpleNamespace(id=18)

        def _mark_completed(_session: object, target_job: SimpleNamespace) -> None:
            target_job.status = "completed"

        with (
            patch("strategy_studio.domains.backtests.execution.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.execution.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.job_runtime.mark_job_progress", side_effect=lambda _s, target_job, pct: setattr(target_job, "progress_pct", pct)),
            patch("strategy_studio.domains.backtests.execution.load_backtest_price_frame_from_database", return_value=price_snapshot),
            patch("strategy_studio.domains.backtests.execution.get_instrument_by_symbol", return_value=SimpleNamespace(id=1)),
            patch("strategy_studio.domains.backtests.execution.run_full_workflow", return_value=workflow_result),
            patch("strategy_studio.domains.backtests.execution.create_backtest_report", return_value=created_report) as mock_create_report,
            patch("strategy_studio.domains.backtests.execution.replace_report_details") as mock_replace_details,
            patch("strategy_studio.domains.backtests.execution.mark_job_completed", side_effect=_mark_completed),
        ):
            result = backtests_execution.execute_next_job(preferred_job_id=7, worker_name="unit-test-worker")

        self.assertEqual(result, 7)
        self.assertEqual(job.status, "completed")
        self.assertEqual(mock_replace_details.call_count, 1)
        summary_metrics = mock_create_report.call_args.kwargs["summary_metrics"]
        self.assertEqual(summary_metrics["performance"]["cumulative_return_pct"], 5.0)
        self.assertEqual(summary_metrics["performance"]["converted_currency"], "CNY")
        self.assertEqual(summary_metrics["risk"]["max_drawdown_pct"], 1.8)
        self.assertEqual(summary_metrics["risk"]["drawdown_duration_bars"], 2.0)
        self.assertEqual(summary_metrics["risk"]["drawdown_duration_days"], 2.0)
        self.assertEqual(summary_metrics["risk_adjusted"]["sharpe_ratio"], 0.0)
        self.assertEqual(summary_metrics["trade_quality"]["trade_count"], 2)
        self.assertEqual(summary_metrics["trade_quality"]["transaction_cost"], 3.0)
        self.assertEqual(summary_metrics["trade_quality"]["average_win_amount"], 500.0)
        self.assertEqual(summary_metrics["trade_quality"]["average_loss_amount"], -120.0)
        self.assertAlmostEqual(summary_metrics["trade_quality"]["profit_loss_ratio"], 500.0 / 120.0, places=6)
        self.assertAlmostEqual(summary_metrics["trade_quality"]["profit_factor"], 500.0 / 120.0, places=6)
        self.assertEqual(summary_metrics["validation"]["AvgWinAmount"], 500.0)
        self.assertEqual(summary_metrics["validation"]["AvgLossAmount"], -120.0)
        self.assertEqual(summary_metrics["validation"]["MaxDrawdownBars"], 2)
        self.assertEqual(summary_metrics["validation"]["MaxDrawdownDays"], 2.0)
        self.assertEqual(summary_metrics["explainability"]["sample_split"]["validation_start"], "2024-01-03")
        self.assertEqual(summary_metrics["explainability"]["parameter_search_summary"]["walk_forward_window_count"], 2)
        artifacts = mock_create_report.call_args.kwargs["artifacts"]
        self.assertEqual(artifacts["market_data_currency"], "HKD")

    def test_template_payload_keeps_empty_validation_start_for_full_history_backtest(self) -> None:
        template = SimpleNamespace(
            id=8,
            is_active=True,
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start="2026-01-01",
            lookback_days=120,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json={"commission_bps": 8, "slippage_bps": 2, "max_position_ratio": 0.95},
            parameter_space_json={"spacings": [0.03], "grid_counts": [4], "take_profits": [0.03]},
            template_key="grid_daily",
            template_name="Grid Daily",
            description="",
            is_default=True,
        )
        request = BacktestRequest(symbol="SPY", interval="1d", strategy_kind="grid", template_id=8, validation_start="")

        with patch("strategy_studio.domains.templates.service.get_strategy_template", return_value=template):
            payload = template_service.resolve_backtest_request_payload(request, session=object())

        self.assertIsNone(payload["validation_start"])

    def test_resolve_payload_propagates_validation_end(self) -> None:
        """``validation_end`` 应随请求 / 模板一并进入 merge payload。"""
        template = SimpleNamespace(
            id=8,
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start="2024-01-01",
            validation_end="2026-01-01",
            lookback_days=120,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json={"commission_bps": 8, "slippage_bps": 2, "max_position_ratio": 0.95},
            parameter_space_json={"spacings": [0.03], "grid_counts": [4], "take_profits": [0.03]},
            template_key="grid_daily",
            template_name="Grid Daily",
            description="",
            is_default=True,
            is_active=True,
        )
        request = BacktestRequest(
            symbol="SPY",
            interval="1d",
            strategy_kind="grid",
            template_id=8,
            validation_start="",
            validation_end="2026-06-01",
        )

        with patch("strategy_studio.domains.templates.service.get_strategy_template", return_value=template):
            payload = template_service.resolve_backtest_request_payload(request, session=object())

        self.assertEqual(payload["validation_start"], None)
        self.assertEqual(payload["validation_end"], "2026-06-01")

    def test_resolve_payload_clears_validation_window_for_intraday(self) -> None:
        """分钟线策略应同时清空 ``validation_start`` 与 ``validation_end``，避免被误用。"""
        template = SimpleNamespace(
            id=8,
            strategy_kind="grid",
            interval="15m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=0.25,
            jobs=1,
            execution_overrides_json={},
            parameter_space_json={"spacings": [0.01], "grid_counts": [4], "take_profits": [0.01]},
            template_key="grid_15m",
            template_name="Grid 15m",
            description="",
            is_default=True,
            is_active=True,
        )
        request = BacktestRequest(
            symbol="SPY",
            interval="15m",
            strategy_kind="grid",
            template_id=8,
            validation_start="2025-01-01",
            validation_end="2025-12-31",
        )

        with patch("strategy_studio.domains.templates.service.get_strategy_template", return_value=template):
            payload = template_service.resolve_backtest_request_payload(request, session=object())

        self.assertEqual(payload["validation_start"], "")
        self.assertEqual(payload["validation_end"], "")

    def test_empty_validation_start_uses_full_daily_price_history(self) -> None:
        frame = pd.DataFrame(
            {"Close": [10.0, 10.8, 10.2, 11.0]},
            index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]),
        )

        window, in_sample, validation = split_in_sample_and_validation(frame, validation_start=None, lookback_days=120)

        self.assertEqual(window.sample_start, "2024-01-02")
        self.assertEqual(window.sample_end, "2024-01-05")
        self.assertEqual(window.validation_start, "2024-01-02")
        pd.testing.assert_frame_equal(in_sample, frame)
        pd.testing.assert_frame_equal(validation, frame)

    def test_signal_event_backtest_generates_standard_run_result(self) -> None:
        frame = pd.DataFrame(
            {
                "Date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03"]),
                "Open": [10.0, 10.5, 11.0],
                "High": [10.2, 10.8, 11.2],
                "Low": [9.8, 10.3, 10.9],
                "Close": [10.0, 10.5, 11.0],
                "Volume": [1000, 1200, 1300],
            }
        )
        events = [
            SimpleNamespace(
                bar_time=pd.Timestamp("2026-01-01").to_pydatetime(),
                event_type="composite_buy",
                label="买入 / 综合信号",
                price=10.0,
            ),
            SimpleNamespace(
                bar_time=pd.Timestamp("2026-01-03").to_pydatetime(),
                event_type="composite_sell",
                label="卖出 / 综合信号",
                price=11.0,
            ),
        ]
        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=events):
            result = run_signal_event_backtest(
                session=object(),
                price_frame=frame,
                series_id=5,
                symbol="SPY",
                interval="1d",
                signal_key="composite_daily_signal",
                signal_parameters=None,
                entry_event_types=["composite_buy"],
                exit_event_types=["composite_sell"],
                execution_config=ExecutionConfig(profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0),
            )

        self.assertEqual(result["summary"]["BacktestMode"], "signal")
        self.assertEqual(result["summary"]["SignalKey"], "composite_daily_signal")
        self.assertEqual(result["summary"]["ClosedTrades"], 1)
        self.assertGreater(result["summary"]["NetReturnPct"], 0)
        self.assertEqual(len(result["trades"]), 1)
        self.assertEqual(result["trades"].iloc[0]["Tag"], "signal_force_exit")
        self.assertFalse(result["equity_curve"].empty)

    def test_build_event_rows_replaces_nan_payload_values_before_jsonb_insert(self) -> None:
        run_result = {
            "events": pd.DataFrame(
                [
                    {
                        "Date": "2026-01-03",
                        "EventType": "death_cross",
                        "Price": float("nan"),
                        "PnL": float("nan"),
                        "SignalValues": {"ema20": 10.5, "ema100": float("nan")},
                    }
                ]
            )
        }

        rows = backtests_report_payload._build_event_rows(run_result)

        self.assertEqual(rows[0]["price"], 0.0)
        self.assertIsNone(rows[0]["payload_json"]["PnL"])
        self.assertIsNone(rows[0]["payload_json"]["SignalValues"]["ema100"])

    def test_signal_event_backtest_ignores_event_price_and_uses_next_open(self) -> None:
        frame = pd.DataFrame(
            {
                "Date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03"]),
                "Open": [10.0, 10.5, 11.0],
                "High": [10.2, 10.8, 11.2],
                "Low": [9.8, 10.3, 10.9],
                "Close": [10.0, 10.5, 11.0],
                "Volume": [1000, 1200, 1300],
            }
        )
        events = [
            SimpleNamespace(
                bar_time=pd.Timestamp("2026-01-01").to_pydatetime(),
                event_type="composite_buy",
                label="买入 / 综合信号",
                price=float("nan"),
            ),
            SimpleNamespace(
                bar_time=pd.Timestamp("2026-01-03").to_pydatetime(),
                event_type="composite_sell",
                label="卖出 / 综合信号",
                price=float("nan"),
            ),
        ]

        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=events):
            result = run_signal_event_backtest(
                session=object(),
                price_frame=frame,
                series_id=5,
                symbol="SPY",
                interval="1d",
                signal_key="composite_daily_signal",
                signal_parameters=None,
                entry_event_types=["composite_buy"],
                exit_event_types=["composite_sell"],
                execution_config=ExecutionConfig(profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0),
            )

        self.assertEqual(float(result["events"].iloc[0]["Price"]), 10.5)
        self.assertEqual(float(result["events"].iloc[1]["Price"]), 11.0)
        self.assertAlmostEqual(float(result["trades"].iloc[0]["PnL"]), 9523.5, places=6)

    def test_delete_backtest_report_returns_deleted_payload(self) -> None:
        session = _SessionDouble()
        report = SimpleNamespace(id=18, job_id=7)

        with (
            patch("strategy_studio.domains.reports.queries.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.reports.queries.get_report_summary", return_value=report),
            patch("strategy_studio.domains.reports.queries.delete_report") as mock_delete,
        ):
            payload = report_queries.delete_backtest_report(18)

        self.assertEqual(payload, {"report_id": 18, "job_id": 7, "deleted": True, "status": "deleted"})
        mock_delete.assert_called_once_with(session, report)
        self.assertEqual(session.commits, 1)

    def test_delete_backtest_report_handles_missing_report(self) -> None:
        session = _SessionDouble()

        with (
            patch("strategy_studio.domains.reports.queries.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.reports.queries.get_report_summary", return_value=None),
            patch("strategy_studio.domains.reports.queries.delete_report") as mock_delete,
        ):
            payload = report_queries.delete_backtest_report(99)

        self.assertEqual(payload, {"report_id": 99, "job_id": None, "deleted": False, "status": "not_found"})
        mock_delete.assert_not_called()
        self.assertEqual(session.commits, 0)

    def test_delete_backtest_job_record_returns_deleted_payload(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(id=7, status="failed")

        with (
            patch("strategy_studio.domains.backtests.service.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.service.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.service.delete_backtest_job", return_value=2) as mock_delete,
        ):
            payload = backtests.delete_backtest_job_record(7)

        self.assertEqual(payload, {"job_id": 7, "deleted": True, "deleted_report_count": 2, "status": "deleted", "forced": False})
        mock_delete.assert_called_once_with(session, job)
        self.assertEqual(session.commits, 1)

    def test_delete_backtest_job_record_blocks_active_job(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(id=8, status="running")

        with (
            patch("strategy_studio.domains.backtests.service.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.service.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.service.delete_backtest_job") as mock_delete,
        ):
            payload = backtests.delete_backtest_job_record(8)

        self.assertEqual(payload, {"job_id": 8, "deleted": False, "deleted_report_count": 0, "status": "active", "forced": False})
        mock_delete.assert_not_called()
        self.assertEqual(session.commits, 0)

    def test_delete_backtest_job_record_force_deletes_active_job(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(id=8, status="cancel_requested")

        with (
            patch("strategy_studio.domains.backtests.service.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.service.get_backtest_job", return_value=job),
            patch("strategy_studio.domains.backtests.service.delete_backtest_job", return_value=1) as mock_delete,
        ):
            payload = backtests.delete_backtest_job_record(8, force=True)

        self.assertEqual(payload, {"job_id": 8, "deleted": True, "deleted_report_count": 1, "status": "deleted", "forced": True})
        mock_delete.assert_called_once_with(session, job)
        self.assertEqual(session.commits, 1)

    def test_delete_backtest_jobs_delete_all_tracks_force_summary(self) -> None:
        session = _SessionDouble()
        jobs = [
            SimpleNamespace(id=11, status="cancel_requested"),
            SimpleNamespace(id=9, status="failed"),
        ]

        with (
            patch("strategy_studio.domains.backtests.service.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.backtests.service.list_backtest_jobs", return_value=jobs),
            patch("strategy_studio.domains.backtests.service.delete_backtest_job", side_effect=[0, 2]) as mock_delete,
        ):
            payload = backtests.delete_backtest_jobs([], force=True, delete_all=True)

        self.assertEqual(payload["requested_count"], 2)
        self.assertEqual(payload["deleted_count"], 2)
        self.assertEqual(payload["deleted_report_count"], 2)
        self.assertEqual(payload["status"], "deleted")
        self.assertTrue(payload["force"])
        self.assertTrue(payload["delete_all"])
        self.assertEqual(payload["results"][0], {"job_id": 11, "deleted": True, "deleted_report_count": 0, "status": "deleted", "forced": True})
        self.assertEqual(payload["results"][1], {"job_id": 9, "deleted": True, "deleted_report_count": 2, "status": "deleted", "forced": False})
        self.assertEqual(mock_delete.call_count, 2)
        self.assertEqual(session.commits, 1)


class ValidationWindowClippingTests(unittest.TestCase):
    """验证 ``_clip_price_frame_to_validation_window`` 的窗口裁剪行为。"""

    def _frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            {"Close": [10.0, 10.5, 11.0, 11.5, 12.0, 12.5]},
            index=pd.to_datetime(
                ["2023-01-01", "2023-04-01", "2023-07-01", "2023-10-01", "2024-01-01", "2024-04-01"]
            ),
        )

    def test_daily_strategy_extends_left_by_lookback(self) -> None:
        frame = self._frame()
        clipped, end = backtests_execution._clip_price_frame_to_validation_window(
            frame,
            validation_start="2023-10-01",
            validation_end="2024-01-01",
            lookback_days=120,
            interval="1d",
            backtest_mode="strategy",
        )
        # 左端要从 2023-10-01 往前回退 120+1 天，落在 2023-06-03 之前。
        self.assertEqual(clipped.index.min(), pd.Timestamp("2023-07-01"))
        self.assertEqual(clipped.index.max(), pd.Timestamp("2024-01-01"))
        self.assertEqual(end, "2024-01-01")

    def test_intraday_strategy_keeps_left_and_caps_right(self) -> None:
        frame = self._frame()
        clipped, end = backtests_execution._clip_price_frame_to_validation_window(
            frame,
            validation_start=None,
            validation_end="2023-10-01",
            lookback_days=None,
            interval="15m",
            backtest_mode="strategy",
        )
        # 分钟线左端不动；右端夹紧到 2023-10-01。
        self.assertEqual(clipped.index.min(), frame.index.min())
        self.assertEqual(clipped.index.max(), pd.Timestamp("2023-10-01"))
        self.assertEqual(end, "2023-10-01")

    def test_signal_mode_crops_both_sides(self) -> None:
        frame = self._frame()
        clipped, end = backtests_execution._clip_price_frame_to_validation_window(
            frame,
            validation_start="2023-07-01",
            validation_end="2024-01-01",
            lookback_days=120,
            interval="1d",
            backtest_mode="signal",
        )
        self.assertEqual(clipped.index.min(), pd.Timestamp("2023-07-01"))
        self.assertEqual(clipped.index.max(), pd.Timestamp("2024-01-01"))

    def test_rejects_inverted_window(self) -> None:
        with self.assertRaises(ValueError):
            backtests_execution._clip_price_frame_to_validation_window(
                self._frame(),
                validation_start="2024-02-01",
                validation_end="2024-01-01",
                lookback_days=120,
                interval="1d",
                backtest_mode="strategy",
            )

    def test_empty_after_clip_raises(self) -> None:
        with self.assertRaises(ValueError):
            backtests_execution._clip_price_frame_to_validation_window(
                self._frame(),
                validation_start="2099-01-01",
                validation_end="2099-02-01",
                lookback_days=120,
                interval="1d",
                backtest_mode="strategy",
            )

    def test_non_dataframe_frame_passthrough(self) -> None:
        # 单测里偶尔会用 object() 占位，应原样返回不抛错。
        placeholder = object()
        frame, end = backtests_execution._clip_price_frame_to_validation_window(
            placeholder,
            validation_start="2023-10-01",
            validation_end=None,
            lookback_days=120,
            interval="1d",
        )
        self.assertIs(frame, placeholder)
        self.assertIsNone(end)


class BuildTradeRowsPostTradeMetricsTests(unittest.TestCase):
    """验证 _build_trade_rows 输出里包含"本次交易后"回撤 / 滚动夏普 / 累计收益。"""

    def test_build_trade_rows_adds_cumulative_pnl_return_drawdown_and_sharpe(self) -> None:
        import math

        from strategy_studio.domains.backtests.report_payload import _build_per_trade_lookups, _build_trade_rows

        dates = pd.to_datetime(
            [
                "2026-01-01",
                "2026-01-02",
                "2026-01-03",
                "2026-01-04",
                "2026-01-05",
            ]
        )
        equity_curve = pd.DataFrame(
            {
                "Equity": [200000.0, 200500.0, 201200.0, 200800.0, 202100.0],
                "DrawdownPct": [0.0, 0.0, 0.0, -0.004, 0.0],
            },
            index=pd.DatetimeIndex(dates, name="Date"),
        )
        trades_df = pd.DataFrame(
            {
                "EntryTime": pd.to_datetime(["2026-01-01", "2026-01-03"]),
                "ExitTime": pd.to_datetime(["2026-01-02", "2026-01-05"]),
                "Size": [10, 10],
                "EntryPrice": [10.0, 10.5],
                "ExitPrice": [10.05, 10.6],
                "Commission": [1.0, 1.0],
                "SlippageCost": [0.5, 0.5],
                "Tag": ["exit", "exit"],
                "PnL": [50.0, 100.0],
                "Note": ["", ""],
            }
        )
        run_result = {
            "trades": trades_df,
            "equity_curve": equity_curve,
            "summary": {"TotalCapital": 200000.0},
        }
        drawdown_at, sharpe_at = _build_per_trade_lookups(run_result)
        # 滚动夏普在 2026-01-05 时，returns=[0.0025, 0.0035, -0.002, 0.0065]
        # 累计 4 个点；mean ≈ 0.002625，std ≈ 0.0032，sharpe = mean/std * sqrt(252) ≈ 12.99
        sharpe_value = sharpe_at.get(pd.Timestamp("2026-01-05"))
        self.assertIsNotNone(sharpe_value)
        self.assertTrue(math.isfinite(sharpe_value))
        # DrawdownPct 在 2026-01-04 时刻是 -0.004
        self.assertAlmostEqual(drawdown_at[pd.Timestamp("2026-01-04")], -0.004, places=6)

        rows = _build_trade_rows(run_result)
        self.assertEqual(len(rows), 2)
        # 按 ExitTime 排序：第一笔 2026-01-02，第二笔 2026-01-05
        first, second = rows
        # 累计盈亏 / 累计收益要按时间顺序滚动
        self.assertEqual(first["cumulative_pnl"], 50.0)
        self.assertAlmostEqual(first["cumulative_return_pct"], 0.025, places=6)
        self.assertEqual(second["cumulative_pnl"], 150.0)
        self.assertAlmostEqual(second["cumulative_return_pct"], 0.075, places=6)
        # "本次交易后"回撤与夏普是按 ExitTime 在 equity_curve 上的取值
        self.assertEqual(first["drawdown_at_trade_pct"], 0.0)
        self.assertEqual(second["drawdown_at_trade_pct"], 0.0)
        # 2026-01-05 时刻的滚动夏普值
        self.assertAlmostEqual(second["rolling_sharpe_at_trade"], sharpe_value, places=4)
        # 2026-01-02 时刻只有 1 个 return，std=0 → sharpe=0
        self.assertEqual(first["rolling_sharpe_at_trade"], 0.0)

    def test_build_trade_rows_tolerates_missing_equity_curve(self) -> None:
        from strategy_studio.domains.backtests.report_payload import _build_trade_rows

        trades_df = pd.DataFrame(
            {
                "EntryTime": pd.to_datetime(["2026-01-01"]),
                "ExitTime": pd.to_datetime(["2026-01-02"]),
                "Size": [10],
                "EntryPrice": [10.0],
                "ExitPrice": [10.5],
                "Commission": [0.0],
                "SlippageCost": [0.0],
                "Tag": ["exit"],
                "PnL": [50.0],
                "Note": [""],
            }
        )
        rows = _build_trade_rows(
            {"trades": trades_df, "equity_curve": None, "summary": {"TotalCapital": 200000.0}}
        )
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["drawdown_at_trade_pct"])
        self.assertIsNone(rows[0]["rolling_sharpe_at_trade"])
        self.assertEqual(rows[0]["cumulative_pnl"], 50.0)


class ReportsCsvSchemaTests(unittest.TestCase):
    """回归：报告库 CSV 导出要能从 cumulative_return_pct 读到累计收益。"""

    def test_render_reports_csv_lines_uses_cumulative_return_pct(self) -> None:
        from strategy_studio.domains.reports.queries import render_reports_csv_lines

        report = {
            "id": 1,
            "report_name": "SPY 1d",
            "symbol": "SPY",
            "interval": "1d",
            "strategy_kind": "signal_event",
            "created_at": "2026-01-01",
            # 新 schema：写库时是 cumulative_return_pct
            "summary_metrics": {
                "performance": {"cumulative_return_pct": 12.5},
                "risk": {"max_drawdown_pct": -5.4},
                "risk_adjusted": {"sharpe_ratio": 1.5},
            },
        }
        csv_text = "".join(render_reports_csv_lines([report]))
        # 表头是 net_return_pct（CSV 列名保持不变以兼容下游）
        self.assertIn("id,report_name,symbol,interval,strategy_kind,net_return_pct,max_drawdown_pct,sharpe_ratio,created_at", csv_text)
        # 数据行能拿到 12.5（而不是空字符串）
        data_row = csv_text.strip().splitlines()[-1]
        self.assertIn("12.5", data_row)
        self.assertIn("1.5", data_row)
        self.assertIn("-5.4", data_row)

    def test_render_reports_csv_lines_falls_back_to_net_return_pct(self) -> None:
        """老 schema 报告（早期写库或 fixture 用的）也能被读到。"""
        from strategy_studio.domains.reports.queries import render_reports_csv_lines

        report = {
            "id": 1,
            "report_name": "SPY 1d",
            "symbol": "SPY",
            "interval": "1d",
            "strategy_kind": "dca",
            "created_at": "2026-01-01",
            "summary_metrics": {
                "performance": {"net_return_pct": 8.8},  # 老 schema
                "risk": {"max_drawdown_pct": -3.3},
                "risk_adjusted": {"sharpe_ratio": 0.9},
            },
        }
        csv_text = "".join(render_reports_csv_lines([report]))
        data_row = csv_text.strip().splitlines()[-1]
        self.assertIn("8.8", data_row)


if __name__ == "__main__":
    unittest.main()
