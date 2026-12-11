from types import SimpleNamespace
from unittest.mock import patch

import pytest

from strategy_studio.application.tasks.executor import validate_plan_against_modules
from strategy_studio.modules import resolve_module_graph
from strategy_studio.runtime.platform import PlatformRuntime, RuntimeOptions
from strategy_studio.runtime.warmup import prewarm_runtime_caches


@pytest.mark.parametrize(("profile", "queues", "dca"), [
    ("ops-only", (), False), ("report-viewer", (), False),
    ("dca-only", (), True), ("signal-research", ("market_data",), False),
])
def test_only_configured_workers_start(profile, queues, dca):
    graph = resolve_module_graph(cli_profile=profile)
    with (
        patch("strategy_studio.runtime.platform.WorkPool") as work_pool,
        patch("strategy_studio.runtime.platform.prewarm_runtime_caches") as warmup,
        patch("strategy_studio.application.tasks.dca_pool_worker.PoolWorker") as pool_worker,
    ):
        runtime = PlatformRuntime(RuntimeOptions(module_graph=graph))
        runtime.start()
        runtime.stop()
    assert work_pool.called == bool(queues)
    if queues:
        assert work_pool.call_args.kwargs["enabled_queues"] == queues
    assert pool_worker.return_value.start.called == dca
    warmup.assert_called_once_with(graph)


def test_prewarm_only_imports_enabled_tasks():
    graph = resolve_module_graph(cli_profile="report-viewer")
    with patch("strategy_studio.runtime.warmup.import_module") as importer:
        prewarm_runtime_caches(graph)
    importer.assert_called_once_with("strategy_studio.domains.reports.queries")
    importer.return_value.fetch_report_library_summary.assert_called_once_with()


def test_cli_module_gate_reports_the_blocked_task():
    graph = resolve_module_graph(cli_modules="market_data,symbols")
    plan = SimpleNamespace(tasks=[SimpleNamespace(kind="symbol_pool_update"), SimpleNamespace(kind="signal_backtest")])
    with pytest.raises(ValueError, match=r"任务 2 \(signal_backtest\).*signals.*backtests"):
        validate_plan_against_modules(plan, graph)
