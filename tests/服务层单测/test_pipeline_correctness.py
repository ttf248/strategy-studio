from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch
from strategy_studio.application.tasks.market_pipeline import _execute_direct_market_signal_pipeline_task
from strategy_studio.application.tasks.market_download import _execute_direct_market_data_task, _MarketDataChildrenFailed
from strategy_studio.application.tasks.models import MarketSignalPipelineTaskConfig


def runtime():
    return MarketDataRuntimeConfig(
        download_intervals=("1d",), period_by_interval=(("1d", ""),),
        indicator_keys=("ema",), signal_keys=("ema_cross_20_100",), source_path="test.yaml",
    )


def test_force_read_model_rebuild_reaches_fresh_series():
    prefix = "strategy_studio.domains.market_data.derivative_batches."
    with (
        patch(prefix + "managed_session", return_value=nullcontext()),
        patch(prefix + "_load_pool_derivative_series_metadata", return_value=({"AAA": [SimpleNamespace(id=1, interval="1d")]}, {})),
        patch(prefix + "list_fresh_derivative_series_ids", return_value={1}),
        patch(prefix + "_run_pool_derivative_chunk", return_value={"symbols_derivatives_recalculated": 1}) as chunk,
    ):
        result = _run_pool_derivative_batch(symbols=["AAA"], pool_key="test", pool_name="test", runtime_config=runtime(), force_read_model_rebuild=True)
    chunk.assert_called_once()
    assert result["symbols_derivatives_skipped_fresh"] == 0


@pytest.mark.parametrize("status", ["failed", "partially_failed", "cancelled"])
def test_download_failure_cannot_be_masked_by_successful_derivatives(status):
    prefix = "strategy_studio.application.tasks.market_pipeline."
    progress = SimpleNamespace(print=lambda *args: None)
    spec = SimpleNamespace(symbol="AAA", pool_key="test", pool_name="test")
    task = MarketSignalPipelineTaskConfig(kind="market_signal_pipeline", name="test", symbol_pool="test", market=None, signal_keys=("ema_cross_20_100",))
    with (
        patch(prefix + "ensure_fixed_symbol_pools"),
        patch(prefix + "load_market_data_runtime_config", return_value=runtime()),
        patch(prefix + "managed_session", return_value=nullcontext()),
        patch(prefix + "ensure_derivative_storage_ready"),
        patch(prefix + "_resolve_yahoo_targets", return_value=[spec]),
        patch(prefix + "_count_market_delisted_symbols", return_value=0),
        patch(prefix + "_group_specs_by_source_pool", return_value=[("test", "test", [spec])]),
        patch(prefix + "enqueue_market_data_sync", return_value={"symbols_download_required": 1}),
        patch(prefix + "_execute_direct_market_data_task", return_value={"status": status, "error_message": "Yahoo unavailable", "summary": {"symbols_failed": 1}}),
        patch(prefix + "_run_pool_derivative_batch", return_value={"status": "succeeded", "symbols_derivative_failed": 0}) as derive,
    ):
        result = _execute_direct_market_signal_pipeline_task(task, progress=progress, download_workers=1, compute_workers=1)
    assert result["status"] != "succeeded"
    assert "Yahoo unavailable" in result["error_message"]
    assert result["symbols_download_failed"] == 1
    derive.assert_called_once()


@pytest.mark.parametrize("snapshot_status,should_raise", [("failed", False), ("running", True)])
def test_download_children_failure_preserves_summary_but_unfinished_jobs_raise(snapshot_status, should_raise):
    prefix = "strategy_studio.application.tasks.market_download."
    with (
        patch(prefix + "_execute_direct_market_data_children_in_process_pool", side_effect=_MarketDataChildrenFailed("download failed")),
        patch(prefix + "_snapshot_market_data_job", return_value={"status": snapshot_status, "error_message": "download failed"}),
        patch(prefix + "_delete_market_data_job_tree") as cleanup,
    ):
        call = lambda: _execute_direct_market_data_task(
            "test", {"ingestion_job_id": 1, "child_ingestion_job_ids": [2], "skip_derivative_calculation": True},
            progress=SimpleNamespace(print=lambda *args: None), max_workers=1,
        )
        if should_raise:
            with pytest.raises(RuntimeError, match="download failed"):
                call()
        else:
            assert call()["status"] == "failed"
    cleanup.assert_called_once_with(1, run_key=None)


def test_download_process_crash_is_not_swallowed_as_business_failure():
    prefix = "strategy_studio.application.tasks.market_download."
    with (
        patch(prefix + "_execute_direct_market_data_children_in_process_pool", side_effect=RuntimeError("process crashed")),
        patch(prefix + "_snapshot_market_data_job", return_value={"status":"failed"}),
        patch(prefix + "_delete_market_data_job_tree"),
        pytest.raises(RuntimeError, match="process crashed"),
    ):
        _execute_direct_market_data_task(
            "test", {"ingestion_job_id":1,"child_ingestion_job_ids":[2],"skip_derivative_calculation":True},
            progress=SimpleNamespace(print=lambda *args: None), max_workers=1,
        )


def test_incremental_state_point_replaces_previous_latest_in_database():
    from datetime import datetime
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from strategy_studio.persistence.models import MarketDataSignalPoint, MarketDataSignalEvent, MarketDataSignalSegment
    from strategy_studio.persistence.repositories.signals import upsert_signal_payload

    engine = create_engine("sqlite://")
    for model in (MarketDataSignalPoint, MarketDataSignalEvent, MarketDataSignalSegment):
        model.__table__.create(engine)
    with Session(engine) as session, patch("strategy_studio.persistence.repositories.signals.rewind_exhausted_integer_sequence"):
        for day in (1, 2, 3):
            bar_time = f"2026-01-0{day}"
            upsert_signal_payload(
                session, series=SimpleNamespace(id=1), signal_key="ema_cross_20_100", parameters={},
                payload={"series": [{"field":"ema20", "points":[{"bar_time":bar_time,"value":10}]}],
                         "latest_state":{"bar_time":bar_time,"state":"bullish","label":"多"}},
                start=datetime(2026,1,day),
            )
            points = list(session.scalars(select(MarketDataSignalPoint).execution_options(populate_existing=True)))
            assert len(points) == 1
            assert points[0].bar_time == datetime(2026,1,day)
    engine.dispose()


@pytest.mark.parametrize("factor", [0.5, 0.98])
def test_corporate_action_does_not_adjust_downloaded_overlap_twice(factor):
    from datetime import datetime
    import pandas as pd
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from strategy_studio.domains.market_data.yahoo_sync import _repair_yahoo_adj_close_history
    from strategy_studio.persistence.models import MarketDataSeries

    engine=create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE market_data_bars(series_id INTEGER,bar_time DATETIME,adj_close FLOAT,ingested_at DATETIME)"))
        connection.execute(text("CREATE TABLE market_data_series(id INTEGER PRIMARY KEY, content_revision INTEGER, content_dirty_from DATETIME, content_change_kind TEXT, first_bar_time DATETIME, last_bar_time DATETIME)"))
        connection.execute(text("INSERT INTO market_data_series VALUES (1,1,NULL,'clean','2026-01-01','2026-01-03')"))
        # 日 1 在窗口外，日 2/3 已保存 Yahoo 返回的新复权价。
        connection.execute(text("INSERT INTO market_data_bars VALUES (1,'2026-01-01 00:00:00.000000',100,NULL), (1,'2026-01-02 00:00:00.000000',:p,NULL), (1,'2026-01-03 00:00:00.000000',:p,NULL)"), {"p":100*factor})
    series=MarketDataSeries(id=1,content_revision=1,content_dirty_from=None,content_change_kind="clean")
    with Session(engine) as session:
        changed=_repair_yahoo_adj_close_history(
            session,series=series,
            bars=pd.DataFrame({"Date":[datetime(2026,1,2),datetime(2026,1,3)],"AdjClose":[100*factor,100*factor]}),
            last_local_bar_time=datetime(2026,1,3),previous_anchor_adj_close=100,
        )
        assert changed == 1
        assert list(session.scalars(text("SELECT adj_close FROM market_data_bars ORDER BY bar_time"))) == [100*factor]*3
        assert series.content_dirty_from == datetime(2026,1,1)
    engine.dispose()


def test_prechecked_fresh_interval_loads_metadata_without_bars_or_incremental_plan():
    from strategy_studio.domains.market_data.derivative_batches import _load_pool_derivative_frames
    series=SimpleNamespace(id=1,interval="1d")
    session=MagicMock()
    session.execute.return_value.all.return_value=[(series,"AAA")]
    loaded, missing=_load_pool_derivative_frames(session,symbols=["AAA"],interval="1d",runtime_config=runtime(),skip_series_ids={1})
    assert not missing
    assert loaded[0][:2] == ("AAA",series)
    assert loaded[0][2].empty
    session.execute.assert_called_once()


def test_cancelled_freshness_plan_does_not_touch_database():
    import threading
    cancel=threading.Event()
    cancel.set()
    with patch("strategy_studio.domains.market_data.derivative_batches.managed_session") as session:
        with pytest.raises(KeyboardInterrupt,match="用户取消"):
            _run_pool_derivative_batch(symbols=["AAA"],pool_key="test",pool_name="test",runtime_config=runtime(),cancel_event=cancel)
    session.assert_not_called()
