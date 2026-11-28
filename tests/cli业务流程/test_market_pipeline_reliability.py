"""日常流水线的范围、失败、清理和取消契约；所有外部执行均隔离。"""
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import ExitStack, nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import multiprocessing
import time

import pytest

from strategy_studio.application.tasks import market_job_lifecycle as lifecycle
from strategy_studio.application.tasks.market_pipeline import _execute_direct_market_signal_pipeline_task
from strategy_studio.application.tasks.models import MarketSignalPipelineTaskConfig
from strategy_studio.core.runtime_config import RuntimeConfig
from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.runtime import market_download as download
from strategy_studio.application.tasks import executor
from strategy_studio.application.tasks import market_download as application_download
from strategy_studio.application.tasks.models import CliExecutionConfig, CliTaskPlan


@pytest.mark.parametrize("interval,expected", [("all", ("1d", "15m")), ("1d", ("1d",)), ("15m", ("15m",))])
def test_task_interval_resolves_once_for_download_and_derivatives(interval, expected):
    task = MarketSignalPipelineTaskConfig(kind="market_signal_pipeline", name="日常", symbol_pool="all",
                                          market=None, interval=interval, signal_keys=("ema_cross_20_100",))
    runtime = MarketDataRuntimeConfig(download_intervals=("1d", "15m"), period_by_interval=(("1d", ""), ("15m", "60d")),
                                      indicator_keys=("ema",), signal_keys=("ema_cross_20_100_filtered",))
    spec = SymbolSpec("AAA", "AAA", "test", "test", "all", "all")
    prefix = "strategy_studio.application.tasks.market_pipeline."
    replacements = {
        "load_market_data_runtime_config": runtime, "ensure_fixed_symbol_pools": None,
        "managed_session": nullcontext(), "ensure_derivative_storage_ready": None,
        "_resolve_yahoo_targets": [spec], "_count_market_delisted_symbols": 0,
        "_group_specs_by_source_pool": [("all", "all", [spec])],
        "_resolve_derivative_runtime_limits": (1, 25, 256),
        "enqueue_market_data_sync": {"status": "succeeded"},
        "_execute_direct_market_data_task": {"status": "succeeded"},
        "_run_pool_derivative_batch": {"status": "succeeded", "symbols_derivative_failed": 0},
    }
    with ExitStack() as stack:
        mocks = {name: stack.enter_context(patch(prefix+name, return_value=value)) for name, value in replacements.items()}
        result = _execute_direct_market_signal_pipeline_task(task, progress=MagicMock(), download_workers=1,
                                                             compute_workers=1, run_key="owned-run")
    assert result["status"] == "succeeded"
    assert tuple(call.kwargs["interval"] for call in mocks["enqueue_market_data_sync"].call_args_list) == expected
    for call in mocks["enqueue_market_data_sync"].call_args_list:
        assert call.kwargs["resolved_targets"] == (spec,)
        assert call.kwargs["task_run_key"] == "owned-run"
    derived = mocks["_run_pool_derivative_batch"].call_args.kwargs["runtime_config"]
    assert derived.download_intervals == expected
    assert derived.signal_keys == task.signal_keys
    mocks["_resolve_yahoo_targets"].assert_called_once()


def test_missing_parent_record_is_failed():
    session = MagicMock()
    session.get.return_value = None
    with patch.object(lifecycle, "managed_session", return_value=nullcontext(session)):
        result = lifecycle._snapshot_market_data_job(123)
    assert result["status"] == "failed"
    assert "123" in result["error_message"]


@pytest.mark.parametrize("found", [[], [SimpleNamespace(id=2, status="succeeded")]])
def test_missing_child_record_cannot_be_hidden_by_remaining_success(found):
    session = MagicMock()
    session.scalars.return_value = found
    result = lifecycle._snapshot_market_data_children(session, SimpleNamespace(id=1), [2, 3])
    assert result["status"] == "failed"
    assert result["summary"]["child_jobs_missing"] == 2-len(found)


@pytest.mark.parametrize("via,owner,status", [
    ("api", "run", "succeeded"), ("cli-direct", "someone-else", "succeeded"),
    ("cli-direct", "run", "running"), ("cli-direct", "run", "queued"),
    ("cli-direct", "run", "cancel_requested"),
])
def test_cleanup_preserves_unowned_or_unfinished_records(via, owner, status):
    session = MagicMock()
    session.scalars.return_value = [SimpleNamespace(id=1, requested_via=via, options_json={"task_run_key": owner}, status=status)]
    with (patch.object(lifecycle, "managed_session", return_value=nullcontext(session)),
          patch.object(lifecycle, "_collect_transient_ingestion_job_ids", return_value=[1])):
        lifecycle._delete_market_data_job_tree(1, run_key="run")
    session.query.assert_not_called()
    session.commit.assert_not_called()


def test_cleanup_deletes_only_completed_owned_tree():
    session = MagicMock()
    session.scalars.return_value = [SimpleNamespace(id=i, requested_via="cli-direct", options_json={"task_run_key": "run"}, status="succeeded") for i in (1, 2)]
    with (patch.object(lifecycle, "managed_session", return_value=nullcontext(session)),
          patch.object(lifecycle, "_collect_transient_ingestion_job_ids", return_value=[1, 2])):
        lifecycle._delete_market_data_job_tree(1, run_key="run")
    assert session.query.return_value.filter.return_value.delete.call_count == 2
    session.commit.assert_called_once()


def fake_host(future):
    child_cancel = Event()
    queue = MagicMock()
    context = SimpleNamespace(Event=lambda: child_cancel, Queue=lambda: queue)
    pool = MagicMock()
    pool.submit.return_value = future
    return child_cancel, queue, context, pool


@pytest.mark.parametrize("failure", ["cancel", "process"])
def test_download_signals_cancellation_before_shutdown(failure):
    future = Future()
    if failure == "process":
        future.set_exception(ValueError("worker crashed"))
    parent_cancel = Event()
    child_cancel, queue, context, pool = fake_host(future)

    def wait(*args, **kwargs):
        if failure == "cancel":
            parent_cancel.set()
            return set(), {future}
        return {future}, set()

    def shutdown(*args, **kwargs):
        assert parent_cancel.is_set()
        assert child_cancel.is_set()

    with (patch.object(download.multiprocessing, "get_context", return_value=context),
          patch.object(download, "start_log_listener", return_value=MagicMock()),
          patch.object(download, "ProcessPoolExecutor", return_value=pool),
          patch.object(download, "wait", side_effect=wait),
          patch.object(download, "_shutdown_cancelled_pool", side_effect=shutdown) as stop,
          pytest.raises(InterruptedError if failure == "cancel" else download.DownloadProcessError) as error):
        download.run_market_downloads(child_ids=[11], runtime_config=RuntimeConfig(), max_workers=1,
                                      on_poll=lambda: None, poll_interval_seconds=0.01, cancel_event=parent_cancel)
    stop.assert_called_once()
    pool.shutdown.assert_not_called()  # 统一取消宿主负责关闭，finally 不重复等候。
    queue.cancel_join_thread.assert_called_once()
    if failure == "process":
        assert isinstance(error.value.__cause__, ValueError)


def test_cancelled_pool_uses_bounded_grace_and_kills_stuck_children():
    process = MagicMock()
    process.is_alive.side_effect = [True, True, False]
    pool = MagicMock()
    pool._processes = {1: process}
    pool._executor_manager_thread.is_alive.return_value = False
    future = MagicMock()
    with patch.object(download, "wait") as wait, patch.object(download.time, "monotonic", return_value=100):
        download._shutdown_cancelled_pool(pool, [future], grace_seconds=0.1)
    wait.assert_called_once_with([future], timeout=0.1)
    future.cancel.assert_called_once()
    process.terminate.assert_called_once()
    process.kill.assert_called_once()
    assert all(call.kwargs["timeout"] <= 2 for call in process.join.call_args_list)
    assert [call.kwargs["wait"] for call in pool.shutdown.call_args_list] == [False]
    pool._executor_manager_thread.join.assert_called_once_with(timeout=2.0)


@pytest.mark.parametrize("stuck", ["child", "manager"])
def test_shutdown_reports_resources_that_failed_to_exit(stuck):
    pool = MagicMock()
    process = MagicMock()
    process.pid = 123
    process.is_alive.return_value = stuck == "child"
    pool._processes = {123: process}
    pool._executor_manager_thread.is_alive.return_value = stuck == "manager"
    with pytest.raises(RuntimeError, match="子进程未能停止" if stuck == "child" else "管理线程未在关闭窗口内退出"):
        download._shutdown_cancelled_pool(pool, [], grace_seconds=0)
    pool.shutdown.assert_called_once_with(wait=False, cancel_futures=True)


def test_cancellation_before_start_never_spawns_a_worker():
    cancelled = Event()
    cancelled.set()
    _, queue, context, pool = fake_host(Future())
    with (patch.object(download.multiprocessing, "get_context", return_value=context),
          patch.object(download, "start_log_listener", return_value=MagicMock()),
          patch.object(download, "ProcessPoolExecutor", return_value=pool) as executor,
          pytest.raises(InterruptedError)):
        download.run_market_downloads(child_ids=[11], runtime_config=RuntimeConfig(), max_workers=1,
                                      on_poll=lambda: None, poll_interval_seconds=0.01, cancel_event=cancelled)
    executor.assert_not_called()
    queue.close.assert_called_once()


@pytest.mark.parametrize("queued", [False, True])
def test_same_config_started_in_same_second_has_unique_run_identity(tmp_path, queued):
    source = tmp_path / "task.yaml"
    source.write_text("version: 1\n", encoding="utf-8")
    plan = CliTaskPlan(version=1, source_path=source, execution=CliExecutionConfig(), market_data_runtime={}, tasks=())
    session = MagicMock()
    def create(session, **kwargs):
        return SimpleNamespace(id=1, run_key=kwargs["run_key"])
    with (patch.object(executor.time, "time", return_value=1700000000),
          patch.object(executor, "RuntimeResourceMonitor", return_value=MagicMock()),
          patch.object(executor, "managed_session", return_value=nullcontext(session)),
          patch.object(executor, "create_task_run", side_effect=create)):
        if queued:
            keys = [executor._create_task_run_snapshot(plan)[1] for _ in range(2)]
        else:
            keys = [executor.execute_task_plan_direct(plan, progress=MagicMock())["run_key"] for _ in range(2)]
    assert keys[0] != keys[1]
    assert all(key.startswith("cli-1700000000-") for key in keys)


def test_single_download_checks_cancellation_at_progress_boundary():
    cancel = Event()
    def execute(**kwargs):
        cancel.set()
        kwargs["on_progress"]("AAA", 0, 1, {"phase": "download"})
        pytest.fail("收到取消后不应继续单任务执行")
    with (patch.object(application_download, "execute_next_market_data_job", side_effect=execute),
          patch.object(application_download, "_delete_market_data_job_tree"),
          pytest.raises(InterruptedError)):
        application_download._execute_direct_market_data_task(
            "single", {"ingestion_job_id": 1, "status": "waiting"}, progress=MagicMock(),
            max_workers=1, run_key="run", cancel_event=cancel,
        )


def test_log_listener_start_failure_closes_allocated_queue():
    _, queue, context, pool = fake_host(Future())
    with (patch.object(download.multiprocessing, "get_context", return_value=context),
          patch.object(download, "start_log_listener", side_effect=RuntimeError("thread unavailable")),
          patch.object(download, "ProcessPoolExecutor", return_value=pool) as executor,
          pytest.raises(RuntimeError, match="thread unavailable")):
        download.run_market_downloads(child_ids=[11], runtime_config=RuntimeConfig(), max_workers=1,
                                      on_poll=lambda: None, poll_interval_seconds=0.01, cancel_event=None)
    executor.assert_not_called()
    queue.close.assert_called_once()


def test_yahoo_progress_preserves_worker_cancellation(monkeypatch):
    from strategy_studio.domains.market_data.execution_context import _emit_yahoo_sync_progress
    child_cancel = Event()
    child_cancel.set()
    monkeypatch.setattr(download, "_child_cancel_event", child_cancel)
    with pytest.raises(InterruptedError):
        _emit_yahoo_sync_progress(download._check_child_cancellation, "AAA", 0, 1,
                                 phase="download", stage_message="downloading")


def test_real_spawn_sleeping_worker_and_manager_stop_within_shutdown_window():
    # stdlib sleep 是唯一 worker；此测试不会启动业务代码或连接数据库。
    pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    future = pool.submit(time.sleep, 30)
    manager = pool._executor_manager_thread
    processes = tuple(pool._processes.values())
    try:
        started = time.monotonic()
        download._shutdown_cancelled_pool(pool, [future], grace_seconds=0.05)
        assert time.monotonic() - started < 8
        assert manager is not None and not manager.is_alive()
        assert processes and all(not process.is_alive() for process in processes)
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
        pool.shutdown(wait=False, cancel_futures=True)
        if manager is not None:
            manager.join(timeout=2)
