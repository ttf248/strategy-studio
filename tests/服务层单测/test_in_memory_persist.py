"""子任务 3：CLI 内存通道批量落库到 ``backtest_reports`` + ``StrategyExperiment``。

覆盖：
- ``persist_in_memory_backtest_runs`` 在 N 个 run 全部成功时返回 N 个 report_id
  + 1 个 experiment_id；
- 入库失败不抛出（fail-soft），返回 ``persisted=0`` + error 字段；
- 空成功样本集合（全部 failed 或 runs=[]）走快速退出；
- failed run 被过滤，不进入持久化；
- 事件行（BacktestEvent 子表）能从 list-of-dict 和 DataFrame 两种形态
  正确翻译并落入 ``replace_report_details``，覆盖单合约 / 滚动 / 合约池
  三个 executor 入口。
"""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from strategy_studio.domains.backtests.persistence import _normalize_event_rows, persist_in_memory_backtest_runs


def _make_run(
    symbol: str,
    validation_start: str,
    validation_end: str,
    net: float,
    *,
    events: object | None = None,
) -> dict[str, object]:
    """构造一个 in-memory run dict，结构与 executor 3 个路径产出一致。"""

    return {
        "symbol": symbol,
        "name": symbol,
        "window_label": f"{validation_start}~{validation_end}",
        "validation_start": validation_start,
        "validation_end": validation_end,
        "dataset_start": "2021-01-04",
        "dataset_end": "2026-01-04",
        "status": "succeeded",
        "strategy_kind": "signal_event",
        "summary": {
            "StrategyKind": "signal_event",
            "NetReturnPct": net,
            "AnnualReturnPct": 3.5,
            "BuyHoldReturnPct": 22.9,
            "MaxDrawdownPct": -23.45,
            "SharpeRatio": 0.31,
            "WinRatePct": 50.0,
            "ClosedTrades": 12,
            "TotalCapital": 200000.0,
            "FinalEquity": 234791.03,
            "PeakEquityInWindow": 270000.0,
            "TroughEquityInWindow": 180000.0,
            "PeakReturnPctInWindow": 35.0,
            "TroughReturnPctInWindow": -10.0,
            "PeakBarTimeInWindow": "2022-06-15 00:00:00",
            "TroughBarTimeInWindow": "2024-08-10 00:00:00",
        },
        "equity_curve": [
            {"curve_time": "2021-01-04 00:00:00", "equity": 200000.0, "return_pct": 0.0, "drawdown_pct": 0.0},
            {"curve_time": "2026-01-04 00:00:00", "equity": 234791.03, "return_pct": 17.4, "drawdown_pct": -23.45},
        ],
        "trades": [
            {
                "trade_time": "2021-06-30 00:00:00",
                "side": "sell",
                "price": 100.0,
                "quantity": 1000,
                "amount": 100000.0,
                "fee": 0.0,
                "slippage_cost": 0.0,
                "trade_type": "death_cross",
                "note": "0.0",
                "pnl": 0.0,
                "cumulative_pnl": 0.0,
                "cumulative_return_pct": 0.0,
            }
        ],
        "events": events
        if events is not None
        else [
            {
                "event_time": "2021-06-29 00:00:00",
                "event_type": "death_cross",
                "price": 100.0,
                "payload": {},
            }
        ],
    }


def _mock_session_with_instrument() -> MagicMock:
    """构造一个 mock session：``get_instrument_by_symbol`` 返回一个非 None
    Instrument；``create_backtest_report`` 返回带 ``id`` 的报告。"""

    session = MagicMock()
    instrument = MagicMock()
    instrument.id = 1
    session.scalar.return_value = instrument
    return session


class InMemoryPersistTests(unittest.TestCase):
    def test_persist_succeeds_creates_reports_and_experiment(self) -> None:
        report_ids_box: list[int] = [101, 102]
        session = _mock_session_with_instrument()

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        def _fake_create_experiment(*args, **kwargs):
            experiment = MagicMock()
            experiment.id = 999
            return experiment

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details") as mock_replace, \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed") as mock_complete, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job") as mock_job:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False
            mock_job.return_value.id = 1

            runs = [
                _make_run("SPY", "2016-06-30", "2021-06-30", 45.33),
                _make_run("SPY", "2017-06-30", "2022-06-30", 17.40),
            ]
            result = persist_in_memory_backtest_runs(
                task_name="单元测试任务",
                run_key="unit_test_run",
                source_label="yahoo:raw",
                source_path="outputs/cli-reports/unit/index.html",
                runs=runs,
                interval="1d",
                signal_key="ema_cross_20_100",
                signal_parameters={"fast_span": 20, "slow_span": 100},
                signal_parameter_hash="unit-test-hash",
                entry_event_types=["golden_cross"],
                exit_event_types=["death_cross"],
                execution_summary={"position_sizing_kind": "full"},
            )

        self.assertEqual(result["persisted"], 2)
        self.assertEqual(result["report_ids"], [101, 102])
        self.assertEqual(result["experiment_id"], 999)
        self.assertEqual(mock_replace.call_count, 2)

    def test_persist_empty_succeeded_returns_zero(self) -> None:
        result = persist_in_memory_backtest_runs(
            task_name="空",
            run_key="empty",
            source_label="",
            source_path="",
            runs=[],
            interval="1d",
            signal_key="x",
            signal_parameters={},
            signal_parameter_hash="",
            entry_event_types=[],
            exit_event_types=[],
            execution_summary={},
        )
        self.assertEqual(result["persisted"], 0)
        self.assertEqual(result["report_ids"], [])
        self.assertIsNone(result["experiment_id"])

    def test_persist_filters_failed_runs(self) -> None:
        report_ids_box: list[int] = [201]
        session = _mock_session_with_instrument()

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment") as mock_exp, \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details"), \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job") as mock_job:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False
            mock_exp.return_value.id = 555
            mock_job.return_value.id = 1

            runs = [
                _make_run("SPY", "2016-06-30", "2021-06-30", 45.33),
                {**_make_run("SPY", "2017-06-30", "2022-06-30", 17.40), "status": "failed"},
            ]
            result = persist_in_memory_backtest_runs(
                task_name="过滤失败",
                run_key="filter_failed",
                source_label="",
                source_path="",
                runs=runs,
                interval="1d",
                signal_key="ema_cross_20_100",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )

        self.assertEqual(result["persisted"], 1)
        self.assertEqual(result["report_ids"], [201])

    def test_persist_handles_db_failure_as_warning(self) -> None:
        """入库异常（DB 不可用等）不应该抛，只返回 persisted=0 + error。"""

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed:
            managed.side_effect = RuntimeError("db down")
            result = persist_in_memory_backtest_runs(
                task_name="db 失败",
                run_key="db_fail",
                source_label="",
                source_path="",
                runs=[_make_run("SPY", "2016-06-30", "2021-06-30", 10.0)],
                interval="1d",
                signal_key="x",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )
        self.assertEqual(result["persisted"], 0)
        self.assertIn("error", result)
        self.assertIn("db down", result["error"])

    def test_persist_skips_runs_without_instrument(self) -> None:
        """run 的 symbol 在 DB 找不到 Instrument 时跳过该 run，不抛错。"""

        report_ids_box: list[int] = [301]
        session = MagicMock()
        # 第一次 scalar (Instrument 查询) 返回 None，第二次返回 mock instrument
        instrument = MagicMock()
        instrument.id = 1
        session.scalar.side_effect = [None, instrument]

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment") as mock_exp, \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details"), \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job") as mock_job:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False
            mock_exp.return_value.id = 666
            mock_job.return_value.id = 1

            runs = [
                _make_run("MISSING", "2016-06-30", "2021-06-30", 10.0),
                _make_run("SPY", "2017-06-30", "2022-06-30", 17.40),
            ]
            result = persist_in_memory_backtest_runs(
                task_name="缺标的",
                run_key="missing",
                source_label="",
                source_path="",
                runs=runs,
                interval="1d",
                signal_key="x",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )
        self.assertEqual(result["persisted"], 1)
        self.assertEqual(result["report_ids"], [301])


class EventRowNormalizationTests(unittest.TestCase):
    """``_normalize_event_rows`` 同时吃 list-of-dict 与 DataFrame 两种形态。"""

    def test_list_of_dict_passthrough(self) -> None:
        rows = _normalize_event_rows(
            [
                {
                    "event_time": "2021-06-29 00:00:00",
                    "event_type": "death_cross",
                    "price": 100.0,
                    "payload": {"note": "x"},
                }
            ]
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event_type"], "death_cross")
        self.assertEqual(rows[0]["price"], 100.0)
        self.assertEqual(rows[0]["payload_json"], {"note": "x"})

    def test_dataframe_translates_columns(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2021-06-29"),
                    "EventType": "golden_cross",
                    "Price": 100.0,
                    "Note": "fast crosses slow",
                },
                {
                    "Date": pd.Timestamp("2022-03-15"),
                    "EventType": "death_cross",
                    "Price": 90.0,
                    "Note": "",
                },
            ]
        )
        rows = _normalize_event_rows(df)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["event_type"], "golden_cross")
        self.assertEqual(rows[0]["price"], 100.0)
        self.assertEqual(rows[1]["event_type"], "death_cross")
        # payload_json 透传整行 dict，DB 端可读 Note + Date + EventType + Price
        self.assertEqual(rows[0]["payload_json"]["Note"], "fast crosses slow")
        self.assertEqual(rows[0]["payload_json"]["EventType"], "golden_cross")

    def test_empty_dataframe_returns_empty_list(self) -> None:
        self.assertEqual(_normalize_event_rows(pd.DataFrame()), [])

    def test_invalid_input_returns_empty_list(self) -> None:
        self.assertEqual(_normalize_event_rows(None), [])
        self.assertEqual(_normalize_event_rows("not-a-list"), [])


class EventRowPersistenceTests(unittest.TestCase):
    """``persist_in_memory_backtest_runs`` 需要把事件行喂给 ``replace_report_details``。"""

    def _collect_event_rows(self, mock_replace) -> list[list[dict[str, object]]]:
        """从 mock_replace 的 call_args_list 提取每次调用的 event_rows 参数。"""

        out: list[list[dict[str, object]]] = []
        for call in mock_replace.call_args_list:
            kwargs = call.kwargs
            out.append(list(kwargs.get("event_rows") or []))
        return out

    def test_list_of_dict_events_appear_in_replace_report_details(self) -> None:
        session = _mock_session_with_instrument()
        report_ids_box = [401]

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        def _fake_create_experiment(*args, **kwargs):
            exp = MagicMock()
            exp.id = 777
            return exp

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details") as mock_replace, \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job") as mock_job:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False
            mock_job.return_value.id = 1

            events = [
                {
                    "event_time": "2021-06-29 00:00:00",
                    "event_type": "death_cross",
                    "price": 100.0,
                    "payload": {},
                },
                {
                    "event_time": "2022-03-15 00:00:00",
                    "event_type": "golden_cross",
                    "price": 90.0,
                    "payload": {"k": "v"},
                },
            ]
            result = persist_in_memory_backtest_runs(
                task_name="事件行 list-of-dict",
                run_key="evt_list",
                source_label="",
                source_path="",
                runs=[_make_run("SPY", "2016-06-30", "2021-06-30", 45.33, events=events)],
                interval="1d",
                signal_key="x",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )

        self.assertEqual(result["persisted"], 1)
        event_rows_per_call = self._collect_event_rows(mock_replace)
        self.assertEqual(len(event_rows_per_call), 1)
        self.assertEqual(len(event_rows_per_call[0]), 2)
        self.assertEqual(event_rows_per_call[0][0]["event_type"], "death_cross")
        self.assertEqual(event_rows_per_call[0][1]["event_type"], "golden_cross")

    def test_dataframe_events_appear_in_replace_report_details(self) -> None:
        """滚动 / 合约池路径：``signal_run.get("events")`` 是 DataFrame，
        落库前必须经 ``_normalize_event_rows`` 翻译。"""

        session = _mock_session_with_instrument()
        report_ids_box = [501]

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        def _fake_create_experiment(*args, **kwargs):
            exp = MagicMock()
            exp.id = 888
            return exp

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details") as mock_replace, \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job") as mock_job:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False
            mock_job.return_value.id = 1

            events_df = pd.DataFrame(
                [
                    {
                        "Date": pd.Timestamp("2021-06-29"),
                        "EventType": "golden_cross",
                        "Price": 100.0,
                        "Note": "fast crosses slow",
                    },
                ]
            )
            result = persist_in_memory_backtest_runs(
                task_name="事件行 DataFrame",
                run_key="evt_df",
                source_label="",
                source_path="",
                runs=[_make_run("SPY", "2016-06-30", "2021-06-30", 45.33, events=events_df)],
                interval="1d",
                signal_key="x",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )

        self.assertEqual(result["persisted"], 1)
        event_rows_per_call = self._collect_event_rows(mock_replace)
        self.assertEqual(len(event_rows_per_call), 1)
        self.assertEqual(len(event_rows_per_call[0]), 1)
        self.assertEqual(event_rows_per_call[0][0]["event_type"], "golden_cross")
        self.assertEqual(event_rows_per_call[0][0]["price"], 100.0)


class ValidationAliasNormalizationTests(unittest.TestCase):
    """``_build_in_memory_report_metrics`` 必须把别名归一，否则 risk /
    trade_quality 分组口径与 WorkPool 路径分叉。"""

    def test_alias_metrics_filled_into_summary(self) -> None:
        from strategy_studio.domains.backtests.persistence import _build_in_memory_report_metrics

        # summary 同时含 AnnualVolatilityPct 与 AverageHoldBars，归一后
        # 别名 VolatilityPct / AvgHoldBars 应被填充。
        run = {
            "summary": {
                "AnnualVolatilityPct": 18.5,
                "AverageHoldBars": 12,
                "ClosedTrades": 8,
                "NetReturnPct": 45.33,
                "AnnualReturnPct": 7.2,
                "BuyHoldReturnPct": 22.9,
                "MaxDrawdownPct": -23.45,
                "SharpeRatio": 0.31,
                "WinRatePct": 50.0,
                "TotalCapital": 200000.0,
                "FinalEquity": 290660.0,
            }
        }
        metrics = _build_in_memory_report_metrics(run)
        validation_payload = metrics["validation"]
        # AnnualVolatilityPct → VolatilityPct
        self.assertEqual(validation_payload["VolatilityPct"], 18.5)
        # AverageHoldBars → AvgHoldBars
        self.assertEqual(validation_payload["AvgHoldBars"], 12)
        # ClosedTrades → TradeCount
        self.assertEqual(validation_payload["TradeCount"], 8)
        # risk.annual_volatility_pct 应能读出 AnnualVolatilityPct 字段。
        self.assertEqual(metrics["risk"]["annual_volatility_pct"], 18.5)
        # trade_count（数值字段）取自 ClosedTrades 别名
        self.assertEqual(metrics["trade_quality"]["trade_count"], 8)


class FastPersistPersistTests(unittest.TestCase):
    """``persist_pool_runs_with_real_jobs`` 是 fast_persist 通道的持久化 helper：

    - N 个真 BacktestJob（``source='cli_fast_persist'``）+ N 个 BacktestReport；
    - 1 个 StrategyExperiment + N 个 StrategyExperimentRun；
    - 整批入库异常只记 warning，不抛。
    """

    def test_fast_persist_creates_n_backtest_jobs(self) -> None:
        """5 个 succeeded run → 5 个 BacktestJob（每样本一个）+ 5 个 BacktestReport + 1 个 Experiment。"""

        session = _mock_session_with_instrument()
        job_ids_box: list[int] = [11, 12, 13, 14, 15]
        report_ids_box: list[int] = [101, 102, 103, 104, 105]

        def _fake_create_job(*args, **kwargs):
            job = MagicMock()
            job.id = job_ids_box.pop(0)
            job.runtime_details_json = {}
            return job

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        def _fake_create_experiment(*args, **kwargs):
            exp = MagicMock()
            exp.id = 999
            return exp

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job", side_effect=_fake_create_job), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details") as mock_replace, \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed") as mock_complete, \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment_run") as mock_run:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False

            runs = [
                _make_run("SPY", "2016-06-30", "2021-06-30", 45.33),
                _make_run("SPY", "2017-06-30", "2022-06-30", 17.40),
                _make_run("QQQ", "2016-06-30", "2021-06-30", 12.00),
                _make_run("QQQ", "2017-06-30", "2022-06-30", 8.50),
                _make_run("DIA", "2016-06-30", "2021-06-30", 4.20),
            ]
            from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

            result = persist_pool_runs_with_real_jobs(
                task_name="fast_persist 单元测试",
                run_key="fp_unit_test",
                source_label="yahoo:raw",
                source_path="outputs/cli-reports/unit/index.html",
                runs=runs,
                interval="1d",
                signal_key="ema_cross_20_100",
                signal_parameters={"fast_span": 20, "slow_span": 100},
                signal_parameter_hash="unit-test-hash",
                entry_event_types=["golden_cross"],
                exit_event_types=["death_cross"],
                execution_summary={"position_sizing_kind": "full"},
                symbol_pool_key="sse_50",
                task_run_item_id=42,
            )

        self.assertEqual(result["persisted"], 5)
        self.assertEqual(result["report_ids"], [101, 102, 103, 104, 105])
        self.assertEqual(result["job_ids"], [11, 12, 13, 14, 15])
        self.assertEqual(result["experiment_id"], 999)
        # N 个 job 都要 mark_job_completed。
        self.assertEqual(mock_complete.call_count, 5)
        # N 个 report 都要写 3 张子表。
        self.assertEqual(mock_replace.call_count, 5)
        # N 个 experiment_run。
        self.assertEqual(mock_run.call_count, 5)

    def test_fast_persist_job_request_payload_marks_source(self) -> None:
        """每个 BacktestJob 的 request_payload 必须带 source='cli_fast_persist' 与 task_run_key。"""

        session = _mock_session_with_instrument()
        captured_payloads: list[dict[str, object]] = []

        def _fake_create_job(session, payload):
            captured_payloads.append(dict(payload))
            job = MagicMock()
            job.id = 1
            job.runtime_details_json = {}
            return job

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = 1
            return report

        def _fake_create_experiment(*args, **kwargs):
            exp = MagicMock()
            exp.id = 1
            return exp

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job", side_effect=_fake_create_job), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details"), \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment_run"):
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False

            from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

            persist_pool_runs_with_real_jobs(
                task_name="t",
                run_key="rp_test",
                source_label="",
                source_path="",
                runs=[_make_run("SPY", "2016-06-30", "2021-06-30", 10.0)],
                interval="1d",
                signal_key="ema_cross_20_100",
                signal_parameters={},
                signal_parameter_hash="h",
                entry_event_types=["golden_cross"],
                exit_event_types=["death_cross"],
                execution_summary={},
                symbol_pool_key="csi_300",
                task_run_item_id=99,
            )

        self.assertEqual(len(captured_payloads), 1)
        payload = captured_payloads[0]
        self.assertEqual(payload["source"], "cli_fast_persist")
        self.assertEqual(payload["task_run_key"], "rp_test")
        self.assertEqual(payload["task_run_item_id"], 99)
        self.assertEqual(payload["backtest_mode"], "signal")
        self.assertEqual(payload["symbol"], "SPY")
        self.assertEqual(payload["interval"], "1d")
        self.assertEqual(payload["symbol_pool_key"], "csi_300")

    def test_fast_persist_handles_db_failure_as_warning(self) -> None:
        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed:
            managed.side_effect = RuntimeError("db down")
            from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

            result = persist_pool_runs_with_real_jobs(
                task_name="db 失败",
                run_key="fp_db_fail",
                source_label="",
                source_path="",
                runs=[_make_run("SPY", "2016-06-30", "2021-06-30", 10.0)],
                interval="1d",
                signal_key="x",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )
        self.assertEqual(result["persisted"], 0)
        self.assertEqual(result["report_ids"], [])
        self.assertEqual(result["job_ids"], [])
        self.assertIn("db down", result["error"])

    def test_fast_persist_filters_failed_runs(self) -> None:
        """failed run 不入 BacktestJob / BacktestReport。"""

        session = _mock_session_with_instrument()
        job_ids_box = [1, 2]
        report_ids_box = [11, 12]

        def _fake_create_job(*args, **kwargs):
            job = MagicMock()
            job.id = job_ids_box.pop(0)
            job.runtime_details_json = {}
            return job

        def _fake_create_report(*args, **kwargs):
            report = MagicMock()
            report.id = report_ids_box.pop(0)
            return report

        def _fake_create_experiment(*args, **kwargs):
            exp = MagicMock()
            exp.id = 7
            return exp

        with patch("strategy_studio.domains.backtests.persistence.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_job", side_effect=_fake_create_job), \
             patch("strategy_studio.domains.backtests.persistence.create_backtest_report", side_effect=_fake_create_report), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment", side_effect=_fake_create_experiment), \
             patch("strategy_studio.domains.backtests.persistence.replace_report_details") as mock_replace, \
             patch("strategy_studio.domains.backtests.persistence.mark_job_completed"), \
             patch("strategy_studio.domains.backtests.persistence.create_strategy_experiment_run"):
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False

            runs = [
                _make_run("SPY", "2016-06-30", "2021-06-30", 45.33),
                {**_make_run("SPY", "2017-06-30", "2022-06-30", 17.40), "status": "failed"},
            ]
            from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

            result = persist_pool_runs_with_real_jobs(
                task_name="过滤失败",
                run_key="fp_filter",
                source_label="",
                source_path="",
                runs=runs,
                interval="1d",
                signal_key="ema_cross_20_100",
                signal_parameters={},
                signal_parameter_hash="",
                entry_event_types=[],
                exit_event_types=[],
                execution_summary={},
            )
        self.assertEqual(result["persisted"], 1)
        self.assertEqual(result["report_ids"], [11])
        self.assertEqual(result["job_ids"], [1])
        # 1 个 succeed 样本 → 1 次 replace_report_details。
        self.assertEqual(mock_replace.call_count, 1)

    def test_fast_persist_empty_succeeded_returns_zero(self) -> None:
        from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

        result = persist_pool_runs_with_real_jobs(
            task_name="空",
            run_key="empty_fp",
            source_label="",
            source_path="",
            runs=[],
            interval="1d",
            signal_key="x",
            signal_parameters={},
            signal_parameter_hash="",
            entry_event_types=[],
            exit_event_types=[],
            execution_summary={},
        )
        self.assertEqual(result["persisted"], 0)
        self.assertEqual(result["report_ids"], [])
        self.assertEqual(result["job_ids"], [])
        self.assertIsNone(result["experiment_id"])


if __name__ == "__main__":
    unittest.main()
