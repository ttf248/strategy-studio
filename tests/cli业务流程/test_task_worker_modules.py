from concurrent.futures import ProcessPoolExecutor
import multiprocessing

from strategy_studio.application.tasks import cancellation, executor, pool_backtest
from strategy_studio.application.tasks.memory_samples import _run_in_memory_sample


def test_spawn_imports_sample_worker_without_opening_a_database():
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        result = pool.submit(
            _run_in_memory_sample,
            {"symbol": "MISSING", "name": "缺失行情"},
            {"label": "test", "start": "2020-01-01", "end": "2021-01-01"},
            {},
            {},
            interval="1d",
            signal_key="ema_cross_20_100",
            parameters={},
            entry_event_types=[],
            exit_event_types=[],
            execution_config=None,
        ).result(timeout=30)
    assert result["status"] == "failed"
    assert result["symbol"] == "MISSING"
    assert result["report_id"] is None


def test_dispatch_and_pool_share_the_same_cancellation_registry():
    key = "module-ownership-test"
    event = executor._register_cancel_event(key)
    try:
        assert pool_backtest._register_cancel_event(key) is event
        assert cancellation._trigger_cancel_for_run(key)
        assert event.is_set()
        assert executor._register_cancel_event(key) is event
    finally:
        executor._unregister_cancel_event(key)
    assert not cancellation._trigger_cancel_for_run(key)
