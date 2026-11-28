from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from strategy_studio.application.tasks import executor, pool_backtest
from strategy_studio.cli.task_config import load_cli_task_plan


@pytest.fixture
def prepared_pool(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[2]
    task = load_cli_task_plan(root / "config/cli-symbol-pool-rolling-signal-backtest.example.yaml").tasks[0]
    task = replace(task, in_memory=False, download=False)
    specs = [SimpleNamespace(symbol="AAPL", name="Apple", category="测试池")]
    windows = [{"label": "2025", "start": "2025-01-01", "end": "2025-12-31"}]
    monkeypatch.setattr(pool_backtest, "_load_symbol_pool_specs", lambda task: specs)
    monkeypatch.setattr(pool_backtest, "_build_rolling_windows", lambda **kwargs: windows)
    paths = (tmp_path / "pool.html", tmp_path / "pool.json")
    for name in ["_resolve_pool_export_target", "_resolve_direct_pool_export_target"]:
        monkeypatch.setattr(pool_backtest, name, lambda task: paths)
    writer = Mock(return_value=({"html": str(paths[0])}, None))
    monkeypatch.setattr(pool_backtest, "_write_pool_report_bundle", writer)
    return task, writer


def test_direct_pool_download_receives_dispatcher_worker_limit(monkeypatch, prepared_pool):
    task, writer = prepared_pool
    task = replace(task, download=True)
    enqueue = Mock(return_value={"job_id": 7})
    download = Mock(return_value={"status": "succeeded"})
    monkeypatch.setattr(pool_backtest, "enqueue_market_data_sync", enqueue)
    monkeypatch.setattr(pool_backtest, "_execute_direct_market_data_task", download)
    monkeypatch.setattr(pool_backtest, "_bulk_load_pool_data", Mock(return_value=({}, {}, [])))
    monkeypatch.setattr(pool_backtest, "_run_in_memory_sample", Mock(return_value={"status": "succeeded"}))
    result = executor._execute_direct_task(
        task, run_key="pool-dependency-test", progress=Mock(), max_workers=3, compute_workers=2,
        skip_download_stage=False, force_derivative_recalculation=False, force_read_model_rebuild=False,
        progress_interval_seconds=15, derivative_memory_limit_mb=None, derivative_batch_symbols=None,
        resource_monitor=Mock(), cancel_event=None, monitor_interval_seconds=0.01,
    )
    assert result["status"] == "succeeded"
    assert result["samples_succeeded"] == 1
    download.assert_called_once()
    assert download.call_args.kwargs["max_workers"] == 3
    assert download.call_args.args[1] == enqueue.return_value
    assert writer.call_args.args[0]["runs"] == [{"status": "succeeded"}]


@pytest.mark.parametrize("benchmarks,expected", [
    (("dca_monthly",), ["dca_monthly"]),
    ((), []),
    (None, ["buy_hold", "dca_weekly", "dca_monthly"]),
])
def test_queued_pool_exports_resolved_benchmarks(monkeypatch, prepared_pool, benchmarks, expected):
    task, writer = prepared_pool
    task = replace(task, benchmarks=benchmarks)
    update = Mock()
    submit = Mock(return_value={"job_id": 7})
    monkeypatch.setattr(pool_backtest, "_update_pool_item", update)
    monkeypatch.setattr(pool_backtest, "submit_backtest", submit)
    monkeypatch.setattr(pool_backtest, "_wait_pool_backtest_jobs", Mock(return_value=[{"status": "succeeded"}]))
    pool_backtest._execute_symbol_pool_signal_backtest_item(
        5, task=task, run_key="pool-dependency-test", progress=Mock(), monitor_interval_seconds=0.01,
    )
    assert update.call_args.kwargs["status"] == "succeeded"
    assert writer.call_args.args[0]["benchmark_keys"] == expected
    assert submit.call_args.args[0].benchmarks == benchmarks
