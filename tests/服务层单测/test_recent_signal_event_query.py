from datetime import datetime, timedelta

import pytest

from strategy_studio.domains.signals import recent_events
from strategy_studio.persistence.models import (
    DataProvider, Instrument, MarketDataBar, MarketDataSeries, MarketDataSignalEvent,
)
from tests.服务层单测.test_recent_signal_segments import _make_sqlite_session_factory


@pytest.mark.parametrize("adjusted_close,expected_close,expected_return", [(110.0, 110.0, 10.0), (None, 120.0, 20.0)])
def test_recent_event_query_uses_adjusted_close_and_falls_back_when_missing(
    monkeypatch, adjusted_close, expected_close, expected_return,
):
    sessions = _make_sqlite_session_factory()
    today = datetime.combine(datetime.now().date(), datetime.min.time())
    with sessions() as session:
        provider = DataProvider(provider_key="yahoo", provider_name="Yahoo", provider_type="market_data")
        instrument = Instrument(symbol="TEST", exchange="NASDAQ", name="测试", asset_type="stock")
        session.add_all([provider, instrument])
        session.flush()
        series = MarketDataSeries(
            instrument_id=instrument.id, provider_id=provider.id, interval="1d",
            market="US", exchange="NASDAQ", last_bar_time=today,
        )
        session.add(series)
        session.flush()
        session.add_all([
            MarketDataBar(series_id=series.id, bar_time=today, open=119, high=121, low=118,
                          close=120, adj_close=adjusted_close, volume=1000),
            MarketDataSignalEvent(series_id=series.id, signal_key="ema_cross_20_100",
                                  parameter_hash="test", bar_time=today - timedelta(days=1),
                                  event_type="golden_cross", price=100),
        ])
        session.commit()
    monkeypatch.setattr(recent_events, "open_session", sessions)
    try:
        result = recent_events.fetch_recent_signal_events(days=20, signal_keys=["ema_cross_20_100"])
        assert len(result["items"]) == 1
        assert result["items"][0]["latest_close"] == expected_close
        assert result["items"][0]["direction_return_pct"] == pytest.approx(expected_return)
        assert result["items"][0]["open_position"] is True
    finally:
        sessions.kw["bind"].dispose()
