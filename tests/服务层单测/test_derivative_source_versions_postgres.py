"""真实 PostgreSQL 并发契约；只允许显式选择的隔离测试库。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, delete, select, text, update
from sqlalchemy.orm import sessionmaker

from strategy_studio.core.runtime_config import load_runtime_config
from strategy_studio.domains.market_data import derivative_batches, derivatives
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.persistence.models import DataProvider, Instrument, MarketDataSeries
from strategy_studio.persistence.repositories.market_data import (
    get_or_create_instrument, upsert_market_data_frame,
)
from tests.runtime_config import REPO_ROOT, section


def runtime():
    return MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),),
                                   indicator_keys=("ema",), signal_keys=("ema_cross_20_100",))


def frame(date="2026-01-01", count=240, offset=0):
    prices = 100 + np.sin(np.arange(count) / 14) * 20 + offset
    return pd.DataFrame({"Date": pd.date_range(date, periods=count), "Open": prices,
                         "High": prices+1, "Low": prices-1, "Close": prices,
                         "AdjClose": prices, "Volume": 1000})


@pytest.fixture(scope="module")
def pg_engine():
    config = section("database_concurrency")
    if not config.get("enabled") or not config.get("config"):
        pytest.skip("database_concurrency 仅在显式隔离 PostgreSQL 配置下运行")
    runtime_config = load_runtime_config(REPO_ROOT / str(config["config"]))
    engine = create_engine(runtime_config.database.url,
                           connect_args={"options": "-c statement_timeout=15000 -c lock_timeout=10000"})
    if engine.dialect.name != "postgresql" or not any(word in str(engine.url.database).lower() for word in ("test", "refactor")):
        engine.dispose()
        raise ValueError("并发回归只允许名称包含 test/refactor 的隔离 PostgreSQL 数据库。")
    yield engine
    engine.dispose()


@pytest.fixture
def samples(pg_engine, monkeypatch):
    sessions = sessionmaker(pg_engine, autoflush=False)
    monkeypatch.setattr(derivative_batches, "managed_session", sessions.begin)
    monkeypatch.setattr(derivatives, "open_session", sessions)
    records = []
    instrument_ids = []
    with sessions.begin() as session:
        provider = session.scalar(select(DataProvider).where(DataProvider.provider_key == "yahoo"))
        assert provider is not None, "隔离库必须安装正式迁移与 Yahoo provider"
        for index in range(2):
            symbol = f"VERSION{uuid4().hex[:12].upper()}"
            instrument = get_or_create_instrument(session, symbol=symbol, name=symbol)
            series = MarketDataSeries(instrument_id=instrument.id, provider_id=provider.id, interval="1d")
            session.add(series)
            session.flush()
            upsert_market_data_frame(session, series, frame(offset=index))
            instrument_ids.append(instrument.id)
            records.append((symbol, series.id))
    yield sessions, records
    with sessions.begin() as session:
        session.execute(delete(Instrument).where(Instrument.id.in_(instrument_ids)))


def correct(sessions, series_id, offset):
    with sessions.begin() as session:
        series = session.get(MarketDataSeries, series_id)
        upsert_market_data_frame(session, series, frame("2026-08-20", count=1, offset=offset))


def business_snapshot(sessions, series_id):
    with sessions() as session:
        result = {}
        for table in ("market_data_indicators", "market_data_signal_events", "market_data_signal_segments"):
            # 全行 JSON 排除运行元数据；用于证明被拒的旧输入完全没有写入。
            result[table] = list(session.execute(text(
                f"SELECT row_to_json(t)::text FROM {table} t WHERE series_id=:sid ORDER BY id"
            ), {"sid": series_id}).scalars())
        result["watermark"] = session.scalar(text(
            "SELECT summary_json::text FROM data_processing_watermarks "
            "WHERE domain='market_data' AND process_key=:key AND entity_key=:sid"
        ), {"key": derivatives.DERIVATIVE_FRESHNESS_PROCESS_KEY, "sid": str(series_id)})
        return result


def test_two_stale_raw_writers_preserve_both_revisions_and_earliest_dirty_time(samples):
    sessions, records = samples
    sid = records[0][1]
    with sessions.begin() as session:
        session.execute(update(MarketDataSeries).where(MarketDataSeries.id == sid)
                        .values(content_dirty_from=None, content_change_kind="clean"))
        initial_revision = session.scalar(select(MarketDataSeries.content_revision).where(MarketDataSeries.id == sid))
    barrier = Barrier(2)

    def write(day):
        with sessions.begin() as session:
            stale_series = session.get(MarketDataSeries, sid)
            barrier.wait(timeout=10)
            upsert_market_data_frame(session, stale_series, frame(f"2026-10-{day:02d}", count=1, offset=day))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, day) for day in (1, 2)]
        for future in futures:
            future.result(timeout=25)
    with sessions() as session:
        series = session.get(MarketDataSeries, sid)
        assert series.content_revision == initial_revision + 2
        assert series.content_dirty_from == datetime(2026, 10, 1)


def test_old_payload_cannot_overwrite_new_derivatives(samples):
    sessions, records = samples
    symbol, sid = records[0]
    old = derivative_batches._reload_derivative_bucket([symbol], runtime_config=runtime())[symbol]["computed_intervals"][0]
    correct(sessions, sid, 10)
    derivatives.recalculate_all_derivatives_for_series_id(sid, runtime_config=runtime())
    before = business_snapshot(sessions, sid)
    with sessions.begin() as session, pytest.raises(derivatives.DerivativeSourceConflict):
        derivatives.persist_calculated_derivatives_for_series(
            session, series=session.get(MarketDataSeries, sid), calculation_payload=old["calculation_payload"],
            freshness_summary=old["freshness_summary"],
        )
    assert business_snapshot(sessions, sid) == before


@pytest.mark.parametrize("conflict_twice", [False, True])
def test_bucket_conflict_retries_whole_transaction_once(samples, monkeypatch, conflict_twice):
    sessions, records = samples
    symbols = [item[0] for item in records]
    payloads = derivative_batches._reload_derivative_bucket(symbols, runtime_config=runtime())
    correct(sessions, records[0][1], 5)
    before = [business_snapshot(sessions, sid) for _, sid in records]
    reload = derivative_batches._reload_derivative_bucket
    if conflict_twice:
        def reload_then_change(*args, **kwargs):
            payloads = reload(*args, **kwargs)
            correct(sessions, records[1][1], 12)
            return payloads
        monkeypatch.setattr(derivative_batches, "_reload_derivative_bucket", reload_then_change)
    result = derivative_batches._persist_pool_derivative_bucket(
        bucket_id=1, bucket_symbols=symbols, successful_payloads=payloads, runtime_config=runtime(),
    )
    assert result["source_conflict_retries"] == 1
    assert result["persisted_symbols"] == (0 if conflict_twice else 2)
    if conflict_twice:
        assert [business_snapshot(sessions, sid) for _, sid in records] == before
        with sessions() as session:
            assert all(session.get(MarketDataSeries, sid).content_dirty_from is not None for _, sid in records)
    else:
        with sessions() as session:
            for _, sid in records:
                series = session.get(MarketDataSeries, sid)
                assert series.content_dirty_from is None
                assert derivatives._is_derivative_fresh(session, series=series,
                    summary=derivatives._derivative_freshness_summary(series=series, runtime_config=runtime()))


def test_partial_download_cache_preserves_complete_history(samples):
    sessions, records = samples
    _, sid = records[0]
    with sessions() as session:
        revision = session.get(MarketDataSeries, sid).content_revision
    result = derivatives.recalculate_all_derivatives_for_series_id(
        sid, market_data_frame=frame().iloc[-45:].copy(), expected_source_revision=revision,
        runtime_config=runtime(),
    )
    assert result["frame_source"] == "database"
    assert result["frame_rows"] == 240
    with sessions() as session:
        assert session.scalar(text("SELECT min(bar_time) FROM market_data_indicators WHERE series_id=:sid"),
                              {"sid": sid}) == datetime(2026, 1, 20)
