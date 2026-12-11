"""来源版本必须约束整笔派生事务，冲突不能被标成成功。"""
from datetime import datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from strategy_studio.domains.market_data.derivatives import (
    DerivativeSourceConflict, lock_derivative_sources,
    persist_calculated_derivatives_for_series, recalculate_all_derivatives_for_series,
    recalculate_all_derivatives_for_series_id,
)
from strategy_studio.domains.market_data.derivative_batches import _persist_pool_derivative_bucket
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.persistence.models import MarketDataSeries
from strategy_studio.persistence.repositories.market_data import lock_series_for_raw_write
from strategy_studio.persistence.repositories.market_data_versions import lock_market_data_sources


def runtime():
    return MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),),
                                   indicator_keys=("ema",), signal_keys=("ema_cross_20_100",))


@pytest.fixture
def source_db():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE market_data_series (id INTEGER PRIMARY KEY, content_revision INTEGER, content_dirty_from DATETIME, content_change_kind TEXT, first_bar_time DATETIME, last_bar_time DATETIME)"))
        connection.execute(text("INSERT INTO market_data_series VALUES (1, 4, '2026-01-01', 'correction', '2026-01-01', '2026-01-10'), (2, 7, NULL, 'clean', NULL, NULL)"))
    yield engine
    engine.dispose()


def test_source_lock_orders_ids_and_reads_columns_without_identity_map():
    session = MagicMock()
    session.execute.return_value = []
    lock_market_data_sources(session, [9, 2, 9])
    statement = session.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "ORDER BY market_data_series.id FOR UPDATE" in sql
    assert statement.compile().params["id_1"] == [2, 9]


@pytest.mark.parametrize("revision", [3, 5])
def test_stale_or_future_payload_rejected_before_any_mutation(source_db, revision):
    statements = []
    event.listen(source_db, "before_cursor_execute", lambda *args: statements.append(args[2]))
    with Session(source_db) as session, pytest.raises(DerivativeSourceConflict):
        persist_calculated_derivatives_for_series(
            session, series=SimpleNamespace(id=1, interval="1d"), calculation_payload={},
            freshness_summary={"series_id": 1, "source_revision": revision},
        )
    assert statements and all(statement.startswith("SELECT") for statement in statements)


def test_guard_requires_existing_series_and_current_transaction(source_db):
    with Session(source_db) as session:
        with pytest.raises(DerivativeSourceConflict):
            lock_derivative_sources(session, {99: 1})
        guard = lock_derivative_sources(session, {1: 4, 2: 7})
        session.commit()
        with pytest.raises(ValueError, match="当前事务"):
            persist_calculated_derivatives_for_series(
                session, series=SimpleNamespace(id=1, interval="1d"), calculation_payload={},
                freshness_summary={"series_id": 1, "source_revision": 4}, source_guard=guard,
            )


def test_raw_lock_refreshes_stale_revision_without_resetting_same_transaction_changes(source_db):
    series = MarketDataSeries(id=1, content_revision=1, content_dirty_from=None, content_change_kind="clean")
    with Session(source_db) as session:
        lock_series_for_raw_write(session, series)
        assert series.content_revision == 4
        assert series.content_dirty_from == datetime(2026, 1, 1)
        series.content_revision = 5
        lock_series_for_raw_write(session, series)
        assert series.content_revision == 5
        session.rollback()
        lock_series_for_raw_write(session, series)
        assert series.content_revision == 4


@pytest.mark.parametrize("expected", [None, 3])
def test_memory_frame_cannot_borrow_a_newer_series_revision(expected):
    with patch("strategy_studio.domains.market_data.derivatives._ensure_derivative_storage_ready"):
        with pytest.raises((ValueError, DerivativeSourceConflict)):
            recalculate_all_derivatives_for_series(
                MagicMock(), series=SimpleNamespace(id=1, content_revision=4),
                market_data_frame=pd.DataFrame(), expected_source_revision=expected, runtime_config=runtime(),
            )


def test_single_series_retry_reloads_database_and_drops_stale_memory_frame():
    sessions = [MagicMock(), MagicMock()]
    for session in sessions:
        session.__enter__.return_value = session
        session.get.return_value = SimpleNamespace(id=1, content_revision=4)
    with (
        patch("strategy_studio.domains.market_data.derivatives.open_session", side_effect=sessions),
        patch("strategy_studio.domains.market_data.derivatives.recalculate_all_derivatives_for_series",
              side_effect=[DerivativeSourceConflict("changed"), {"status": "succeeded"}]) as calculate,
    ):
        result = recalculate_all_derivatives_for_series_id(
            1, market_data_frame=pd.DataFrame({"Close": [1]}), expected_source_revision=3,
        )
    assert result["status"] == "succeeded"
    sessions[0].rollback.assert_called_once()
    sessions[0].commit.assert_not_called()
    sessions[1].commit.assert_called_once()
    assert calculate.call_args_list[1].kwargs["market_data_frame"] is None
    assert calculate.call_args_list[1].kwargs["expected_source_revision"] is None


@pytest.mark.parametrize("second_failure", [False, True])
def test_bucket_conflict_reloads_all_members_once(second_failure):
    prefix = "strategy_studio.domains.market_data.derivative_batches."
    old = {"AAA": {}, "BBB": {}}
    new = {"AAA": {"revision": 2}, "BBB": {"revision": 5}}
    success = {"persisted_symbols": 2, "failed_symbols": []}
    with (
        patch(prefix + "_persist_pool_derivative_bucket_once", side_effect=[
            DerivativeSourceConflict("first"), DerivativeSourceConflict("second") if second_failure else success,
        ]) as persist,
        patch(prefix + "_reload_derivative_bucket", return_value=new) as reload,
    ):
        result = _persist_pool_derivative_bucket(bucket_id=1, bucket_symbols=["AAA", "BBB"],
                                                 successful_payloads=old, runtime_config=runtime())
    reload.assert_called_once()
    assert reload.call_args.args[0] == ["AAA", "BBB"]
    assert persist.call_args_list[1].kwargs["successful_payloads"] is new
    assert result["source_conflict_retries"] == 1
    assert result["persisted_symbols"] == (0 if second_failure else 2)
    assert len(result["failed_symbols"]) == (2 if second_failure else 0)


def test_bucket_cancel_before_retry_never_reloads_or_writes():
    cancel = Event()
    def conflict(**kwargs):
        cancel.set()
        raise DerivativeSourceConflict("changed")
    prefix = "strategy_studio.domains.market_data.derivative_batches."
    with (patch(prefix + "_persist_pool_derivative_bucket_once", side_effect=conflict),
          patch(prefix + "_reload_derivative_bucket") as reload,
          pytest.raises(KeyboardInterrupt)):
        _persist_pool_derivative_bucket(bucket_id=1, bucket_symbols=["AAA"], successful_payloads={"AAA": {}},
                                        runtime_config=runtime(), cancel_event=cancel)
    reload.assert_not_called()


def test_indicator_only_entry_rejects_stale_source_before_creating_run():
    from strategy_studio.domains.indicators import service
    frame = pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=2), "Open": [1., 2.],
                          "High": [1., 2.], "Low": [1., 2.], "Close": [1., 2.], "Volume": [1, 1]})
    with (patch("strategy_studio.domains.market_data.derivatives.lock_derivative_sources",
                side_effect=DerivativeSourceConflict("changed")),
          patch.object(service, "create_indicator_calculation_run") as create,
          patch.object(service, "upsert_indicator_payloads") as write,
          pytest.raises(DerivativeSourceConflict)):
        service.recalculate_default_indicators_for_series(
            MagicMock(), series=SimpleNamespace(id=1, interval="1d", content_revision=3),
            market_data_frame=frame, expected_source_revision=3, indicator_keys=("ema",),
        )
    create.assert_not_called()
    write.assert_not_called()


def test_lost_task_lease_never_becomes_a_bucket_business_failure():
    from strategy_studio.persistence.repositories.job_leases import LeaseLostError
    prefix = "strategy_studio.domains.market_data.derivative_batches."
    with (patch(prefix + "_persist_pool_derivative_bucket_once", side_effect=LeaseLostError("replaced")),
          patch(prefix + "_reload_derivative_bucket") as reload,
          pytest.raises(LeaseLostError)):
        _persist_pool_derivative_bucket(bucket_id=1, bucket_symbols=["AAA"], successful_payloads={"AAA": {}},
                                        runtime_config=runtime())
    reload.assert_not_called()
