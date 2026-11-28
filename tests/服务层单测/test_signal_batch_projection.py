from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from strategy_studio.domains.signals import service
from strategy_studio.persistence.models import MarketDataBar, MarketDataIndicator, MarketDataSeries, MarketDataSignalPoint
from tests.服务层单测.test_research_query_cache import research_db


@pytest.fixture
def persisted_db(research_db, monkeypatch):
    monkeypatch.setattr(service, "open_session", research_db)
    with research_db() as session:
        series = session.scalars(select(MarketDataSeries).order_by(MarketDataSeries.id.desc())).first()
        bars = session.scalars(select(MarketDataBar).where(MarketDataBar.series_id == series.id).order_by(MarketDataBar.bar_time)).all()
        for index, bar in enumerate(bars):
            session.add(MarketDataIndicator(series_id=series.id, bar_time=bar.bar_time, ema20=90+index, ema100=100+index))
            session.add(MarketDataSignalPoint(series_id=series.id, signal_key="ema_cross_20_100",
                parameter_hash=service.parameter_hash(service.normalize_signal_parameters("ema_cross_20_100")),
                bar_time=bar.bar_time, state="bullish", label="偏多"))
        session.commit()
    return research_db


@pytest.mark.parametrize("limit", [1, 10, 2000])
@pytest.mark.parametrize("window", ["all", "start", "end", "range", "empty"])
def test_persisted_projection_matches_full_history(persisted_db, limit, window):
    today = datetime.now().date()
    start = (today-timedelta(days=30)).isoformat()
    end = (today-timedelta(days=10)).isoformat()
    extra = {"all": {}, "start": {"start": start}, "end": {"end": end},
             "range": {"start": start, "end": end}, "empty": {"start": "2099-01-01"}}[window]
    query = dict(symbol="510300.SS", interval="1d", signal_requests=[{"signal_key": "ema_cross_20_100"}], limit=limit, **extra)
    loader = service.load_market_data_frame_with_indicators
    actual = service.fetch_signal_batch(**query)
    # 对照路径强制读取所有行/列，再由原有 payload 逻辑裁剪日期及末尾点数。
    with patch.object(service, "load_market_data_frame_with_indicators", side_effect=lambda session, series, **kw: loader(session, series)):
        expected = service.fetch_signal_batch(**query)
    assert actual == expected


def test_custom_parameters_keep_full_warmup_and_reuse_frame(persisted_db):
    loader = service.load_market_data_frame_with_indicators
    with patch.object(service, "load_market_data_frame_with_indicators", wraps=loader) as load:
        actual = service.fetch_signal_batch(symbol="510300.SS", interval="1d", limit=1, signal_requests=[
            {"signal_key": "ema_cross_20_100", "parameters": {"fast_span": 10, "slow_span": 60}},
            {"signal_key": "ema_cross_20_100"},
        ])
    assert load.call_count == 1
    assert load.call_args.kwargs == {}
    assert len(actual["series"][0]["series"][0]["points"]) == 1
