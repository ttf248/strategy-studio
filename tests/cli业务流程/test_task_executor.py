from __future__ import annotations

import unittest
import threading
from contextlib import AbstractContextManager
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.application.tasks.executor import TaskRunItemSnapshot, _execute_direct_task, _load_ordered_items, _submit_task_item, execute_task_plan_direct, execute_task_plan_with_work_pool
from strategy_studio.application.tasks.pool_backtest import _symbol_pool_backtest_source_label
from strategy_studio.application.tasks.backtest_results import _build_pool_fast_persist_result_json, _runs_for_db_storage
from strategy_studio.application.tasks.job_status import _format_pool_download_progress_line, _market_data_timing_lines, _read_job_status, _task_item_progress_description
from strategy_studio.application.tasks.run_summary import _aggregate_run_summary, _item_elapsed_seconds, _print_run_summary
from strategy_studio.application.tasks.market_pipeline import _execute_direct_market_signal_pipeline_task
from strategy_studio.application.tasks.market_download import _execute_direct_market_data_children_in_process_pool, _snapshot_direct_market_children_progress
from strategy_studio.application.tasks.market_progress import _build_direct_pool_derivative_progress_printer, _market_data_stage_message
from strategy_studio.application.tasks.models import (
    CliExecutionConfig,
    CliTaskPlan,
    InstrumentPipelineTaskConfig,
    MarketSignalPipelineTaskConfig,
    MarketUniverseRefreshTaskConfig,
    SignalBacktestTaskConfig,
    SymbolPoolCsvImportTaskConfig,
    SymbolPoolUpdateTaskConfig,
    TaskExportConfig,
)
from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config, get_runtime_config
from strategy_studio.core.resource_monitor import (
    ResourceSnapshot,
    format_compact_resource_snapshot,
    format_resource_snapshot,
)
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.persistence.models import DataIngestionJob, TaskRun, TaskRunItem


class _ProgressDouble:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def add_task(self, _description: str, total: float | None = None) -> int:
        self.messages.append(f"add_task:{total}")
        return 1

    def print(self, message: str) -> None:
        self.messages.append(message)

    def update(self, _task_id: int, advance: float = 0.0) -> None:
        self.messages.append(f"update:{advance}")

    def finish(self, _task_id: int, message: str = "") -> None:
        self.messages.append(message)


class _DashboardProgressDouble(_ProgressDouble):
    def __init__(self) -> None:
        super().__init__()
        self.snapshots: list[dict[str, object]] = []

    def update_derivative_dashboard(self, snapshot: dict[str, object], *, force: bool = False) -> bool:
        self.snapshots.append({**snapshot, "force": force})
        return True


class DirectDerivativeProgressTests(unittest.TestCase):
    def test_direct_csv_import_routes_through_symbols_use_case(self) -> None:
        progress = _ProgressDouble()
        task = SymbolPoolCsvImportTaskConfig(
            kind="symbol_pool_csv_import",
            name="导入自选池",
            csv_path="C:/quotes.csv",
            pool_key="csv_focus",
            pool_name="CSV 焦点池",
            description="测试",
            source_date="2026-07-21",
        )
        imported = {
            "pool_key": "csv_focus",
            "imported_member_count": 110,
            "market_counts": {"CN": 56, "HK": 33, "US": 21},
            "converted_symbol_count": 95,
            "skipped_index_count": 5,
            "skipped_duplicate_count": 0,
            "skipped_unsupported_count": 2,
            "skipped_index_samples": [".SPX.US"],
            "skipped_duplicate_samples": [],
            "skipped_unsupported_samples": ["800700.HK", "LU1171460220.FD"],
        }
        with patch(
            "strategy_studio.application.tasks.executor.import_symbol_pool_csv",
            return_value=imported,
        ) as import_pool:
            result = _execute_direct_task(
                task,
                run_key="cli-test",
                progress=progress,  # type: ignore[arg-type]
                max_workers=1,
                compute_workers=1,
                skip_download_stage=False,
                force_derivative_recalculation=False,
                force_read_model_rebuild=False,
                progress_interval_seconds=15,
                derivative_memory_limit_mb=None,
                derivative_batch_symbols=None,
                resource_monitor=SimpleNamespace(),  # type: ignore[arg-type]
                cancel_event=None,
                monitor_interval_seconds=1.0,
            )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["imported_member_count"], 110)
        self.assertEqual(import_pool.call_args.kwargs["payload"]["pool_key"], "csv_focus")
        self.assertTrue(any("已导入 110 个成员" in message for message in progress.messages))
        self.assertTrue(any("跳过不支持样例：800700.HK, LU1171460220.FD" in message for message in progress.messages))

    def test_direct_symbol_pool_update_refreshes_requested_pool(self) -> None:
        progress = _ProgressDouble()
        task = SymbolPoolUpdateTaskConfig(kind="symbol_pool_update", name="刷新上证 50", pool="sse_50")
        with patch(
            "strategy_studio.application.tasks.executor.refresh_symbol_pool",
            return_value={"pool_key": "sse_50", "version_date": "2026-07-22", "inserted_member_count": 50},
        ) as refresh_pool:
            result = _execute_direct_task(
                task,
                run_key="cli-test",
                progress=progress,  # type: ignore[arg-type]
                max_workers=1,
                compute_workers=1,
                skip_download_stage=False,
                force_derivative_recalculation=False,
                force_read_model_rebuild=False,
                progress_interval_seconds=15,
                derivative_memory_limit_mb=None,
                derivative_batch_symbols=None,
                resource_monitor=SimpleNamespace(),  # type: ignore[arg-type]
                cancel_event=None,
                monitor_interval_seconds=1.0,
            )
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["results"][0]["pool_key"], "sse_50")
        refresh_pool.assert_called_once_with("sse_50")

    def test_resource_summary_includes_cpu_memory_io_and_threads(self) -> None:
        message = format_resource_snapshot(
            ResourceSnapshot(
                process_cpu_percent=725.0,
                process_cpu_cores=7.25,
                system_cpu_percent=62.0,
                rss_mb=1536.0,
                peak_rss_mb=2048.0,
                available_memory_mb=8192.0,
                system_memory_percent=75.0,
                read_mb=321.5,
                write_mb=45.25,
                thread_count=37,
                sample_count=3,
            )
        )

        self.assertIn("进程 725%(7.2核)", message)
        self.assertIn("RSS 1536MiB/峰值 2048MiB", message)
        self.assertIn("I/O 读 321.5MiB/写 45.2MiB", message)
        self.assertIn("线程 37", message)

    def test_compact_resource_summary_keeps_only_primary_capacity_signals(self) -> None:
        message = format_compact_resource_snapshot(
            ResourceSnapshot(
                process_cpu_cores=1.25,
                rss_mb=256.0,
                available_memory_mb=8192.0,
                sample_count=1,
            )
        )

        self.assertEqual(message, "CPU 1.2 核 · RSS 256 MiB · 可用内存 8.0 GiB")

    def test_unsupported_incremental_signal_fails_before_target_or_download_io(self) -> None:
        progress = _ProgressDouble()
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name="不支持的增量信号",
            symbol_pool=None,
            market="CN",
            signal_keys=("merla_trend_sma_6_13",),
        )
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("merla_trend_sma_6_13",),
            source_path="unit.yaml",
        )

        with (
            patch(
                "strategy_studio.application.tasks.market_pipeline.load_market_data_runtime_config",
                return_value=runtime,
            ),
            patch("strategy_studio.application.tasks.market_pipeline._resolve_yahoo_targets") as resolve_targets,
            patch("strategy_studio.application.tasks.market_pipeline.enqueue_market_data_sync") as enqueue_download,
        ):
            with self.assertRaisesRegex(ValueError, "仅允许已声明精确增量能力"):
                _execute_direct_market_signal_pipeline_task(
                    task,
                    progress=progress,  # type: ignore[arg-type]
                    download_workers=4,
                    compute_workers=8,
                )

        resolve_targets.assert_not_called()
        enqueue_download.assert_not_called()

    def test_derivative_progress_reports_phase_counts_and_eta(self) -> None:
        progress = _ProgressDouble()
        callback = _build_direct_pool_derivative_progress_printer(
            "信号计算",
            pool_name="CN",
            progress=progress,
            progress_interval_seconds=0.0,
        )

        callback(
            "",
            0,
            10,
            {
                "phase": "derivatives_preload",
                "bulk_load_seconds": 1.2,
                "symbols_to_calculate": 8,
                "symbols_skipped_fresh": 2,
            },
        )
        callback(
            "000001.SZ",
            3,
            10,
            {
                "phase": "derivatives_pool",
                "symbols_calculated": 1,
                "symbols_to_calculate": 8,
                "symbols_derivative_failed": 0,
            },
        )
        callback(
            "",
            10,
            10,
            {
                "phase": "derivatives_persist",
                "symbols_persisted": 4,
                "symbols_to_calculate": 8,
                "persist_transactions_completed": 1,
                "persist_transactions_total": 2,
            },
        )

        self.assertTrue(any("预加载完成，耗时 1.2s，待计算 8" in item and "新鲜度跳过 2" in item for item in progress.messages))
        self.assertTrue(any("计算 1/8" in item and "ETA 采样中" in item for item in progress.messages))
        self.assertTrue(any("写库完成 0/8，成功 4，事务 1/2" in item for item in progress.messages))

    def test_derivative_dashboard_uses_finalized_persist_counts_and_smoothed_eta(self) -> None:
        progress = _DashboardProgressDouble()
        callback = _build_direct_pool_derivative_progress_printer(
            "信号计算",
            pool_name="CN",
            progress=progress,
            progress_interval_seconds=15.0,
        )

        with patch(
            "strategy_studio.application.tasks.market_pipeline.time.monotonic",
            side_effect=[1.0, 7.0, 13.0],
        ):
            callback(
                "000001.SZ",
                1,
                100,
                {
                    "phase": "derivatives_pool",
                    "symbols_calculated": 1,
                    "symbols_to_calculate": 100,
                    "symbols_finalized": 0,
                },
            )
            callback(
                "000030.SZ",
                30,
                100,
                {
                    "phase": "derivatives_pool",
                    "symbols_calculated": 30,
                    "symbols_to_calculate": 100,
                    "symbols_finalized": 0,
                },
            )
            callback(
                "",
                100,
                100,
                {
                    "phase": "derivatives_persist",
                    "symbols_finalized": 30,
                    "symbols_persisted": 28,
                    "symbols_persist_completed": 30,
                    "symbols_persist_total": 100,
                    "persist_transactions_completed": 3,
                    "persist_transactions_total": 8,
                },
            )

        self.assertEqual(progress.snapshots[0]["calculation_eta"], "")
        self.assertIn("预计剩余", str(progress.snapshots[1]["calculation_eta"]))
        self.assertEqual(progress.snapshots[2]["overall_completed"], 30)
        self.assertEqual(progress.snapshots[2]["persist_completed"], 30)
        self.assertEqual(progress.snapshots[2]["persisted"], 28)

    def test_derivative_dashboard_estimates_total_eta_only_after_two_complete_chunks(self) -> None:
        progress = _DashboardProgressDouble()
        callback = _build_direct_pool_derivative_progress_printer(
            "信号计算",
            pool_name="CN",
            progress=progress,
            progress_interval_seconds=15.0,
        )

        with patch(
            "strategy_studio.application.tasks.market_pipeline.time.monotonic",
            side_effect=[1.0, 7.0, 8.0],
        ):
            callback("", 0, 100, {"phase": "derivatives_plan"})
            callback(
                "",
                32,
                100,
                {
                    "phase": "derivatives_persist",
                    "symbols_finalized": 32,
                    "symbols_persisted": 32,
                    "symbols_persist_completed": 32,
                    "symbols_persist_total": 100,
                    "chunk_completed": True,
                    "completed_chunks": 1,
                    "chunk_index": 1,
                    "chunk_symbols": 32,
                },
            )
            callback(
                "",
                72,
                100,
                {
                    "phase": "derivatives_persist",
                    "symbols_finalized": 72,
                    "symbols_persisted": 72,
                    "symbols_persist_completed": 72,
                    "symbols_persist_total": 100,
                    "chunk_completed": True,
                    "completed_chunks": 2,
                    "chunk_index": 2,
                    "chunk_symbols": 40,
                },
            )

        self.assertIn("正在校准", str(progress.snapshots[1]["overall_eta"]))
        self.assertIn("剩余", str(progress.snapshots[2]["overall_eta"]))
        self.assertNotEqual(progress.snapshots[2]["estimated_finish"], "-")
        self.assertEqual(progress.snapshots[2]["remaining_work"], 28)

    def test_derivative_progress_reports_preload_start_and_stalled_heartbeat(self) -> None:
        progress = _ProgressDouble()
        callback = _build_direct_pool_derivative_progress_printer(
            "信号计算",
            pool_name="CN",
            progress=progress,
            progress_interval_seconds=5.0,
        )

        with patch(
            "strategy_studio.application.tasks.market_pipeline.time.monotonic",
            side_effect=[0.0, 10.0],
        ):
            callback(
                "",
                0,
                100,
                {
                    "phase": "derivatives_preload",
                    "preload_started": True,
                },
            )
            callback.heartbeat()

        self.assertTrue(any("开始加载 100 个合约" in item for item in progress.messages))
        self.assertTrue(any("正在预加载 K线，已耗时" in item for item in progress.messages))


class _ScalarSequence:
    def __init__(self, rows: list[object]) -> None:
        self.rows = rows

    def __iter__(self):
        return iter(self.rows)


class _SessionDouble:
    def __init__(
        self,
        item: TaskRunItem,
        job: DataIngestionJob | None = None,
        children: list[DataIngestionJob] | None = None,
    ) -> None:
        self.item = item
        self.job = job
        self.children = children or []
        self.commits = 0
        self.flushes = 0

    def get(self, model, item_id: int):
        if model is TaskRunItem and item_id == self.item.id:
            return self.item
        if model is DataIngestionJob and self.job is not None and item_id == self.job.id:
            return self.job
        return None

    def scalars(self, statement):
        return _ScalarSequence(self.children)

    def commit(self) -> None:
        self.commits += 1

    def flush(self) -> None:
        self.flushes += 1


class _SessionContext(AbstractContextManager):
    def __init__(self, session: _SessionDouble) -> None:
        self.session = session

    def __enter__(self) -> _SessionDouble:
        return self.session

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class _ThreadDouble:
    def __init__(self, *args, **kwargs) -> None:
        self.args = args
        self.kwargs = kwargs
        self.started = False
        self.join_timeout: float | None = None

    def start(self) -> None:
        self.started = True

    def join(self, timeout: float | None = None) -> None:
        self.join_timeout = timeout

    def is_alive(self) -> bool:
        return False


def _make_item(kind: str = "signal_backtest") -> TaskRunItem:
    run = TaskRun(id=1, run_key="cli-run")
    return TaskRunItem(
        id=5,
        run=run,
        item_order=1,
        kind=kind,
        name="任务",
        status="queued",
        progress_pct=0.0,
    )


class DirectMarketDataProcessPoolTests(unittest.TestCase):
    def _run_with_fake_pool(self, future: Future) -> tuple[object, object, object]:
        process_context = SimpleNamespace(Event=threading.Event)
        log_queue = SimpleNamespace(put=lambda value: None, close=lambda: None, join_thread=lambda: None, cancel_join_thread=lambda: None)
        process_context.Queue = lambda: log_queue
        log_listener = SimpleNamespace(join=lambda timeout=None: None)
        pool = SimpleNamespace(
            submit=lambda *args, **kwargs: future,
            shutdown=lambda **kwargs: None,
        )

        def _wait(pending, **kwargs):
            return set(pending), set()

        with (
            patch("strategy_studio.application.tasks.market_download.get_runtime_config", return_value=object()),
            patch("strategy_studio.runtime.market_download.multiprocessing.get_context", return_value=process_context),
            patch("strategy_studio.runtime.market_download.start_log_listener", return_value=log_listener),
            patch("strategy_studio.runtime.market_download.ProcessPoolExecutor", return_value=pool) as pool_class,
            patch("strategy_studio.runtime.market_download.wait", side_effect=_wait),
            patch(
                "strategy_studio.application.tasks.market_download._snapshot_direct_market_children_progress",
                return_value={"signature": "done", "message": "完成", "total": 1, "completed": 1},
            ),
            patch("strategy_studio.application.tasks.market_download._assert_direct_market_children_finished"),
        ):
            _execute_direct_market_data_children_in_process_pool(
                "行情",
                child_ids=[101],
                max_workers=1,
                progress=_ProgressDouble(),  # type: ignore[arg-type]
                poll_interval_seconds=0.01,
            )
        return process_context, log_queue, pool_class

    def test_uses_spawn_queue_initializer_instead_of_manager_proxy(self) -> None:
        future = Future()
        future.set_result(None)
        process_context, log_queue, pool_class = self._run_with_fake_pool(future)

        self.assertIsNotNone(process_context)
        self.assertEqual(pool_class.call_args.kwargs["mp_context"], process_context)
        self.assertIs(pool_class.call_args.kwargs["initargs"][0], log_queue)
        self.assertTrue(hasattr(pool_class.call_args.kwargs["initargs"][1], "is_set"))
        self.assertIn("initializer", pool_class.call_args.kwargs)

    def test_waits_for_running_children_when_a_future_fails(self) -> None:
        future = Future()
        future.set_exception(ValueError("child failure"))
        process_context = SimpleNamespace(
            Event=threading.Event,
            Queue=lambda: SimpleNamespace(put=lambda value: None, close=lambda: None, join_thread=lambda: None, cancel_join_thread=lambda: None)
        )
        log_listener = SimpleNamespace(join=lambda timeout=None: None)
        pool = SimpleNamespace(submit=lambda *args, **kwargs: future, shutdown=lambda **kwargs: None)

        def _wait(pending, **kwargs):
            return set(pending), set()

        with (
            patch("strategy_studio.application.tasks.market_download.get_runtime_config", return_value=object()),
            patch("strategy_studio.runtime.market_download.multiprocessing.get_context", return_value=process_context),
            patch("strategy_studio.runtime.market_download.start_log_listener", return_value=log_listener),
            patch("strategy_studio.runtime.market_download.ProcessPoolExecutor", return_value=pool),
            patch("strategy_studio.runtime.market_download.wait", side_effect=_wait),
        ):
            with self.assertRaisesRegex(RuntimeError, "child_id=101"):
                _execute_direct_market_data_children_in_process_pool(
                    "行情",
                    child_ids=[101],
                    max_workers=1,
                    progress=_ProgressDouble(),  # type: ignore[arg-type]
                    poll_interval_seconds=0.01,
                )


class TaskExecutorSubmitTests(unittest.TestCase):
    def test_execute_task_plan_passes_active_runtime_config_to_work_pool(self) -> None:
        plan = CliTaskPlan(
            version=1,
            source_path=Path("task.yaml"),
            execution=CliExecutionConfig(max_processes=2),
            market_data_runtime={"download_intervals": ["1d", "15m"]},
            tasks=(),
        )
        run = TaskRun(id=1, run_key="cli-run", status="succeeded", summary_json={})
        previous_runtime = get_runtime_config()
        runtime_config = RuntimeConfig(
            source_path=Path("config/runtime.yaml"),
            market_data_runtime={"download_intervals": ["1d", "15m"], "derivative": {"signal_keys": ["ema_cross_20_100"]}},
        )
        activate_runtime_config(runtime_config)

        try:
            with (
                patch("strategy_studio.application.tasks.executor._create_task_run_snapshot", return_value=(1, "cli-run")),
                patch("strategy_studio.application.tasks.executor.WorkPool") as work_pool_class,
                patch("strategy_studio.application.tasks.executor.threading.Thread", side_effect=_ThreadDouble),
                patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(_SessionDouble(_make_item()))),
                patch("strategy_studio.application.tasks.executor.get_task_run", return_value=run),
                patch("strategy_studio.application.tasks.executor.mark_task_run_started"),
                patch("strategy_studio.application.tasks.executor._load_ordered_items", return_value=[]),
                patch("strategy_studio.application.tasks.executor.recalculate_task_run_status"),
                patch("strategy_studio.application.tasks.executor._aggregate_run_summary", return_value={}),
                patch("strategy_studio.application.tasks.executor._print_run_summary"),
            ):
                result = execute_task_plan_with_work_pool(plan, progress=_ProgressDouble(), max_processes=2)
        finally:
            activate_runtime_config(previous_runtime)

        self.assertEqual(result["status"], "succeeded")
        runtime_snapshot = work_pool_class.call_args.kwargs["runtime_config"]
        self.assertEqual(runtime_snapshot.market_data_runtime["download_intervals"], ["1d", "15m"])
        self.assertEqual(work_pool_class.call_args.kwargs["task_run_key"], "cli-run")

    def test_execute_task_plan_direct_cancels_active_jobs_on_keyboard_interrupt(self) -> None:
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "task.yaml"
            plan_path.write_text("version: 1\n", encoding="utf-8")
            plan = CliTaskPlan(
                version=1,
                source_path=plan_path,
                execution=CliExecutionConfig(max_processes=2),
                market_data_runtime={},
                tasks=(
                    MarketSignalPipelineTaskConfig(
                        kind="market_signal_pipeline",
                        name="池内信号",
                        symbol_pool="all",
                        market="CN",
                    ),
                ),
            )

            with (
                patch("strategy_studio.application.tasks.executor.time.time", return_value=1700000000),
                patch("strategy_studio.application.tasks.executor.hashlib.sha256") as mock_sha256,
                patch(
                    "strategy_studio.application.tasks.executor._execute_direct_task",
                    side_effect=KeyboardInterrupt(),
                ),
                patch("strategy_studio.application.tasks.executor._cancel_active_jobs_for_run") as mock_cancel,
            ):
                mock_sha256.return_value.hexdigest.return_value = "deadbeefcafebabe"
                with self.assertRaises(KeyboardInterrupt):
                    execute_task_plan_direct(
                        plan,
                        progress=_ProgressDouble(),
                        max_processes=2,
                        compute_workers=4,
                    )

        mock_cancel.assert_called_once()
        self.assertRegex(mock_cancel.call_args.args[0], r"^cli-1700000000-[0-9a-f]{32}$")

    def test_execute_task_plan_direct_reports_business_failure_without_cancelling_finished_run(self) -> None:
        with TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "task.yaml"
            plan_path.write_text("version: 1\n", encoding="utf-8")
            plan = CliTaskPlan(
                version=1,
                source_path=plan_path,
                execution=CliExecutionConfig(max_processes=2),
                market_data_runtime={},
                tasks=(
                    MarketSignalPipelineTaskConfig(
                        kind="market_signal_pipeline",
                        name="池内信号",
                        symbol_pool="all",
                        market="CN",
                    ),
                ),
            )
            progress = _ProgressDouble()
            failed_result = {
                "status": "failed",
                "symbols_derivative_failed": 2,
                "error_message": "存在派生计算失败的合约。",
                "stage2_results": [
                    {
                        "status": "partially_failed",
                        "failed_symbols": [
                            "000001.SZ: 缺少周期 1d 的原始K线",
                            "000002.SZ: 指标计算失败",
                        ],
                    }
                ],
            }

            with (
                patch("strategy_studio.application.tasks.executor.time.time", return_value=1700000000),
                patch("strategy_studio.application.tasks.executor.hashlib.sha256") as mock_sha256,
                patch("strategy_studio.application.tasks.executor._execute_direct_task", return_value=failed_result),
                patch("strategy_studio.application.tasks.executor._cancel_active_jobs_for_run") as mock_cancel,
            ):
                mock_sha256.return_value.hexdigest.return_value = "deadbeefcafebabe"
                with self.assertRaisesRegex(
                    RuntimeError,
                    "池内信号（market_signal_pipeline）status=failed.*派生失败 2 个合约.*000001.SZ",
                ):
                    execute_task_plan_direct(
                        plan,
                        progress=progress,
                        max_processes=2,
                        compute_workers=4,
                    )

        mock_cancel.assert_not_called()
        self.assertFalse(any("检测到中断或异常" in message for message in progress.messages))
        self.assertTrue(any(message.startswith("全部 CLI 直跑任务完成：execution_id=cli-1700000000-") and message.endswith(" status=failed") for message in progress.messages))

    def test_market_pipeline_progress_uses_actual_pool_without_static_task_prefix(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        item.name = "每日任务"
        item.status = "running"
        item.stage_message = (
            "合约池 A股 2026 AI产业链热门股池 (a_share_ai_chain_2026_hot)："
            "批量行情 pipeline：完成 7/1209；300570.SZ 1d 计算指标"
        )
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name=item.name,
            symbol_pool="all",
            market="CN",
        )

        description = _task_item_progress_description(
            item,
            task=task,
            result_json={"summary": {"current_pool_key": "a_share_ai_chain_2026_hot"}},
        )

        self.assertEqual(description, item.stage_message)
        self.assertNotIn("每日任务:", description)

    def test_market_pipeline_progress_keeps_static_name_before_pool_is_known(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        item.name = "每日任务"
        item.stage_message = "批量行情 pipeline：排队 1209"
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name=item.name,
            symbol_pool="all",
            market="CN",
        )

        description = _task_item_progress_description(item, task=task, result_json={"summary": {}})

        self.assertEqual(description, f"{item.name}: {item.stage_message}")

    def test_load_ordered_items_returns_detached_safe_snapshots(self) -> None:
        first = TaskRunItem(id=10, item_order=1, kind="instrument_pipeline", name="下载", status="queued")
        second = TaskRunItem(id=11, item_order=2, kind="signal_backtest", name="回测", status="queued")

        with (
            patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(_SessionDouble(first))),
            patch("strategy_studio.application.tasks.executor.list_task_run_items", return_value=[first, second]),
        ):
            snapshots = _load_ordered_items(1)

        self.assertEqual(snapshots, [
            TaskRunItemSnapshot(id=10, item_order=1, name="下载", kind="instrument_pipeline"),
            TaskRunItemSnapshot(id=11, item_order=2, name="回测", kind="signal_backtest"),
        ])

    def test_instrument_pipeline_submits_pipeline_job_with_run_context(self) -> None:
        item = _make_item(kind="instrument_pipeline")
        session = _SessionDouble(item)
        task = InstrumentPipelineTaskConfig(
            kind="instrument_pipeline",
            name="下载 SPY",
            symbol="SPY",
            proxy=None,
            force=True,
        )

        with (
            patch(
                "strategy_studio.application.tasks.executor.enqueue_market_data_sync",
                return_value={"ingestion_job_id": 77},
            ) as mock_enqueue,
            patch("strategy_studio.application.tasks.executor.ensure_derivative_storage_ready"),
            patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.application.tasks.executor.recalculate_task_run_status"),
        ):
            _submit_task_item(item, task=task, run_key="cli-run", progress=_ProgressDouble())  # type: ignore[arg-type]

        self.assertEqual(mock_enqueue.call_args.kwargs["mode"], "pipeline")
        self.assertEqual(mock_enqueue.call_args.kwargs["interval"], "all")
        self.assertEqual(mock_enqueue.call_args.kwargs["requested_via"], "cli-task")
        self.assertEqual(mock_enqueue.call_args.kwargs["task_run_key"], "cli-run")
        self.assertEqual(mock_enqueue.call_args.kwargs["task_run_item_id"], item.id)
        self.assertEqual(item.job_kind, "market_data")
        self.assertEqual(item.job_id, 77)
        self.assertEqual(item.status, "running")

    def test_market_universe_refresh_submits_job_with_run_context(self) -> None:
        item = _make_item(kind="market_universe_refresh")
        session = _SessionDouble(item)
        task = MarketUniverseRefreshTaskConfig(
            kind="market_universe_refresh", name="刷新美国码表", market="US", max_symbols=25,
        )
        with (
            patch("strategy_studio.application.tasks.executor.enqueue_market_universe_refresh",
                  return_value={"ingestion_job_id": 78}) as enqueue,
            patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.application.tasks.executor.recalculate_task_run_status"),
        ):
            _submit_task_item(item, task=task, run_key="cli-run", progress=_ProgressDouble())  # type: ignore[arg-type]
        enqueue.assert_called_once_with(market="US", max_symbols=25, requested_via="cli-task",
            requested_by="cli", task_run_key="cli-run", task_run_item_id=item.id)
        self.assertEqual((item.job_kind, item.job_id, item.status), ("market_data", 78, "running"))


    def test_market_signal_pipeline_submits_task_level_runtime_config(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        session = _SessionDouble(item)
        base_runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""), ("15m", "60d"), ("1m", "7d")),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=True,
            source_path="task.yaml",
        )
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name="池内美股信号",
            symbol_pool="default",
            market="US",
            interval="all",
            signal_keys=("merla_trend_sma_6_13",),
            force_download=False,
            max_symbols=25,
            proxy=None,
        )

        with (
            patch(
                "strategy_studio.application.tasks.executor.enqueue_market_data_sync",
                return_value={"ingestion_job_id": 79},
            ) as mock_enqueue,
            patch("strategy_studio.application.tasks.executor.load_market_data_runtime_config", return_value=base_runtime),
            patch("strategy_studio.application.tasks.executor.ensure_derivative_storage_ready") as mock_storage_ready,
            patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.application.tasks.executor.recalculate_task_run_status"),
        ):
            _submit_task_item(item, task=task, run_key="cli-run", progress=_ProgressDouble())  # type: ignore[arg-type]

        runtime_config = mock_enqueue.call_args.kwargs["runtime_config"]
        self.assertEqual(mock_enqueue.call_args.kwargs["symbol_set"], "default")
        self.assertEqual(mock_enqueue.call_args.kwargs["market"], "US")
        self.assertEqual(mock_enqueue.call_args.kwargs["limit"], 25)
        self.assertEqual(mock_enqueue.call_args.kwargs["requested_via"], "cli-task")
        self.assertEqual(mock_enqueue.call_args.kwargs["task_run_key"], "cli-run")
        self.assertEqual(mock_enqueue.call_args.kwargs["task_run_item_id"], item.id)
        self.assertEqual(runtime_config.indicator_keys, ("ema",))
        self.assertEqual(runtime_config.signal_keys, ("merla_trend_sma_6_13",))
        self.assertTrue(runtime_config.include_short_segments)
        self.assertTrue(item.result_json["runtime_config"]["include_short_segments"])
        self.assertEqual(item.result_json["runtime_config"]["signal_keys"], ["merla_trend_sma_6_13"])
        mock_storage_ready.assert_called_once()

    def test_direct_market_signal_pipeline_runs_two_stage_flow(self) -> None:
        progress = _ProgressDouble()
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d", "15m"),
            period_by_interval=(("1d", ""), ("15m", "45d"), ("1m", "7d")),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="task.yaml",
        )
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name="池内信号",
            symbol_pool="all",
            market="CN",
            signal_keys=("ema_cross_20_100",),
            max_symbols=2,
        )
        specs = [
            SimpleNamespace(symbol="300308.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
            SimpleNamespace(symbol="002281.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
        ]

        with (
            patch("strategy_studio.application.tasks.market_pipeline.load_market_data_runtime_config", return_value=runtime),
            patch("strategy_studio.application.tasks.market_pipeline.managed_session", return_value=_SessionContext(_SessionDouble(_make_item()))),
            patch("strategy_studio.application.tasks.market_pipeline.ensure_derivative_storage_ready"),
            patch("strategy_studio.application.tasks.market_pipeline.ensure_fixed_symbol_pools") as ensure_pools,
            patch("strategy_studio.application.tasks.market_pipeline._resolve_yahoo_targets", return_value=specs),
            patch(
                "strategy_studio.application.tasks.market_pipeline.enqueue_market_data_sync",
                side_effect=[
                    {
                        "ingestion_job_id": 101,
                        "child_ingestion_job_ids": [201],
                        "symbols_total": 2,
                        "symbols_download_required": 1,
                        "symbols_download_skipped_by_watermark": 1,
                        "status": "waiting",
                        "skip_derivative_calculation": True,
                    },
                    {
                        "ingestion_job_id": 102,
                        "child_ingestion_job_ids": [202],
                        "symbols_total": 2,
                        "symbols_download_required": 0,
                        "symbols_download_skipped_by_watermark": 2,
                        "status": "waiting",
                        "skip_derivative_calculation": True,
                    },
                ],
            ) as mock_enqueue,
            patch(
                "strategy_studio.application.tasks.market_pipeline._execute_direct_market_data_task",
                return_value={"status": "succeeded"},
            ) as mock_stage1,
            patch(
                "strategy_studio.application.tasks.market_pipeline._group_specs_by_source_pool",
                return_value=[("ai", "AI产业链", specs)],
            ),
            patch(
                "strategy_studio.application.tasks.market_pipeline._run_pool_derivative_batch",
                return_value={
                    "status": "succeeded",
                    "symbols_derivatives_recalculated": 2,
                    "symbols_derivative_failed": 0,
                    "rows_upserted": 128,
                    "symbols_persisted": 2,
                    "market_data_read_queries": 4,
                    "derivative_commit_transactions": 1,
                    "timing": {
                        "derivative_seconds": 7.7,
                        "bulk_load_seconds": 1.2,
                        "indicator_seconds": 2.3,
                        "signal_seconds": 3.4,
                        "persist_seconds": 0.8,
                    },
                    "symbol_timings": [
                        {
                            "symbol": "300308.SZ",
                            "frame_rows": 240,
                            "indicator_seconds": 1.1,
                            "signal_seconds": 2.2,
                            "total_seconds": 4.4,
                        },
                        {
                            "symbol": "002281.SZ",
                            "frame_rows": 245,
                            "indicator_seconds": 1.4,
                            "signal_seconds": 2.7,
                            "total_seconds": 5.1,
                        },
                    ],
                },
            ) as mock_stage2,
        ):
            result = _execute_direct_market_signal_pipeline_task(
                task,
                progress=progress,
                download_workers=4,
                compute_workers=8,
            )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(mock_enqueue.call_count, 2)
        ensure_pools.assert_called_once_with()
        self.assertEqual(mock_stage1.call_count, 2)
        mock_stage2.assert_called_once()
        self.assertEqual(mock_stage2.call_args.kwargs["symbols"], ["300308.SZ", "002281.SZ"])
        self.assertIn("阶段 1/2 K线下载 [1d]", mock_stage1.call_args_list[0].args[0])
        self.assertTrue(any("阶段 2/2 内存派生" in message for message in progress.messages))
        self.assertTrue(any("预加载 1.2s，指标 2.3s，信号+闭环 3.4s，写库 0.8s，总计 7.7s" in message for message in progress.messages))
        self.assertTrue(any("最慢 2 个标的：002281.SZ(5.1s/指标1.4/信号2.7/K线245)" in message for message in progress.messages))
        self.assertTrue(any("汇总耗时" in message for message in progress.messages))

    def test_count_market_delisted_symbols_only_for_direct_market_scope(self) -> None:
        from strategy_studio.application.tasks.market_pipeline import _count_market_delisted_symbols

        with patch(
            "strategy_studio.persistence.repositories.market_universe.count_market_universe_by_listing_status",
            return_value=2612,
        ) as mock_count:
            count = _count_market_delisted_symbols(object(), market="CN", has_symbol_pool=False)

        self.assertEqual(count, 2612)
        mock_count.assert_called_once()
        self.assertEqual(_count_market_delisted_symbols(object(), market="CN", has_symbol_pool=True), 0)

    def test_direct_market_signal_pipeline_can_skip_download_stage(self) -> None:
        progress = _ProgressDouble()
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d", "15m"),
            period_by_interval=(("1d", ""), ("15m", "45d"), ("1m", "7d")),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="task.yaml",
        )
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name="池内信号",
            symbol_pool="all",
            market="CN",
            signal_keys=("ema_cross_20_100",),
            max_symbols=2,
        )
        specs = [
            SimpleNamespace(symbol="300308.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
            SimpleNamespace(symbol="002281.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
        ]

        with (
            patch("strategy_studio.application.tasks.market_pipeline.load_market_data_runtime_config", return_value=runtime),
            patch("strategy_studio.application.tasks.market_pipeline.managed_session", return_value=_SessionContext(_SessionDouble(_make_item()))),
            patch("strategy_studio.application.tasks.market_pipeline.ensure_derivative_storage_ready"),
            patch("strategy_studio.application.tasks.market_pipeline.ensure_fixed_symbol_pools") as ensure_pools,
            patch("strategy_studio.application.tasks.market_pipeline._resolve_yahoo_targets", return_value=specs),
            patch("strategy_studio.application.tasks.market_pipeline.enqueue_market_data_sync") as mock_enqueue,
            patch(
                "strategy_studio.application.tasks.market_pipeline._execute_direct_market_data_task",
                return_value={"status": "succeeded"},
            ) as mock_stage1,
            patch(
                "strategy_studio.application.tasks.market_pipeline._group_specs_by_source_pool",
                return_value=[("ai", "AI产业链", specs)],
            ),
            patch(
                "strategy_studio.application.tasks.market_pipeline._run_pool_derivative_batch",
                return_value={
                    "status": "succeeded",
                    "symbols_derivatives_recalculated": 2,
                    "symbols_derivative_failed": 0,
                    "rows_upserted": 128,
                    "symbols_persisted": 2,
                    "timing": {
                        "derivative_seconds": 7.7,
                        "bulk_load_seconds": 1.2,
                        "indicator_seconds": 2.3,
                        "signal_seconds": 3.4,
                        "persist_seconds": 0.8,
                    },
                    "symbol_timings": [
                        {
                            "symbol": "300308.SZ",
                            "indicator_seconds": 1.1,
                            "signal_seconds": 2.2,
                            "total_seconds": 4.4,
                        },
                        {
                            "symbol": "002281.SZ",
                            "indicator_seconds": 1.4,
                            "signal_seconds": 2.7,
                            "total_seconds": 5.1,
                        },
                    ],
                },
            ) as mock_stage2,
        ):
            result = _execute_direct_market_signal_pipeline_task(
                task,
                progress=progress,
                download_workers=4,
                compute_workers=8,
                skip_download_stage=True,
            )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(mock_enqueue.call_count, 0)
        ensure_pools.assert_called_once_with()
        self.assertEqual(mock_stage1.call_count, 0)
        mock_stage2.assert_called_once()
        self.assertEqual(mock_stage2.call_args.kwargs["symbols"], ["300308.SZ", "002281.SZ"])
        self.assertEqual(result["pipeline_timing"]["watermark_filter_seconds"], 0.0)
        self.assertEqual(result["pipeline_timing"]["download_seconds"], 0.0)
        self.assertTrue(any("阶段 1/2 K线下载：已按配置跳过" in message for message in progress.messages))
        self.assertTrue(any("阶段 2/2 内存派生" in message for message in progress.messages))
        self.assertTrue(any("内存派生 AI产业链 完成 status=succeeded" in message for message in progress.messages))
        self.assertTrue(any("最慢 2 个标的：002281.SZ(5.1s/指标1.4/信号2.7)" in message for message in progress.messages))

    def test_missing_fixed_pool_import_failure_stops_before_download(self) -> None:
        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline", name="全球指数合集", symbol_pool="global_indices", market=None,
        )
        with (
            patch("strategy_studio.application.tasks.market_pipeline.load_market_data_runtime_config",
                  return_value=MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),),
                                                       indicator_keys=("ema",), signal_keys=("ema_cross_20_100",))),
            patch("strategy_studio.application.tasks.market_pipeline.ensure_fixed_symbol_pools",
                  side_effect=RuntimeError("股票池导入失败")),
            patch("strategy_studio.application.tasks.market_pipeline._resolve_yahoo_targets") as resolve_targets,
            patch("strategy_studio.application.tasks.market_pipeline.enqueue_market_data_sync") as enqueue,
        ):
            with self.assertRaisesRegex(RuntimeError, "股票池导入失败"):
                _execute_direct_market_signal_pipeline_task(
                    task, progress=_ProgressDouble(), download_workers=4, compute_workers=8,
                )
        resolve_targets.assert_not_called()
        enqueue.assert_not_called()

    def test_signal_backtest_request_carries_task_run_context(self) -> None:
        item = _make_item(kind="signal_backtest")
        session = _SessionDouble(item)
        captured_requests = []
        task = SignalBacktestTaskConfig(
            kind="signal_backtest",
            name="回测 EMA",
            symbol="SPY",
            interval="1d",
            signal_key="ema_cross_20_100",
            signal_parameters={"fast_span": 20, "slow_span": 100},
            entry_event_types=None,
            exit_event_types=None,
            years_total=None,
            window_years=None,
            step_years=None,
            end_date=None,
            validation_start="2024-01-01",
            validation_end=None,
            lookback_days=None,
            validation_ratio=None,
            execution_profile="realistic",
            commission_bps=None,
            slippage_bps=None,
            max_position_ratio=None,
            stop_loss_pct=None,
            cooldown_bars=None,
            benchmark="buy_hold",
            benchmarks=None,
            left_side_policy=None,
            force_exit_loss_pct=None,
            jobs=1,
            export=TaskExportConfig(format="svg", path=""),
        )

        def submit_backtest(request):
            captured_requests.append(request)
            return {"job_id": 88}

        with (
            patch("strategy_studio.application.tasks.executor.submit_backtest", side_effect=submit_backtest),
            patch("strategy_studio.application.tasks.executor.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.application.tasks.executor.recalculate_task_run_status"),
        ):
            _submit_task_item(item, task=task, run_key="cli-run", progress=_ProgressDouble())  # type: ignore[arg-type]

        self.assertEqual(len(captured_requests), 1)
        request = captured_requests[0]
        self.assertEqual(request.task_run_key, "cli-run")
        self.assertEqual(request.task_run_item_id, 5)
        self.assertEqual(request.backtest_mode, "signal")
        self.assertEqual(item.job_kind, "backtest")
        self.assertEqual(item.job_id, 88)

    def test_read_market_data_status_uses_pipeline_step_progress(self) -> None:
        item = _make_item(kind="instrument_pipeline")
        item.job_kind = "market_data"
        item.job_id = 77
        job = DataIngestionJob(
            id=77,
            status="running",
            targets_total=2,
            targets_completed=0,
            rows_inserted=0,
            rows_updated=0,
            summary_json={
                "worker_stage": "running",
                "current_step": "下载日线",
                "current_step_index": 1,
                "pipeline_steps_total": 2,
                "pipeline_steps_completed": 0,
                "current_interval": "1d",
                "current_symbol": "SPY",
                "symbols_total": 4,
                "symbols_processed": 2,
            },
        )
        payload = _read_job_status(_SessionDouble(item, job), item)

        self.assertEqual(payload["status"], "running")
        self.assertEqual(payload["progress_pct"], 25.0)
        self.assertEqual(payload["stage_message"], "行情 pipeline 1/2: 下载日线 (1d SPY 2/4)")

    def test_market_data_stage_message_renders_instrument_data_two_stages(self) -> None:
        # 基础信息阶段：第一阶段的 1/4 进度，2 个标的之一刚完成基础信息。
        profile_message = _market_data_stage_message(
            status="running",
            summary={
                "stage_kind": "instrument_data",
                "current_step": "基础信息",
                "current_step_index": 1,
                "pipeline_steps_total": 4,
                "pipeline_steps_completed": 0,
                "current_symbol": "AAPL",
                "symbols_total": 2,
                "symbols_processed": 0,
            },
        )
        self.assertEqual(profile_message, "行情 pipeline 1/4: 基础信息 (AAPL 0/2)")

        # 财务信息阶段：第二阶段跑完一个标的，1/2 标的全流程完成。
        financial_message = _market_data_stage_message(
            status="running",
            summary={
                "stage_kind": "instrument_data",
                "current_step": "财务信息",
                "current_step_index": 3,
                "pipeline_steps_total": 4,
                "pipeline_steps_completed": 2,
                "current_symbol": "MSFT",
                "symbols_total": 2,
                "symbols_processed": 1,
            },
        )
        self.assertEqual(financial_message, "行情 pipeline 3/4: 财务信息 (MSFT 1/2)")

    def test_market_data_stage_message_renders_instrument_data_skipped(self) -> None:
        message = _market_data_stage_message(
            status="skipped",
            summary={
                "stage_kind": "instrument_data",
                "skipped_symbols_by_process_date": ["AAPL", "MSFT"],
            },
        )
        self.assertEqual(message, "目标今日已处理，跳过：AAPL, MSFT。")

    def test_read_market_data_status_aggregates_batch_child_progress(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        item.job_kind = "market_data"
        item.job_id = 80
        parent = DataIngestionJob(
            id=80,
            status="running",
            targets_total=3,
            targets_completed=0,
            rows_inserted=0,
            rows_updated=0,
            summary_json={
                "batch": True,
                "child_ingestion_job_ids": [81, 82, 83],
                "symbols_total": 3,
                "symbols_processed": 0,
            },
        )
        children = [
            DataIngestionJob(id=81, status="succeeded", targets_total=1, targets_completed=1, rows_inserted=10, rows_updated=2),
            DataIngestionJob(
                id=82,
                status="running",
                targets_total=2,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                summary_json={
                    "current_step": "Yahoo 日线同步",
                    "current_step_index": 1,
                    "pipeline_steps_total": 2,
                    "pipeline_steps_completed": 0,
                    "current_interval": "1d",
                    "current_symbol": "600519.SS",
                    "symbols_total": 1,
                    "symbols_processed": 1,
                },
            ),
            DataIngestionJob(id=83, status="queued", targets_total=1, targets_completed=0, rows_inserted=0, rows_updated=0),
        ]

        payload = _read_job_status(_SessionDouble(item, parent, children), item)

        self.assertEqual(payload["status"], "running")
        self.assertEqual(payload["progress_pct"], 66.7)
        self.assertIn("完成 2/3", payload["stage_message"])
        self.assertIn("K线下载跳过 0", payload["stage_message"])
        self.assertIn("其他跳过 0", payload["stage_message"])
        self.assertIn("行情 pipeline 1/2: Yahoo 日线同步 (1d 600519.SS 1/1)", payload["stage_message"])
        self.assertEqual(payload["result_json"]["summary"]["symbols_processed"], 2)
        self.assertEqual(payload["result_json"]["summary"]["children_running"], 1)

    def test_read_market_data_status_splits_derivative_failures(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        item.job_kind = "market_data"
        item.job_id = 90
        parent = DataIngestionJob(
            id=90,
            status="running",
            targets_total=2,
            targets_completed=0,
            summary_json={
                "batch": True,
                "child_ingestion_job_ids": [91, 92],
                "symbols_total": 2,
                "symbols_processed": 0,
            },
        )
        children = [
            DataIngestionJob(
                id=91,
                status="partially_failed",
                targets_total=1,
                targets_completed=1,
                summary_json={
                    "workflow_results": [
                        {
                            "symbols_failed": 0,
                            "derivative_failed": 1,
                            "symbols_skipped": 0,
                        }
                    ]
                },
            ),
            DataIngestionJob(
                id=92,
                status="failed",
                targets_total=1,
                targets_completed=1,
                summary_json={"symbols_failed": 1},
            ),
        ]

        payload = _read_job_status(_SessionDouble(item, parent, children), item)

        self.assertIn("完成 2/2", payload["stage_message"])
        self.assertIn("下载失败 1", payload["stage_message"])
        self.assertIn("派生失败 1", payload["stage_message"])
        summary = payload["result_json"]["summary"]
        self.assertEqual(summary["symbols_failed"], 1)
        self.assertEqual(summary["symbols_derivative_failed"], 1)

    def test_read_market_data_status_shows_skipped_symbol_samples(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        item.job_kind = "market_data"
        item.job_id = 95
        parent = DataIngestionJob(
            id=95,
            status="running",
            targets_total=2,
            targets_completed=0,
            summary_json={
                "batch": True,
                "child_ingestion_job_ids": [96, 97],
                "symbols_total": 2,
                "symbols_processed": 0,
            },
        )
        children = [
            DataIngestionJob(
                id=96,
                status="skipped",
                targets_total=1,
                targets_completed=1,
                summary_json={
                    "symbols_skipped": 1,
                    "skipped_symbols_by_process_date": ["600519.SS"],
                },
            ),
            DataIngestionJob(id=97, status="queued", targets_total=1, targets_completed=0),
        ]

        payload = _read_job_status(_SessionDouble(item, parent, children), item)

        self.assertIn("跳过 1", payload["stage_message"])
        self.assertNotIn("跳过样例 600519.SS", payload["stage_message"])
        self.assertEqual(payload["result_json"]["summary"]["skipped_symbol_samples"], ["600519.SS"])
        self.assertEqual(payload["result_json"]["summary"]["skipped_symbol_samples"], ["600519.SS"])

    def test_snapshot_direct_market_children_progress_uses_symbol_totals(self) -> None:
        item = _make_item(kind="market_signal_pipeline")
        children = [
            DataIngestionJob(
                id=81,
                status="running",
                targets_total=3,
                targets_completed=0,
                summary_json={
                    "symbols_total": 3,
                    "symbols_processed": 1,
                    "current_step": "Yahoo 日线同步",
                    "current_step_index": 1,
                    "pipeline_steps_total": 1,
                    "pipeline_steps_completed": 0,
                    "current_interval": "1d",
                    "current_symbol": "600519.SS",
                },
            ),
            DataIngestionJob(
                id=82,
                status="queued",
                targets_total=2,
                targets_completed=0,
                summary_json={"symbols_total": 2, "symbols_processed": 0},
            ),
        ]

        with patch(
            "strategy_studio.application.tasks.market_download.managed_session",
            return_value=_SessionContext(_SessionDouble(item, None, children)),
        ):
            snapshot = _snapshot_direct_market_children_progress([81, 82], child_index_map={81: 1, 82: 2})

        self.assertEqual(snapshot["total"], 5)
        self.assertEqual(snapshot["completed"], 1)
        self.assertEqual(snapshot["running"], 2)
        self.assertEqual(snapshot["queued"], 2)
        self.assertIn("整体进度 1/5 (20.0%)", snapshot["message"])
        self.assertIn("当前：job#1 job_id=81", snapshot["message"])

    def test_read_market_data_status_maps_completed_to_succeeded(self) -> None:
        item = _make_item(kind="instrument_pipeline")
        item.job_kind = "market_data"
        item.job_id = 78
        job = DataIngestionJob(
            id=78,
            status="skipped",
            targets_total=1,
            targets_completed=1,
            rows_inserted=0,
            rows_updated=0,
            summary_json={
                "skip_reason": "process_success_date",
                "skipped_symbols_by_process_date": ["SPY"],
            },
        )
        payload = _read_job_status(_SessionDouble(item, job), item)

        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["progress_pct"], 100.0)
        self.assertEqual(payload["stage_message"], "目标今日已处理，跳过：SPY。")

    def test_market_data_timing_lines_show_download_storage_and_compute(self) -> None:
        lines = _market_data_timing_lines(
            {
                "summary": {
                    "pipeline_timing": {
                        "download_seconds": 1.2,
                        "raw_sync_seconds": 2.3,
                        "derivative_seconds": 9.4,
                        "total_seconds": 12.9,
                    },
                    "workflow_results": [
                        {
                            "step_label": "Yahoo 日线同步",
                            "interval": "1d",
                            "bars_inserted": 0,
                            "bars_updated": 7048,
                            "timing": {
                                "download_seconds": 1.2,
                                "raw_sync_seconds": 2.3,
                                "derivative_seconds": 9.4,
                                "total_seconds": 12.9,
                            },
                        }
                    ],
                }
            }
        )

        self.assertEqual(lines[0], "耗时拆分：")
        self.assertIn("合计：下载 1.2s，入库 2.3s，计算 9.4s，总计 12.9s", lines[1])
        self.assertIn("Yahoo 日线同步(1d)：下载 1.2s，入库 2.3s，计算 9.4s", lines[2])

    def test_pool_download_progress_line_shows_batch_counts(self) -> None:
        line = _format_pool_download_progress_line(
            {
                "status": "running",
                "stage_message": "行情任务 running",
                "result_json": {
                    "job_id": 99,
                    "targets_completed": 8,
                    "targets_total": 10,
                    "summary": {
                        "symbols_processed": 8,
                        "symbols_total": 10,
                        "symbols_failed": 1,
                        "symbols_derivative_failed": 2,
                        "symbols_skipped": 3,
                        "symbols_download_skipped_by_watermark": 4,
                        "current_pool_key": "nasdaq_100",
                        "current_pool_name": "纳斯达克 100",
                        "skipped_symbols_by_process_date": ["AAPL", "MSFT", "NVDA"],
                    },
                },
            }
        )

        self.assertIn("job_id=99", line)
        self.assertIn("完成 8/10", line)
        self.assertIn("下载失败 1", line)
        self.assertIn("派生失败 2", line)
        self.assertIn("K线下载跳过 4", line)
        self.assertIn("其他跳过 3", line)
        self.assertIn("当前合约池=纳斯达克 100 (nasdaq_100)", line)
        self.assertNotIn("跳过样例", line)
        self.assertIn("行情任务 running", line)

    def test_symbol_pool_backtest_source_label_uses_yahoo_raw(self) -> None:
        self.assertEqual(_symbol_pool_backtest_source_label(), "yahoo:raw")


class AggregateRunSummaryTests(unittest.TestCase):
    def _make_run(self) -> TaskRun:
        return TaskRun(id=1, run_key="cli-aggregate")

    def test_aggregates_market_and_pool_signals(self) -> None:
        run = self._make_run()
        started = datetime(2026, 6, 30, 9, 0, 0, tzinfo=UTC)
        ended = started + timedelta(seconds=42)
        market_item = TaskRunItem(
            id=2,
            run=run,
            item_order=1,
            kind="instrument_pipeline",
            name="下载 SPY",
            status="succeeded",
            progress_pct=100.0,
            started_at=started,
            completed_at=ended,
            stage_message="行情任务 succeeded",
            result_json={
                "download": {
                    "job_id": 99,
                    "rows_inserted": 1500,
                    "rows_updated": 0,
                    "targets_total": 1,
                    "targets_completed": 1,
                    "summary": {
                        "symbols_total": 1,
                        "symbols_processed": 1,
                        "symbols_skipped": 0,
                        "skipped_symbols_by_process_date": ["SPY"],
                        "symbols_failed": 0,
                        "symbols_derivative_failed": 1,
                    },
                }
            },
        )
        pool_item = TaskRunItem(
            id=3,
            run=run,
            item_order=2,
            kind="symbol_pool_signal_backtest",
            name="池级回测",
            status="succeeded",
            progress_pct=100.0,
            started_at=started + timedelta(seconds=2),
            completed_at=ended,
            stage_message="池级汇总报告已导出",
            result_json={
                "symbol_pool": "sse_50",
                "total_runs": 50,
                "success_runs": 48,
                "failed_runs": 2,
                "signal_events": 612,
                "in_memory_kline_coverage": 50,
                "in_memory_missing_symbols": 0,
                "export_path": "outputs/cli-reports/pools/sse_50.html",
            },
        )

        summary = _aggregate_run_summary([market_item, pool_item])

        self.assertEqual(summary["total_items"], 2)
        self.assertEqual(summary["completed_items"], 2)
        self.assertEqual(summary["failed_items"], 0)
        self.assertEqual(summary["total_elapsed_seconds"], 42.0)
        market = summary["market_data"]
        self.assertEqual(market["instrument_pipelines"], 1)
        self.assertEqual(market["symbols_total"], 1)
        self.assertEqual(market["symbols_processed"], 1)
        self.assertEqual(market["bars_inserted"], 1500)
        self.assertEqual(market["symbols_derivative_failed"], 1)
        self.assertEqual(market["skipped_symbol_samples"], ["SPY"])
        backtests = summary["backtests"]
        self.assertEqual(backtests["items"], 1)
        self.assertEqual(backtests["samples_total"], 50)
        self.assertEqual(backtests["samples_succeeded"], 48)
        self.assertEqual(backtests["signal_event_count"], 612)
        self.assertEqual(backtests["kline_coverage_symbols"], 50)
        self.assertIn("outputs/cli-reports/pools/sse_50.html", summary["export_paths"])
        self.assertEqual(len(summary["phases"]), 2)
        self.assertEqual(_item_elapsed_seconds(market_item), 42.0)

    def test_aggregates_handles_empty_items(self) -> None:
        summary = _aggregate_run_summary([])
        self.assertEqual(summary["total_items"], 0)
        self.assertEqual(summary["total_elapsed_seconds"], None)
        self.assertEqual(summary["export_paths"], [])

    def test_aggregates_skipped_symbols_distinguished(self) -> None:
        run = self._make_run()
        started = datetime(2026, 6, 30, 9, 0, 0, tzinfo=UTC)
        ended = started + timedelta(seconds=3)
        market_item = TaskRunItem(
            id=4,
            run=run,
            item_order=1,
            kind="instrument_pipeline",
            name="池行情",
            status="succeeded",
            progress_pct=100.0,
            started_at=started,
            completed_at=ended,
            result_json={
                "download": {
                    "summary": {
                        "symbols_total": 100,
                        "symbols_processed": 100,
                        "symbols_skipped": 80,
                        "skipped_symbols_by_process_date": ["000001.SZ", "000002.SZ"],
                        "symbols_failed": 0,
                    }
                }
            },
        )

        summary = _aggregate_run_summary([market_item])
        market = summary["market_data"]
        self.assertEqual(market["symbols_total"], 100)
        self.assertEqual(market["symbols_processed"], 100)
        self.assertEqual(market["symbols_skipped"], 80)
        self.assertEqual(market["skipped_symbol_samples"], ["000001.SZ", "000002.SZ"])
        # 调用方应能用 symbols_processed - symbols_skipped 推出本次新下载 20

    def test_print_run_summary_renders_key_sections(self) -> None:
        import io
        from contextlib import redirect_stdout

        summary = {
            "total_items": 1,
            "completed_items": 1,
            "failed_items": 0,
            "total_elapsed_seconds": 5.0,
            "started_at": "2026-06-30T09:00:00+00:00",
            "completed_at": "2026-06-30T09:00:05+00:00",
            "market_data": {
                "instrument_pipelines": 1,
                "symbols_total": 1,
                "symbols_processed": 1,
                "symbols_skipped": 0,
                "skipped_symbol_samples": ["SPY"],
                "symbols_failed": 0,
                "symbols_derivative_failed": 1,
                "bars_inserted": 0,
                "bars_updated": 0,
            },
            "backtests": {
                "items": 1,
                "samples_total": 1,
                "samples_succeeded": 1,
                "samples_failed": 0,
                "signal_event_count": 12,
                "kline_coverage_symbols": 1,
                "kline_missing_symbols": 0,
            },
            "export_paths": ["outputs/cli-reports/x.html"],
            "phases": [
                {
                    "item_id": 1,
                    "item_order": 1,
                    "kind": "instrument_pipeline",
                    "name": "下载",
                    "status": "succeeded",
                    "elapsed_seconds": 5.0,
                    "stage_message": "",
                }
            ],
        }
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            _print_run_summary(summary)
        output = buffer.getvalue()
        self.assertIn("CLI 运行汇总报告", output)
        self.assertIn("K 线完整 1/1", output)
        self.assertIn("本次新下载 1", output)
        self.assertIn("本次跳过 0", output)
        self.assertIn("行情跳过样例：SPY", output)
        self.assertIn("派生失败 1", output)
        self.assertIn("信号事件累计 12 条", output)
        self.assertIn("outputs/cli-reports/x.html", output)
        self.assertIn("[1/1]", output)


class RunsForDbStorageTests(unittest.TestCase):
    """覆盖 :func:`_runs_for_db_storage`：写入 PostgreSQL JSONB 前必须去掉 DataFrame。"""

    def test_strips_benchmarks_dict_so_result_json_is_jsonb_safe(self) -> None:
        import json

        import pandas as pd

        runs = [
            {
                "symbol": "510300.SS",
                "window_label": "2020-06-30~2025-06-30",
                "status": "succeeded",
                "net_return_pct": -10.0,
                "equity_curve": [{"curve_time": "2020-06-30", "equity": 100.0}],
                "benchmarks": {
                    "buy_hold": {
                        "summary": {"NetReturnPct": -5.0},
                        "equity_curve": pd.DataFrame({"Equity": [100.0, 99.0]}),
                        "trades": pd.DataFrame({"EntryTime": [pd.Timestamp("2020-06-30")]}),
                        "events": pd.DataFrame(columns=["Date", "EventType"]),
                    },
                    "dca_weekly": {
                        "summary": {"NetReturnPct": -3.0},
                        "equity_curve": pd.DataFrame({"Equity": [100.0, 100.5]}),
                    },
                },
                "buy_hold_return_pct": -5.0,
                "dca_weekly_return_pct": -3.0,
            }
        ]

        sanitized = _runs_for_db_storage(runs)
        self.assertEqual(len(sanitized), 1)
        run = sanitized[0]
        self.assertNotIn("benchmarks", run)
        # 摘要列必须保留，否则后续按基准筛选会丢失
        self.assertEqual(run["buy_hold_return_pct"], -5.0)
        self.assertEqual(run["dca_weekly_return_pct"], -3.0)
        # 真实写入 PostgreSQL JSONB 会经过 psycopg 的 json.dumps，这里复现一次
        # 序列化链路，确保不再抛 "Object of type DataFrame is not JSON serializable"。
        encoded = json.dumps({"runs": sanitized}, ensure_ascii=False, default=str)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["runs"][0]["symbol"], "510300.SS")
        self.assertNotIn("benchmarks", decoded["runs"][0])

    def test_preserves_non_dict_entries_as_empty_list(self) -> None:
        self.assertEqual(_runs_for_db_storage([]), [])
        # 防御性：非 dict 元素（如 None）应该被跳过，而不是抛错。
        self.assertEqual(_runs_for_db_storage([None, "bad"]), [])

    def test_does_not_mutate_original_runs_list(self) -> None:
        runs = [
            {
                "symbol": "510300.SS",
                "status": "succeeded",
                "benchmarks": {"buy_hold": {"summary": {}}},
            }
        ]
        snapshot = dict(runs[0])
        _runs_for_db_storage(runs)
        # 原 runs[0] 必须保留 benchmarks，DB 副本与渲染 payload 互不影响。
        self.assertEqual(runs[0], snapshot)
        self.assertIn("benchmarks", runs[0])

    def test_fast_persist_result_json_strips_dataframe_runs_before_jsonb(self) -> None:
        import json

        import pandas as pd

        runs = [
            {
                "symbol": "600519.SS",
                "status": "succeeded",
                "window_label": "2020-01-01~2025-01-01",
                "benchmarks": {"buy_hold": {"equity_curve": pd.DataFrame({"Equity": [1.0, 1.1]})}},
                "trades": pd.DataFrame({"EntryTime": [pd.Timestamp("2020-01-01")]}),
                "events": [{"Date": "2020-01-01", "EventType": "golden_cross"}],
            }
        ]

        payload = _build_pool_fast_persist_result_json(
            payload={"report_kind": "symbol_pool_rolling", "runs": runs},
            runs=runs,
            success_count=1,
            failed_count=0,
            cancelled_count=0,
            signal_event_count=3,
            payload_path="outputs/cli-reports/pool/index.html",
            artifact_paths={"summary": "outputs/cli-reports/pool/index.html"},
            worker_count=4,
            price_frames={"600519.SS": {"series_id": 1}},
            missing_symbols=[],
            persist_summary={"report_ids": [1], "job_ids": [2], "experiment_id": 3},
        )

        encoded = json.dumps(payload, ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["runs"][0]["symbol"], "600519.SS")
        self.assertNotIn("benchmarks", decoded["runs"][0])
        self.assertNotIn("trades", decoded["runs"][0])


class ExportTargetLayoutTests(unittest.TestCase):
    """路径解析必须把「同一次报告」的所有文件收敛到独立目录。"""

    def test_pool_bundle_writes_to_per_report_directory_with_short_filenames(self) -> None:
        """_write_pool_report_bundle 必须在同目录下写短文件名附件，per-window 进 windows/ 子目录。"""
        import tempfile
        from pathlib import Path

        from strategy_studio.application.tasks.report_exports import _write_pool_report_bundle

        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "demo_report"
            payload = {
                "title": "demo",
                "report_kind": "single_symbol_rolling",
                "symbol_pool": "510300.SS",
                "pool_name": "510300.SS",
                "signal_key": "ema_cross_20_100",
                "interval": "1d",
                "years_total": 10,
                "window_years": 5,
                "step_years": 1,
                "runs": [
                    {
                        "symbol": "510300.SS",
                        "name": "510300.SS",
                        "window_label": "2020-06-30~2025-06-30",
                        "validation_start": "2020-06-30",
                        "validation_end": "2025-06-30",
                        "status": "succeeded",
                        "net_return_pct": -10.0,
                        "annual_return_pct": -2.0,
                        "max_drawdown_pct": -30.0,
                        "sharpe_ratio": -0.3,
                        "win_rate_pct": 10.0,
                        "trade_count": 6,
                        "signal_event_count": 8,
                        "total_capital": 200000.0,
                        "final_equity": 180000.0,
                        "net_pnl": -20000.0,
                        "transaction_cost": 200.0,
                        "equity_curve": [
                            {"curve_time": "2020-06-30", "equity": 200000.0, "normalized_equity": 1.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                            {"curve_time": "2021-06-30", "equity": 190000.0, "normalized_equity": 0.95, "return_pct": -5.0, "drawdown_pct": -5.0},
                        ],
                        "price_bars": [
                            {"bar_time": "2020-06-30", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000.0},
                            {"bar_time": "2020-07-01", "open": 100.5, "high": 102.0, "low": 100.0, "close": 101.0, "volume": 1100.0},
                        ],
                        "trades": [
                            {"trade_time": "2020-07-15", "side": "BUY", "price": 101.0, "quantity": 100},
                            {"trade_time": "2020-09-15", "side": "SELL", "price": 105.0, "quantity": 100},
                        ],
                    },
                ],
            }
            artifacts, _ = _write_pool_report_bundle(
                payload,
                export_path=report_dir,
                payload_path=str(report_dir / "index.html"),
                fmt="html",
            )
            # 1. 主报告必须写到 <dir>/index.html
            self.assertTrue((report_dir / "index.html").exists())
            # 2. 短文件名附件全部平级
            for short_name in ("runs.csv", "windows.csv", "manifest.json", "charts.svg"):
                self.assertTrue((report_dir / short_name).exists(), f"missing {short_name}")
            # 3. per-window SVG 必须进 windows/<symbol>.<window>/ 子目录
            expected_run_dir = report_dir / "windows" / "510300_SS.2020-06-30_2025-06-30"
            self.assertTrue(expected_run_dir.is_dir(), f"missing {expected_run_dir}")
            for kind in ("return", "sharpe", "kline"):
                self.assertTrue((expected_run_dir / f"{kind}.svg").exists(), f"missing {kind}.svg")
            # 4. artifact_paths 引用的是相对路径（不再是带 stem 前缀的扁平文件）。
            self.assertEqual(artifacts["summary"], str(report_dir / "index.html"))
            self.assertTrue(artifacts["runs_csv"].endswith("runs.csv"))
            self.assertIn("windows/", artifacts["run_kline_paths"][0])
            # 5. artifact_paths 里不应再出现带 stem 前缀的扁平 kline/sharpe/return 文件。
            for kind_paths in ("run_return_paths", "run_sharpe_paths", "run_kline_paths"):
                for path in artifacts[kind_paths]:
                    self.assertNotIn(".510300.SS.2020", path)
            # 6. windows 目录里没有 leak 出来的扁平旧命名文件。
            self.assertFalse((report_dir / "510300_SS.2020-06-30_2025-06-30.return.svg").exists())

    def test_runs_csv_includes_auto_benchmark_columns(self) -> None:
        """每个成功 run 必须自动跑 Buy & Hold / 定投周 / 定投月，并落进 runs.csv。"""
        import tempfile
        from pathlib import Path

        from strategy_studio.application.tasks.backtest_results import _extract_benchmark_summary_columns
        from strategy_studio.application.tasks.report_exports import _write_pool_report_bundle

        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "bench_test"
            payload = {
                "title": "bench test",
                "report_kind": "single_symbol_rolling",
                "symbol_pool": "510300.SS",
                "pool_name": "510300.SS",
                "signal_key": "ema_cross_20_100",
                "interval": "1d",
                "years_total": 10,
                "window_years": 5,
                "step_years": 1,
                "runs": [
                    {
                        "symbol": "510300.SS",
                        "name": "510300.SS",
                        "window_label": "2020-06-30~2025-06-30",
                        "validation_start": "2020-06-30",
                        "validation_end": "2025-06-30",
                        "status": "succeeded",
                        "net_return_pct": -10.0,
                        "annual_return_pct": -2.0,
                        "max_drawdown_pct": -30.0,
                        "sharpe_ratio": -0.3,
                        "total_capital": 200000.0,
                        "final_equity": 180000.0,
                        "net_pnl": -20000.0,
                        "transaction_cost": 200.0,
                        "equity_curve": [
                            {"curve_time": "2020-06-30", "equity": 200000.0, "normalized_equity": 1.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                        ],
                    },
                ],
            }
            _write_pool_report_bundle(
                payload,
                export_path=report_dir,
                payload_path=str(report_dir / "index.html"),
                fmt="html",
            )
            csv_text = (report_dir / "runs.csv").read_text(encoding="utf-8-sig")
            # 三组基准各自 6 列全部写进 runs.csv
            for key in ("buy_hold", "dca_weekly", "dca_monthly"):
                for suffix in (
                    "return_pct",
                    "final_equity",
                    "max_drawdown_pct",
                    "sharpe_ratio",
                    "trade_count",
                    "transaction_cost",
                ):
                    self.assertIn(f"{key}_{suffix}", csv_text, f"missing {key}_{suffix}")
            # 策略 vs 基准对比列
            self.assertIn("benchmark_return_pct", csv_text)
            self.assertIn("excess_return_pct", csv_text)
            # _extract_benchmark_summary_columns 直接消费 benchmarks 字典；
            # 验证 6 字段一组：return_pct / final_equity / max_drawdown_pct /
            # sharpe_ratio / trade_count / transaction_cost
            sample_benchmarks = {
                "buy_hold": {
                    "summary": {
                        "NetReturnPct": 5.0,
                        "FinalEquity": 210000.0,
                        "MaxDrawdownPct": -10.0,
                        "SharpeRatio": 0.5,
                        "TradeCount": 2,
                        "TransactionCost": 100.0,
                    }
                },
                "dca_weekly": {
                    "summary": {
                        "NetReturnPct": 3.0,
                        "FinalEquity": 206000.0,
                        "MaxDrawdownPct": -8.0,
                        "SharpeRatio": 0.4,
                        "TradeCount": 5,
                        "TransactionCost": 200.0,
                    }
                },
                "dca_monthly": {
                    "summary": {
                        "NetReturnPct": 2.5,
                        "FinalEquity": 205000.0,
                        "MaxDrawdownPct": -7.0,
                        "SharpeRatio": 0.3,
                        "TradeCount": 5,
                        "TransactionCost": 200.0,
                    }
                },
            }
            cols = _extract_benchmark_summary_columns(sample_benchmarks)
            for key in ("buy_hold", "dca_weekly", "dca_monthly"):
                self.assertEqual(cols[f"{key}_return_pct"], sample_benchmarks[key]["summary"]["NetReturnPct"])
                self.assertEqual(cols[f"{key}_final_equity"], sample_benchmarks[key]["summary"]["FinalEquity"])
                self.assertEqual(cols[f"{key}_max_drawdown_pct"], sample_benchmarks[key]["summary"]["MaxDrawdownPct"])
                self.assertEqual(cols[f"{key}_sharpe_ratio"], sample_benchmarks[key]["summary"]["SharpeRatio"])
                self.assertEqual(cols[f"{key}_trade_count"], sample_benchmarks[key]["summary"]["TradeCount"])
                self.assertEqual(cols[f"{key}_transaction_cost"], sample_benchmarks[key]["summary"]["TransactionCost"])

    def test_runs_csv_columns_follow_configured_benchmark_subset(self) -> None:
        """``payload['benchmark_keys']`` 决定 runs.csv 头部包含哪些基准列。"""
        import tempfile
        from pathlib import Path

        from strategy_studio.application.tasks.report_exports import _write_pool_report_bundle

        base_payload = {
            "title": "subset test",
            "report_kind": "single_symbol_rolling",
            "symbol_pool": "510300.SS",
            "pool_name": "510300.SS",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "step_years": 1,
            "runs": [
                {
                    "symbol": "510300.SS",
                    "name": "510300.SS",
                    "window_label": "2020-06-30~2025-06-30",
                    "validation_start": "2020-06-30",
                    "validation_end": "2025-06-30",
                    "status": "succeeded",
                    "net_return_pct": -10.0,
                    "annual_return_pct": -2.0,
                    "max_drawdown_pct": -30.0,
                    "sharpe_ratio": -0.3,
                    "total_capital": 200000.0,
                    "final_equity": 180000.0,
                    "net_pnl": -20000.0,
                    "transaction_cost": 200.0,
                    "buy_hold_return_pct": 4.0,
                    "dca_weekly_return_pct": 2.0,
                    "dca_monthly_return_pct": 1.0,
                    "equity_curve": [
                        {"curve_time": "2020-06-30", "equity": 200000.0, "normalized_equity": 1.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                    ],
                },
            ],
        }

        # 配置只跑 buy_hold：runs.csv 应只有 6 列 buy_hold_*；dca_weekly/dca_monthly 列不应出现。
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "subset_only_buy_hold"
            payload = dict(base_payload)
            payload["benchmark_keys"] = ["buy_hold"]
            payload["runs"] = [dict(base_payload["runs"][0])]
            payload["runs"][0]["benchmarks"] = {"buy_hold": {"summary": {"NetReturnPct": 4.0}}}
            _write_pool_report_bundle(
                payload,
                export_path=report_dir,
                payload_path=str(report_dir / "index.html"),
                fmt="html",
            )
            csv_text = (report_dir / "runs.csv").read_text(encoding="utf-8-sig")
            self.assertIn("buy_hold_return_pct", csv_text)
            self.assertIn("buy_hold_final_equity", csv_text)
            self.assertIn("buy_hold_max_drawdown_pct", csv_text)
            self.assertIn("buy_hold_sharpe_ratio", csv_text)
            self.assertIn("buy_hold_trade_count", csv_text)
            self.assertIn("buy_hold_transaction_cost", csv_text)
            self.assertNotIn("dca_weekly_return_pct", csv_text)
            self.assertNotIn("dca_monthly_return_pct", csv_text)

        # 配置完全关闭：runs.csv 应没有任何 buy_hold_*/dca_*/列。
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "subset_empty"
            payload = dict(base_payload)
            payload["benchmark_keys"] = []
            payload["runs"] = [dict(base_payload["runs"][0])]
            payload["runs"][0]["benchmarks"] = {}
            _write_pool_report_bundle(
                payload,
                export_path=report_dir,
                payload_path=str(report_dir / "index.html"),
                fmt="html",
            )
            csv_text = (report_dir / "runs.csv").read_text(encoding="utf-8-sig")
            self.assertNotIn("buy_hold_", csv_text)
            self.assertNotIn("dca_weekly_", csv_text)
            self.assertNotIn("dca_monthly_", csv_text)

    def test_strips_price_bars_and_trades_for_db_storage(self) -> None:
        """K 线 OHLCV 与成交明细只用于渲染，写 DB 前必须剥离，避免 result_json 膨胀。"""

        runs = [
            {
                "symbol": "510300.SS",
                "window_label": "2020-06-30~2025-06-30",
                "status": "succeeded",
                "net_return_pct": -10.0,
                "equity_curve": [{"curve_time": "2020-06-30", "equity": 100.0}],
                "price_bars": [
                    {
                        "bar_time": "2020-06-30",
                        "open": 100.0,
                        "high": 101.0,
                        "low": 99.0,
                        "close": 100.5,
                        "volume": 1000.0,
                    }
                ],
                "trades": [
                    {
                        "trade_time": "2020-07-01",
                        "side": "BUY",
                        "price": 99.5,
                        "quantity": 100,
                        "pnl": 0.0,
                    }
                ],
                "events": [
                    {"Date": "2020-07-01", "EventType": "golden_cross", "Price": 99.5},
                ],
                "total_capital": 200000.0,
                "final_equity": 180000.0,
                "net_pnl": -20000.0,
            }
        ]

        sanitized = _runs_for_db_storage(runs)
        run = sanitized[0]
        # K 线 / 成交明细 / 事件必须从 DB 副本剥掉，但内存原 dict 必须保留
        self.assertNotIn("price_bars", run)
        self.assertNotIn("trades", run)
        self.assertNotIn("events", run)
        # 其它资金 / 摘要列必须保留，否则后续筛选会丢指标
        self.assertEqual(run["net_return_pct"], -10.0)
        self.assertEqual(run["total_capital"], 200000.0)
        self.assertEqual(run["final_equity"], 180000.0)
        self.assertEqual(run["net_pnl"], -20000.0)
        # 验证原 runs[0] 仍带 price_bars / trades（不被改写）
        self.assertIn("price_bars", runs[0])
        self.assertIn("trades", runs[0])
        self.assertIn("events", runs[0])

    def test_pool_equity_curve_payload_includes_return_and_drawdown_pct(self) -> None:
        """equity_curve payload 必须带 return_pct 与 drawdown_pct，方便下游 per-window 报告直接复用。"""

        import pandas as pd

        from strategy_studio.application.tasks.memory_samples import _pool_equity_curve_payload_from_signal_run

        index = pd.date_range("2020-06-30", periods=4, freq="D")
        equity_curve = pd.DataFrame(
            {
                "Equity": [200000.0, 210000.0, 220000.0, 215000.0],
                "DrawdownPct": [0.0, 0.0, -0.0227272727272727, -0.0227272727272727],
            },
            index=index,
        )
        signal_run = {
            "equity_curve": equity_curve,
            "summary": {"TotalCapital": 200000.0},
        }

        rows = _pool_equity_curve_payload_from_signal_run(signal_run)
        self.assertEqual(len(rows), 4)
        # 第一根 return_pct 应为 0（基准），最后一根约 7.5%（盈利）
        self.assertEqual(rows[0]["return_pct"], 0.0)
        self.assertGreater(rows[-1]["return_pct"], 7.0)
        # drawdown_pct 应转为百分比单位（-2.27%）
        self.assertIsNotNone(rows[-1]["drawdown_pct"])
        self.assertLess(rows[-1]["drawdown_pct"], 0.0)
        # normalized_equity 仍以首个 equity 为基准
        self.assertEqual(rows[0]["normalized_equity"], 1.0)
        self.assertAlmostEqual(rows[-1]["normalized_equity"], 215000.0 / 200000.0)


class FastPersistDispatchTests(unittest.TestCase):
    """fast_persist 通道派发 + cancel_event 机制。"""

    def test_resolve_pool_in_memory_mode_dispatches_three_states(self) -> None:
        from strategy_studio.application.tasks.pool_backtest import _resolve_pool_in_memory_mode

        self.assertEqual(_resolve_pool_in_memory_mode(False), "per_sample")
        self.assertEqual(_resolve_pool_in_memory_mode(True), "in_memory")
        self.assertEqual(_resolve_pool_in_memory_mode("fast_persist"), "fast_persist")
        self.assertEqual(_resolve_pool_in_memory_mode("FastPersist"), "fast_persist")
        self.assertEqual(_resolve_pool_in_memory_mode("batch"), "fast_persist")
        self.assertEqual(_resolve_pool_in_memory_mode("false"), "per_sample")
        self.assertEqual(_resolve_pool_in_memory_mode("1"), "in_memory")
        self.assertEqual(_resolve_pool_in_memory_mode(None), "per_sample")
        self.assertEqual(_resolve_pool_in_memory_mode(""), "per_sample")
        with self.assertRaisesRegex(ValueError, "未知值"):
            _resolve_pool_in_memory_mode("magic")

    def test_cancel_registry_round_trip(self) -> None:
        from strategy_studio.application.tasks.cancellation import _register_cancel_event, _trigger_cancel_for_run, _unregister_cancel_event

        run_key = "unit_test_cancel_round_trip"
        try:
            event = _register_cancel_event(run_key)
            self.assertFalse(event.is_set())
            # 重复注册应返回同一个 event 对象，状态不丢。
            same = _register_cancel_event(run_key)
            self.assertIs(same, event)
            self.assertTrue(_trigger_cancel_for_run(run_key))
            self.assertTrue(event.is_set())
            self.assertTrue(_trigger_cancel_for_run(run_key))
        finally:
            _unregister_cancel_event(run_key)
        self.assertFalse(_trigger_cancel_for_run(run_key))

    def test_cancel_active_jobs_for_run_triggers_memory_event(self) -> None:
        from strategy_studio.application.tasks.cancellation import _register_cancel_event, _unregister_cancel_event

        run_key = "unit_test_cancel_jobs"
        event = _register_cancel_event(run_key)
        try:
            with patch(
                "strategy_studio.application.tasks.executor.cancel_market_data_ingestion_job",
                return_value={"changed": False},
            ), patch(
                "strategy_studio.application.tasks.executor.cancel_backtest",
                return_value={"changed": False},
            ), patch(
                "strategy_studio.application.tasks.executor.managed_session"
            ) as managed:
                session_obj = type("S", (), {})()
                session_obj.scalars = lambda *_args, **_kwargs: iter([])
                managed.return_value.__enter__.return_value = session_obj
                managed.return_value.__exit__.return_value = False
                from strategy_studio.application.tasks.executor import _cancel_active_jobs_for_run

                _cancel_active_jobs_for_run(run_key)
            self.assertTrue(event.is_set())
        finally:
            _unregister_cancel_event(run_key)

    def test_in_memory_sample_thread_returns_cancelled_when_event_set(self) -> None:
        """_run_in_memory_sample_thread 在入口检查 cancel_event；已 set 时直接返回 cancelled 占位。"""

        import threading

        from strategy_studio.application.tasks.memory_samples import _run_in_memory_sample_thread

        cancel_event = threading.Event()
        cancel_event.set()
        row = _run_in_memory_sample_thread(
            {"symbol": "SPY", "name": "SPY"},
            {"label": "2022", "start": "2022-01-01", "end": "2023-01-01"},
            {"SPY": {"frame": None, "series_id": 1}},
            {"SPY": []},
            interval="1d",
            signal_key="ema_cross_20_100",
            parameters={},
            entry_event_types=None,
            exit_event_types=None,
            execution_config=object(),
            cancel_event=cancel_event,
        )

        self.assertEqual(row["status"], "cancelled")
        self.assertEqual(row["symbol"], "SPY")
        self.assertEqual(row["window_label"], "2022")
        self.assertIn("用户取消", row["error_message"])
        self.assertIsNone(row["report_id"])


if __name__ == "__main__":
    unittest.main()
