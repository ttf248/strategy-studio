from strategy_studio.domains.market_data import execution_context, pipeline, sync, yahoo_sync
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from strategy_studio.persistence.repositories.job_leases import LeaseLostError
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig


def test_nested_worker_context_is_shared_and_restored():
    active = execution_context._ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID
    parent = execution_context._OUTER_PARENT_JOB_ID
    assert sync._ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID is active
    assert pipeline._ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID is active
    assert sync._OUTER_PARENT_JOB_ID is parent
    assert pipeline._OUTER_PARENT_JOB_ID is parent
    assert yahoo_sync._OUTER_PARENT_JOB_ID is parent
    outer = active.set(101)
    parent_token = parent.set(100)
    try:
        nested = active.set(102)
        try:
            assert execution_context._current_enqueued_market_data_job_id() == 102
            assert yahoo_sync._OUTER_PARENT_JOB_ID.get() == 100
        finally:
            active.reset(nested)
        assert execution_context._current_enqueued_market_data_job_id() == 101
    finally:
        parent.reset(parent_token)
        active.reset(outer)
    assert execution_context._current_enqueued_market_data_job_id() is None
    assert parent.get() is None


@pytest.mark.parametrize("error", [InterruptedError("cancelled"), LeaseLostError("expired")])
def test_progress_callback_does_not_swallow_cancellation_or_lost_lease(error):
    callback = Mock(side_effect=error)
    with pytest.raises(type(error)):
        execution_context._emit_yahoo_sync_progress(callback, "SPY", 1, 2, phase="download", stage_message="working")


@pytest.mark.parametrize("lost_during_finalize", [False, True])
def test_download_cancellation_marks_cancelled_and_propagates(monkeypatch, lost_during_finalize):
    job = SimpleNamespace(id=7, parent_job_id=None, status="waiting", started_at=None,
        job_type="yahoo_request", workflow_type="single", requested_via="cli-direct",
        target_scope_json={"symbol": "SPY"}, options_json={}, summary_json={})
    session = Mock()
    session.get.return_value = job
    @contextmanager
    def managed():
        yield session
    monkeypatch.setattr(sync, "managed_session", managed)
    monkeypatch.setattr(sync, "sync_market_data", Mock(side_effect=InterruptedError("user cancelled")))
    finished = Mock(side_effect=LeaseLostError("reassigned") if lost_during_finalize else None)
    failed = Mock()
    monkeypatch.setattr(sync, "_finalize_enqueued_market_data_job_success", finished)
    monkeypatch.setattr(sync, "_finalize_enqueued_market_data_job_failure", failed)
    with pytest.raises(LeaseLostError if lost_during_finalize else InterruptedError):
        sync.execute_next_market_data_job(preferred_job_id=7, worker_name="cli-direct")
    finished.assert_called_once_with(7, {"status": "cancelled", "error_message": "user cancelled"}, worker_name="cli-direct")
    failed.assert_not_called()
    assert execution_context._current_enqueued_market_data_job_id() is None


@pytest.fixture
def multi_interval_pipeline(monkeypatch):
    job = SimpleNamespace(id=10, status="running", targets_completed=0, rows_inserted=0,
        rows_updated=0, error_count=0, error_message="", summary_json={})
    records = {job.id: job}
    session = Mock()
    session.get.side_effect = lambda _model, record_id: records[record_id]
    monkeypatch.setattr(pipeline, "managed_session", lambda: nullcontext(session))
    monkeypatch.setattr(pipeline, "ensure_data_provider", Mock(return_value=SimpleNamespace(provider_key="yahoo")))
    monkeypatch.setattr(pipeline, "_resolve_yahoo_targets", Mock(return_value=[SimpleNamespace(symbol="SPY", name="SPY")]))
    monkeypatch.setattr(pipeline, "resolve_yahoo_proxy", Mock(return_value=SimpleNamespace(proxy=None, source="none")))
    monkeypatch.setattr(pipeline, "create_data_ingestion_job", Mock(return_value=job))
    monkeypatch.setattr(pipeline, "_is_current_enqueued_market_data_job_cancel_requested", lambda: False)

    def create_item(*_args, **_kwargs):
        item = SimpleNamespace(id=10 + len(records), status="queued", details_json={})
        records[item.id] = item
        return item

    monkeypatch.setattr(pipeline, "create_data_ingestion_job_item", create_item)
    progress = Mock()
    watermark = Mock()
    download = Mock(return_value={"status": "completed", "symbols_count": 1})
    monkeypatch.setattr(pipeline, "_update_active_pipeline_parent_progress", progress)
    monkeypatch.setattr(pipeline, "_mark_pipeline_symbol_processed", watermark)
    monkeypatch.setattr(pipeline, "_sync_yahoo_market_data", download)
    runtime = MarketDataRuntimeConfig(download_intervals=("1d", "15m"),
        period_by_interval=(("1d", ""), ("15m", "60d")), indicator_keys=("ema",), signal_keys=())

    def run(callback=None):
        return pipeline._run_yahoo_pipeline_workflow(symbol="SPY", symbol_set=None, market=None,
            interval="all", proxy=None, limit=1, force=True, runtime_config=runtime,
            skip_derivative_calculation=True, on_progress=callback)

    return SimpleNamespace(run=run, session=session, job=job, records=records,
        progress=progress, watermark=watermark, download=download)


@pytest.mark.parametrize("error_type", [InterruptedError, LeaseLostError])
@pytest.mark.parametrize("source", ["callback", "progress_write", "download"])
def test_multi_interval_pipeline_stops_without_marking_failure(multi_interval_pipeline, error_type, source):
    case = multi_interval_pipeline
    error = error_type("stop this execution")
    callback = Mock(side_effect=error) if source == "callback" else Mock()

    def download(**kwargs):
        if source == "download":
            raise error
        kwargs["on_progress"]("SPY", 0, 1, {"phase": "download"})
        return {"status": "completed", "symbols_count": 1}

    case.download.side_effect = download
    if source == "progress_write":
        case.progress.side_effect = [None, error]
    with pytest.raises(error_type) as captured:
        case.run(callback)
    assert captured.value is error
    case.download.assert_called_once()
    case.watermark.assert_not_called()
    case.session.rollback.assert_not_called()
    assert case.session.commit.call_count == 1  # 仅保存初始任务，不覆盖终态。
    assert case.job.targets_completed == 0
    assert all(item.status == "queued" for key, item in case.records.items() if key != case.job.id)


@pytest.mark.parametrize("source", ["callback", "download"])
def test_multi_interval_pipeline_keeps_regular_error_tolerance(multi_interval_pipeline, source):
    case = multi_interval_pipeline

    def download(**kwargs):
        if source == "download" and case.download.call_count == 1:
            raise ValueError("ordinary download failure")
        kwargs["on_progress"]("SPY", 0, 1, {"phase": "download"})
        return {"status": "completed", "symbols_count": 1}

    case.download.side_effect = download
    result = case.run(Mock(side_effect=ValueError("display unavailable")))
    assert case.download.call_count == 2
    assert result["status"] == ("failed" if source == "download" else "succeeded")
    assert case.job.targets_completed == 2


@pytest.mark.parametrize("error_type", [InterruptedError, LeaseLostError, ValueError])
def test_watermark_skipped_derivatives_stop_only_for_execution_interruptions(monkeypatch, error_type):
    calculate = Mock(side_effect=[error_type("first symbol failed"), {"status": "succeeded"}])
    monkeypatch.setattr(pipeline, "recalculate_all_derivatives_for_symbol", calculate)
    specs = [SimpleNamespace(symbol="SPY"), SimpleNamespace(symbol="AAPL")]
    if error_type is ValueError:
        result = pipeline._recalculate_watermark_skipped_derivatives(specs=specs, interval="1d")
        assert result["symbols_derivative_failed"] == 1
        assert result["symbols_recalculated"] == 1
        assert calculate.call_count == 2
    else:
        with pytest.raises(error_type):
            pipeline._recalculate_watermark_skipped_derivatives(specs=specs, interval="1d")
        calculate.assert_called_once()
