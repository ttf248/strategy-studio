from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, insert, text
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import (
    MarketDataSignalSegment,
    SignalSegmentDailyPnl,
    SignalSegmentPoolMembership,
    SignalSegmentReadModel,
)
from strategy_studio.persistence.repositories.signal_read_models import rebuild_signal_read_models_for_series


@pytest.mark.parametrize("start_price", [20.0, 100.0, 250.0])
def test_rebuild_replaces_rollups_even_without_cascade_foreign_keys(start_price):
    """不同价格的 10% 收益均为固定本金的 1,000，重复重建不累加。"""
    end_price = start_price * 1.1
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        for sql in (
            "CREATE TABLE market_data_series(id INTEGER PRIMARY KEY, instrument_id INTEGER, interval TEXT, market TEXT, exchange TEXT, currency TEXT, last_bar_time DATETIME)",
            "CREATE TABLE instruments(id INTEGER PRIMARY KEY, symbol TEXT, name TEXT)",
            "CREATE TABLE symbol_pools(id INTEGER PRIMARY KEY, pool_key TEXT, is_active BOOLEAN)",
            "CREATE TABLE symbol_pool_members(pool_id INTEGER, symbol TEXT)",
            "CREATE TABLE market_data_bars(series_id INTEGER, bar_time DATETIME, adj_close FLOAT, close FLOAT)",
            "CREATE TABLE signal_read_model_versions(version INTEGER PRIMARY KEY, status TEXT, source_run_id INTEGER, first_date DATE, last_date DATE, started_at DATETIME, completed_at DATETIME, error_message TEXT)",
            "CREATE TABLE signal_segment_daily_pnl(id INTEGER PRIMARY KEY, segment_id INTEGER, trade_date DATE, currency TEXT, pnl_delta FLOAT, return_delta FLOAT, entry_count INTEGER, exit_count INTEGER, buy_count INTEGER, sell_count INTEGER, sample_json TEXT, data_version INTEGER)",
            "CREATE TABLE signal_segment_pnl_rollups(segment_id INTEGER PRIMARY KEY, pnl_delta FLOAT, entry_count INTEGER)",
            "CREATE TRIGGER accumulate_rollups AFTER INSERT ON signal_segment_daily_pnl BEGIN INSERT INTO signal_segment_pnl_rollups VALUES(NEW.segment_id,NEW.pnl_delta,NEW.entry_count) ON CONFLICT(segment_id) DO UPDATE SET pnl_delta=pnl_delta+NEW.pnl_delta,entry_count=entry_count+NEW.entry_count; END",
            "INSERT INTO market_data_series VALUES(1,1,'1d','US','US','USD','2026-01-02 00:00:00.000000')",
            "INSERT INTO instruments VALUES(1,'TEST','Test')",
            "INSERT INTO signal_segment_pnl_rollups VALUES(999,123,1)",
        ):
            connection.execute(text(sql))
        connection.execute(
            text("INSERT INTO market_data_bars VALUES(1,'2026-01-01 00:00:00.000000',:start,:start),(1,'2026-01-02 00:00:00.000000',:end,:end)"),
            {"start": start_price, "end": end_price},
        )
    for model in (MarketDataSignalSegment, SignalSegmentReadModel, SignalSegmentPoolMembership):
        model.__table__.create(engine)
    with Session(engine) as session:
        session.add(MarketDataSignalSegment(
            id=1, series_id=1, signal_key="ema_cross_20_100", parameter_hash="test",
            start_time=datetime(2026, 1, 1), end_time=datetime(2026, 1, 2),
            start_price=start_price, end_price=end_price, signal=1, signal_status=0, since_ret=0.1,
        ))
        session.commit()
        with patch(
            "strategy_studio.persistence.repositories.signal_read_models._copy_daily_pnl_rows",
            side_effect=lambda current, rows: current.execute(insert(SignalSegmentDailyPnl), rows),
        ):
            for _ in range(2):
                rebuild_signal_read_models_for_series(session, series_id=1)
                session.commit()
                pnl, entries = session.execute(text("SELECT pnl_delta,entry_count FROM signal_segment_pnl_rollups WHERE segment_id=1")).one()
                assert abs(pnl - 1000) < 1e-9
                assert entries == 1
                assert session.scalar(text("SELECT count(*) FROM signal_segment_daily_pnl")) == 2
                assert session.scalar(text("SELECT pnl_delta FROM signal_segment_pnl_rollups WHERE segment_id=999")) == 123
    engine.dispose()
