from __future__ import annotations

from argparse import Namespace
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from strategy_studio.cli.task_commands import handle_task_run
from strategy_studio.cli.task_config import load_cli_task_plan
from strategy_studio.application.tasks.models import (
    InstrumentPipelineTaskConfig,
    MarketUniverseRefreshTaskConfig,
    MarketSignalPipelineTaskConfig,
    SignalBacktestTaskConfig,
    SymbolPoolCsvImportTaskConfig,
    SymbolPoolUpdateTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
)
from strategy_studio.application.tasks.executor import _CliDirectTaskFailure
from strategy_studio.application.tasks.backtest_inputs import _resolve_signal_trade_event_types
from strategy_studio.application.tasks.memory_samples import _run_in_memory_sample_thread


class CliTaskConfigTests(unittest.TestCase):
    def test_symbol_pool_csv_import_resolves_path_relative_to_template(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            csv_path = root / "quotes.csv"
            csv_path.write_text('"代码","名称"\n"AAPL.US","苹果"\n', encoding="utf-8")
            config_path = root / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: symbol_pool_csv_import",
                        "    name: 导入自选池",
                        "    csv_path: quotes.csv",
                        "    pool_key: csv_focus",
                        "    pool_name: CSV 焦点池",
                        "    source_date: 2026-07-21",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SymbolPoolCsvImportTaskConfig)
        self.assertEqual(task.csv_path, str(csv_path.resolve()))
        self.assertEqual(task.pool_key, "csv_focus")
        self.assertEqual(task.pool_name, "CSV 焦点池")
        self.assertEqual(task.version_date, None)
        self.assertFalse(task.strict)

    def test_symbol_pool_update_task_accepts_all(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "version: 1\ntasks:\n  - kind: symbol_pool_update\n    name: 刷新指数池\n    pool: all\n",
                encoding="utf-8",
            )
            plan = load_cli_task_plan(config_path)
        task = plan.tasks[0]
        self.assertIsInstance(task, SymbolPoolUpdateTaskConfig)
        self.assertEqual(task.pool, "all")

    def test_market_universe_refresh_task_accepts_cn_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text("version: 1\ntasks:\n  - kind: market_universe_refresh\n    name: 刷新 A 股\n    market: CN\n    max_symbols: 20\n", encoding="utf-8")
            plan = load_cli_task_plan(config_path)
        task = plan.tasks[0]
        self.assertIsInstance(task, MarketUniverseRefreshTaskConfig)
        self.assertEqual(task.market, "CN")
        self.assertEqual(task.max_symbols, 20)

    def test_market_universe_refresh_task_rejects_other_market(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text("version: 1\ntasks:\n  - kind: market_universe_refresh\n    name: 刷新美股\n    market: US\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "仅支持 market: CN"):
                load_cli_task_plan(config_path)

    def test_load_cli_task_plan_reads_yaml_tasks(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "market_data_runtime:",
                        "  download_intervals: [1d, 15m]",
                        "tasks:",
                        "  - kind: instrument_pipeline",
                        "    name: 下载 SPY",
                        "    symbol: SPY",
                        "  - kind: signal_backtest",
                        "    name: 回测 EMA",
                        "    symbol: SPY",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    export:",
                        "      format: svg",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        self.assertEqual(plan.version, 1)
        self.assertEqual(plan.execution.max_processes, 4)
        self.assertEqual(len(plan.tasks), 2)
        self.assertIsInstance(plan.tasks[0], InstrumentPipelineTaskConfig)
        self.assertIsInstance(plan.tasks[1], SignalBacktestTaskConfig)

    def test_execution_max_processes_must_be_in_supported_range(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 16",
                        "tasks:",
                        "  - kind: instrument_pipeline",
                        "    name: 下载 SPY",
                        "    symbol: SPY",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "execution.max_processes"):
                load_cli_task_plan(config_path)

    def test_execution_compute_workers_must_be_in_supported_range(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  compute_workers: 64",
                        "tasks:",
                        "  - kind: instrument_pipeline",
                        "    name: 下载 SPY",
                        "    symbol: SPY",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "execution.compute_workers"):
                load_cli_task_plan(config_path)

    def test_load_cli_task_plan_reads_execution_compute_workers(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "  compute_workers: 12",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        self.assertEqual(plan.execution.max_processes, 4)
        self.assertEqual(plan.execution.compute_workers, 12)
        self.assertFalse(plan.execution.skip_download_stage)

    def test_load_cli_task_plan_reads_execution_skip_download_stage(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "  compute_workers: 12",
                        "  skip_download_stage: true",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        self.assertEqual(plan.execution.max_processes, 4)
        self.assertEqual(plan.execution.compute_workers, 12)
        self.assertTrue(plan.execution.skip_download_stage)

    def test_load_cli_task_plan_reads_derivative_resource_limits(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  progress_interval_seconds: 15",
                        "  derivative_memory_limit_mb: 1536",
                        "  derivative_batch_symbols: 48",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        self.assertEqual(plan.execution.progress_interval_seconds, 15)
        self.assertEqual(plan.execution.derivative_memory_limit_mb, 1536)
        self.assertEqual(plan.execution.derivative_batch_symbols, 48)

    def test_execution_console_display_accepts_detailed(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  console_display: detailed",
                        "tasks:",
                        "  - kind: market_universe_refresh",
                        "    name: 刷新 A 股",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            plan = load_cli_task_plan(config_path)

        self.assertEqual(plan.execution.console_display, "detailed")

    def test_execution_console_display_rejects_unknown_value(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  console_display: neon",
                        "tasks:",
                        "  - kind: market_universe_refresh",
                        "    name: 刷新 A 股",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "console_display"):
                load_cli_task_plan(config_path)

    def test_load_cli_task_plan_reads_force_derivative_recalculation(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  force_derivative_recalculation: true",
                        "  force_read_model_rebuild: true",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        self.assertTrue(plan.execution.force_derivative_recalculation)
        self.assertTrue(plan.execution.force_read_model_rebuild)

    def test_market_signal_pipeline_reads_symbol_pool_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "  derivative:",
                        "    indicator_keys: [ema]",
                        "    signal_keys: [merla_trend_sma_6_13, ema_cross_20_100]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 默认池信号闭环",
                        "    symbol_pool: default",
                        "    signal_keys:",
                        "      - merla_trend_sma_6_13",
                        "      - ema_cross_20_100",
                        "    max_symbols: 30",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, MarketSignalPipelineTaskConfig)
        self.assertEqual(task.symbol_pool, "default")
        self.assertIsNone(task.market)
        self.assertEqual(task.signal_keys, ("merla_trend_sma_6_13", "ema_cross_20_100"))
        self.assertEqual(task.max_symbols, 30)

    def test_market_signal_pipeline_supports_symbol_pool_market_filter(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 池内美股信号",
                        "    symbol_pool: default",
                        "    market: US",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, MarketSignalPipelineTaskConfig)
        self.assertEqual(task.symbol_pool, "default")
        self.assertEqual(task.market, "US")

    def test_market_signal_pipeline_accepts_all_symbol_pools(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 全部池信号闭环",
                        "    symbol_pool: all",
                        "    market: CN",
                        "    include_historical_pool_members: true",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, MarketSignalPipelineTaskConfig)
        self.assertEqual(task.symbol_pool, "all")
        self.assertEqual(task.market, "CN")
        self.assertTrue(task.include_historical_pool_members)

    def test_market_signal_pipeline_requires_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 缺少范围",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "必须配置 symbol_pool 或 market"):
                load_cli_task_plan(config_path)


    def test_signal_backtest_export_defaults_to_html(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: signal_backtest",
                        "    name: 回测 EMA",
                        "    symbol: SPY",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SignalBacktestTaskConfig)
        self.assertEqual(task.export.format, "html")

    def test_symbol_pool_signal_backtest_reads_rolling_window_config(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: symbol_pool_signal_backtest",
                        "    name: 上证50滚动回测",
                        "    symbol_pool: sse_50",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    signal_parameters:",
                        "      fast_span: 20",
                        "      slow_span: 100",
                        "    years_total: 10",
                        "    window_years: 5",
                        "    step_years: 1",
                        "    export:",
                        "      format: html",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SymbolPoolSignalBacktestTaskConfig)
        self.assertEqual(task.symbol_pool, "sse_50")
        self.assertEqual(task.years_total, 10)
        self.assertEqual(task.window_years, 5)
        self.assertEqual(task.step_years, 1)
        self.assertTrue(task.download)
        self.assertEqual(task.export.format, "html")

    def test_signal_backtest_reads_single_symbol_rolling_window_config(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: signal_backtest",
                        "    name: 沪深300ETF滚动回测",
                        "    symbol: 510300.SS",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    signal_parameters:",
                        "      fast_span: 20",
                        "      slow_span: 100",
                        "    years_total: 10",
                        "    window_years: 5",
                        "    step_years: 1",
                        "    in_memory: true",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SignalBacktestTaskConfig)
        self.assertEqual(task.symbol, "510300.SS")
        self.assertEqual(task.years_total, 10)
        self.assertEqual(task.window_years, 5)
        self.assertEqual(task.step_years, 1)
        self.assertTrue(task.in_memory)

    def test_signal_backtest_rolling_window_requires_in_memory(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: signal_backtest",
                        "    name: 沪深300ETF滚动回测",
                        "    symbol: 510300.SS",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    years_total: 10",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "单合约滚动窗口仅支持 in_memory"):
                load_cli_task_plan(config_path)

    def test_signal_backtest_preserves_explicit_empty_event_lists(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: signal_backtest",
                        "    name: 回测 EMA",
                        "    symbol: SPY",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    entry_event_types: []",
                        "    exit_event_types: []",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SignalBacktestTaskConfig)
        self.assertEqual(task.entry_event_types, [])
        self.assertEqual(task.exit_event_types, [])

    def test_signal_backtest_omitted_events_resolve_to_signal_defaults(self) -> None:
        entry, exit_ = _resolve_signal_trade_event_types(
            "ema_cross_20_100",
            entry_event_types=None,
            exit_event_types=None,
        )

        self.assertEqual(entry, ["golden_cross"])
        self.assertEqual(exit_, ["death_cross"])

    def test_signal_backtest_explicit_empty_events_keep_cash_baseline(self) -> None:
        entry, exit_ = _resolve_signal_trade_event_types(
            "ema_cross_20_100",
            entry_event_types=[],
            exit_event_types=[],
        )

        self.assertEqual(entry, [])
        self.assertEqual(exit_, [])

    def test_symbol_pool_signal_backtest_accepts_fast_persist_string(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: symbol_pool_signal_backtest",
                        "    name: 上证50 fast_persist 滚动回测",
                        "    symbol_pool: sse_50",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    signal_parameters:",
                        "      fast_span: 20",
                        "      slow_span: 100",
                        "    years_total: 10",
                        "    window_years: 5",
                        "    step_years: 1",
                        "    in_memory: 'fast_persist'",
                        "    export:",
                        "      format: html",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_task_plan(config_path)

        task = plan.tasks[0]
        self.assertIsInstance(task, SymbolPoolSignalBacktestTaskConfig)
        self.assertEqual(task.in_memory, "fast_persist")

    def test_symbol_pool_signal_backtest_rejects_unknown_in_memory_value(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "tasks:",
                        "  - kind: symbol_pool_signal_backtest",
                        "    name: 未知 in_memory 值",
                        "    symbol_pool: sse_50",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    years_total: 10",
                        "    window_years: 5",
                        "    step_years: 1",
                        "    in_memory: 'magic_mode'",
                    ]
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "in_memory 仅支持布尔值或 'fast_persist'"):
                load_cli_task_plan(config_path)

    def test_symbol_pool_signal_backtest_keeps_legacy_bool_in_memory(self) -> None:
        for raw, expected in (("true", True), ("false", False), ("True", True), ("1", True), ("0", False)):
            with self.subTest(raw=raw):
                with TemporaryDirectory() as temp_dir:
                    config_path = Path(temp_dir) / "strategy-cli.yaml"
                    config_path.write_text(
                        "\n".join(
                            [
                                "version: 1",
                                "tasks:",
                                "  - kind: symbol_pool_signal_backtest",
                                "    name: 兼容老 in_memory 布尔写法",
                                "    symbol_pool: sse_50",
                                "    interval: 1d",
                                "    signal_key: ema_cross_20_100",
                                "    years_total: 10",
                                "    window_years: 5",
                                "    step_years: 1",
                                f"    in_memory: {raw}",
                            ]
                        ),
                        encoding="utf-8",
                    )

                    plan = load_cli_task_plan(config_path)

                task = plan.tasks[0]
                self.assertIsInstance(task, SymbolPoolSignalBacktestTaskConfig)
                self.assertEqual(task.in_memory, expected)

    def test_symbol_pool_signal_backtest_accepts_fast_persist_aliases(self) -> None:
        for raw in ("fast_persist", "FastPersist", "fastpersist", "batch"):
            with self.subTest(raw=raw):
                with TemporaryDirectory() as temp_dir:
                    config_path = Path(temp_dir) / "strategy-cli.yaml"
                    config_path.write_text(
                        "\n".join(
                            [
                                "version: 1",
                                "tasks:",
                                "  - kind: symbol_pool_signal_backtest",
                                "    name: alias fast_persist",
                                "    symbol_pool: sse_50",
                                "    interval: 1d",
                                "    signal_key: ema_cross_20_100",
                                "    years_total: 10",
                                "    window_years: 5",
                                "    step_years: 1",
                                f"    in_memory: '{raw}'",
                            ]
                        ),
                        encoding="utf-8",
                    )

                    plan = load_cli_task_plan(config_path)

                task = plan.tasks[0]
                self.assertIsInstance(task, SymbolPoolSignalBacktestTaskConfig)
                self.assertEqual(task.in_memory, "fast_persist")


class CliTaskRunTests(unittest.TestCase):
    def test_handle_task_run_delegates_to_direct_executor(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals:",
                        "    - 1d",
                        "    - 15m",
                        "  period_by_interval:",
                        "    15m: 45d",
                        "  derivative:",
                        "    indicator_keys: []",
                        "    signal_keys: []",
                        "tasks:",
                        "  - kind: instrument_pipeline",
                        "    name: 下载 SPY",
                        "    symbol: SPY",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path), max_processes=2, poll_interval=0.5))

        self.assertEqual(exit_code, 0)
        self.assertEqual(mock_execute.call_count, 1)
        plan = mock_execute.call_args.args[0]
        self.assertEqual(plan.source_path, config_path)
        self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 2)
        self.assertEqual(mock_execute.call_args.kwargs["worker_poll_interval_seconds"], 0.5)
        self.assertEqual(mock_execute.call_args.kwargs["monitor_interval_seconds"], 0.5)

    def test_handle_task_run_uses_default_worker_arguments(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: signal_backtest",
                        "    name: 回测 EMA",
                        "    symbol: SPY",
                        "    interval: 1d",
                        "    signal_key: ema_cross_20_100",
                        "    export:",
                        "      format: svg",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path)))

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 1)
            self.assertEqual(mock_execute.call_args.kwargs["worker_poll_interval_seconds"], 1.0)

    def test_handle_task_run_uses_yaml_execution_max_processes(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path), max_processes=None, poll_interval=1.0))

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 4)

    def test_handle_task_run_passes_yaml_compute_workers(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "  compute_workers: 10",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path), max_processes=None, poll_interval=1.0))

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 4)
            self.assertEqual(mock_execute.call_args.kwargs["compute_workers"], 10)
            self.assertFalse(mock_execute.call_args.kwargs["skip_download_stage"])

    def test_handle_task_run_passes_yaml_skip_download_stage(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "  compute_workers: 10",
                        "  skip_download_stage: true",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path), max_processes=None, poll_interval=1.0))

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 4)
            self.assertEqual(mock_execute.call_args.kwargs["compute_workers"], 10)
            self.assertTrue(mock_execute.call_args.kwargs["skip_download_stage"])

    def test_handle_task_run_passes_force_derivative_recalculation(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  force_derivative_recalculation: true",
                        "  force_read_model_rebuild: true",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(Namespace(config=str(config_path), max_processes=None, poll_interval=1.0))

            self.assertEqual(exit_code, 0)
            self.assertTrue(mock_execute.call_args.kwargs["force_derivative_recalculation"])
            self.assertTrue(mock_execute.call_args.kwargs["force_read_model_rebuild"])

    def test_handle_task_run_prefers_yaml_execution_over_runtime_default(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "execution:",
                        "  max_processes: 4",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(
                    Namespace(
                        config=str(config_path),
                        max_processes=None,
                        default_max_processes=1,
                        poll_interval=1.0,
                    )
                )

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 4)

    def test_handle_task_run_uses_runtime_default_when_yaml_execution_missing(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 市场信号",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            with patch("strategy_studio.cli.task_commands.execute_task_plan_direct", return_value={"status": "succeeded"}) as mock_execute:
                exit_code = handle_task_run(
                    Namespace(
                        config=str(config_path),
                        max_processes=None,
                        default_max_processes=3,
                        poll_interval=1.0,
                    )
                )

            self.assertEqual(exit_code, 0)
            self.assertEqual(mock_execute.call_args.kwargs["max_processes"], 3)

    def test_handle_task_run_returns_nonzero_on_business_failure_without_traceback(self) -> None:
        # 业务任务失败时执行器会抛 ``_CliDirectTaskFailure`` 并把格式化好的失败
        # 明细挂在 ``args[0]`` 上。CLI 边界要把它当作普通失败收口：写到 stderr、
        # 返回非零退出码，绝不让 Python 默认 handler 再喷 Traceback。
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "strategy-cli.yaml"
            config_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals: [1d]",
                        "tasks:",
                        "  - kind: market_signal_pipeline",
                        "    name: 每日任务",
                        "    market: CN",
                    ]
                ),
                encoding="utf-8",
            )
            failure_message = (
                "CLI 直跑任务失败：execution_id=cli-test，失败 1/1 项。\n"
                "1. 每日任务（market_signal_pipeline）status=failed，"
                "原因：存在派生计算失败的合约。；派生失败 2 个合约；"
                "失败样本：600837.SS: 缺少周期 1d 的原始K线；"
                "600705.SS: 缺少周期 1d 的原始K线"
            )
            stderr_buffer = StringIO()
            with patch(
                "strategy_studio.cli.task_commands.execute_task_plan_direct",
                side_effect=_CliDirectTaskFailure(failure_message),
            ):
                with redirect_stderr(stderr_buffer):
                    exit_code = handle_task_run(
                        Namespace(
                            config=str(config_path),
                            max_processes=None,
                            default_max_processes=None,
                            poll_interval=1.0,
                        )
                    )

        self.assertEqual(exit_code, 1)
        captured = stderr_buffer.getvalue()
        self.assertIn("CLI 直跑任务失败", captured)
        self.assertIn("缺少周期 1d 的原始K线", captured)
        self.assertNotIn("Traceback", captured)

    def test_in_memory_pool_sample_clips_price_frame_to_window(self) -> None:
        dates = pd.date_range("2020-01-01", "2024-12-31", freq="YS")
        frame = pd.DataFrame(
            {
                "Open": [10, 11, 12, 13, 14],
                "High": [10, 11, 12, 13, 14],
                "Low": [10, 11, 12, 13, 14],
                "Close": [10, 11, 12, 13, 14],
                "Volume": [100] * 5,
            },
            index=dates,
        )
        seen: dict[str, object] = {}

        def fake_run_signal_event_backtest(**kwargs):
            price_frame = kwargs["price_frame"]
            seen["start"] = price_frame.index.min().strftime("%Y-%m-%d")
            seen["end"] = price_frame.index.max().strftime("%Y-%m-%d")
            return {
                "summary": {
                    "NetReturnPct": 1.0,
                    "AnnualReturnPct": 2.0,
                    "BuyHoldReturnPct": 0.5,
                    "MaxDrawdownPct": 3.0,
                    "SharpeRatio": 0.4,
                    "WinRatePct": 50.0,
                    "TradeCount": 1,
                },
                "signal_event_count": 2,
                "signal_parameter_hash": "hash",
            }

        with (
            patch("strategy_studio.application.tasks.memory_samples._get_thread_session", return_value=object()),
            patch("strategy_studio.application.tasks.memory_samples.run_signal_event_backtest", side_effect=fake_run_signal_event_backtest),
        ):
            row = _run_in_memory_sample_thread(
                {"symbol": "AAA", "name": "AAA"},
                {"label": "2022", "start": "2022-01-01", "end": "2023-01-01"},
                {"AAA": {"frame": frame, "series_id": 1}},
                {"AAA": []},
                interval="1d",
                signal_key="ema_cross_20_100",
                parameters={"fast_span": 20, "slow_span": 100},
                entry_event_types=["golden_cross"],
                exit_event_types=["death_cross"],
                execution_config=object(),
            )

        self.assertEqual(row["status"], "succeeded")
        self.assertEqual(seen, {"start": "2022-01-01", "end": "2023-01-01"})


if __name__ == "__main__":
    unittest.main()
