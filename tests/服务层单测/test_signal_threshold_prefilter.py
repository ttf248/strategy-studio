"""窄行阈值预筛选与完整行统计口径对照。"""

import strategy_studio.domains.signals.segment_queries as signals_segment_queries

import strategy_studio.domains.signals.query_cache as signals_query_cache
import strategy_studio.domains.signals.segment_statistics as signals_segment_statistics
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from strategy_studio.domains.signals import segment_queries as service
from strategy_studio.persistence.models import Instrument, MarketDataBar, MarketDataSeries, MarketDataSignalSegment
from tests.服务层单测.test_research_query_cache import research_db  # noqa: F401


@pytest.fixture
def threshold_db(research_db):
    today = datetime.combine(datetime.now().date(), datetime.min.time())
    with research_db() as session:
        provider = session.query(MarketDataSeries).first().provider_id
        for symbol, market, returns, has_latest in [
            ("ROUND.SS", " cn ", [.1, .2, -.1, None], True),
            ("LOSS.SS", "CN", [-.1, -.2, 0, None], True),
            ("NULL.SS", "CN", [None, None], False),
            ("BUY.HK", "", [.1, .2, -.1, None], True),
        ]:
            instrument = Instrument(symbol=symbol, exchange="", name=symbol, asset_type="stock")
            session.add(instrument)
            session.flush()
            series = MarketDataSeries(instrument_id=instrument.id, provider_id=provider, interval="1d",
                                      market=market, currency="CNY", last_bar_time=today if has_latest else None)
            session.add(series)
            session.flush()
            if has_latest:
                session.add(MarketDataBar(series_id=series.id, bar_time=today, open=100, high=110, low=90,
                                         close=105, adj_close=95))
            for i, value in enumerate(returns):
                signal = i % 2
                session.add(MarketDataSignalSegment(
                    series_id=series.id, signal_key="ema_cross_20_100", parameter_hash=str(i),
                    start_time=today-timedelta(days=30+i*10),
                    end_time=today-timedelta(days=i) if i < 2 else None,
                    signal_status=0 if i < 2 else 1, signal=signal, start_price=100,
                    since_ret=(value if signal == 1 else -value) if value is not None else None,
                    end_price=110 if i < 2 else None,
                ))
        session.commit()
    return research_db


def reference_prefilter(session, statement, **filters):
    """以完整序列化和现有合约统计独立计算候选集，不复用窄行计数。"""
    original = [signals_segment_statistics._serialize_recent_signal_segment_row(
        segment=segment, series=series, instrument=instrument, latest_bar=bar, include_calc_details=False,
    ) for segment, series, instrument, bar in session.execute(statement)]
    items = [item for item in original if not filters["normalized_market"] or item["market"] == filters["normalized_market"]]
    for field in ("holding_days", "direction_return"):
        for bound in ("min", "max"):
            value = filters[f"{bound}_{field}"]
            if value is not None:
                items = [item for item in items if item[field] is not None and
                         (item[field] >= value if bound == "min" else item[field] <= value)]
    summaries = signals_segment_statistics._build_recent_signal_segment_symbol_summary_map(items)
    eligible = []
    for symbol, summary in summaries.items():
        rate, count = filters["min_win_rate"], filters["min_signal_count"]
        if rate is not None and (summary["win_rate_pct"] is None or summary["win_rate_pct"] < rate):
            continue
        if count is not None and summary["segment_count"] < count:
            continue
        eligible.append(symbol)
    return statement.where(Instrument.symbol.in_(eligible)), original


@pytest.mark.parametrize("extra", [
    {}, {"page": 2}, {"page": 99}, {"page_size": 100}, {"sort_order": "asc"},
    {"sort_by": "win_rate"}, {"sort_by": "asset_delta"},
    {"min_win_rate": None}, {"min_signal_count": None}, {"min_win_rate": 0},
    {"min_win_rate": 66.67}, {"min_win_rate": 66.68}, {"min_win_rate": 100},
    {"min_signal_count": 4}, {"min_signal_count": 5},
    {"min_holding_days": 40}, {"max_holding_days": 30},
    {"min_direction_return": 0}, {"max_direction_return": 0},
    {"closed": False}, {"closed": True}, {"direction": "sell"}, {"direction": "buy"},
    {"event_type": "golden_cross"}, {"capital_limits": {"CNY": 1}},
    {"market": "HK"}, {"market": None}, {"symbol": "NULL.SS", "min_win_rate": 0},
    {"start_date": "2020-01-01", "end_date": "2020-12-31"},
])
def test_full_response_matches_full_row_statistics(threshold_db, extra):
    query = dict(days=1095, market="CN", min_win_rate=60, min_signal_count=2,
                 page=1, page_size=2, sort_by="start_time", sort_order="desc",
                 include_summary=True, force_full_fetch=True)
    query.update(extra)
    actual = signals_segment_queries.fetch_recent_signal_segments(**query)
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    with patch.object(service, "_prefilter_recent_segment_statement", side_effect=reference_prefilter):
        expected = signals_segment_queries.fetch_recent_signal_segments(**query)
    assert actual == expected


def test_rounded_win_rate_and_unknown_returns_preserve_threshold_semantics(threshold_db):
    query = dict(days=1095, symbol="ROUND.SS", min_signal_count=4, include_summary=True, force_full_fetch=True)
    assert signals_segment_queries.fetch_recent_signal_segments(**query, min_win_rate=66.67)["total"] == 4
    assert signals_segment_queries.fetch_recent_signal_segments(**query, min_win_rate=66.68)["total"] == 0
    for event in ("golden_cross", "death_cross"):
        assert signals_segment_queries.fetch_recent_signal_segments(**query, min_win_rate=66.67, event_type=event)["total"] == 2
    null_query = dict(days=1095, symbol="NULL.SS", min_signal_count=2, force_full_fetch=True)
    assert signals_segment_queries.fetch_recent_signal_segments(**null_query)["total"] == 2
    assert signals_segment_queries.fetch_recent_signal_segments(**null_query, min_win_rate=0)["total"] == 0


def test_rejected_symbols_are_not_serialized_and_unfiltered_options_remain(threshold_db):
    with patch.object(service, "_serialize_recent_signal_segment_row", wraps=signals_segment_statistics._serialize_recent_signal_segment_row) as serialize:
        result = signals_segment_queries.fetch_recent_signal_segments(days=1095, market="CN", min_win_rate=60,
                                                       min_signal_count=2, force_full_fetch=True)
    assert serialize.call_count == result["total"] == 8
    assert {item["key"] for item in result["market_options"]} == {"CN", "HK"}
    assert {item["symbol"] for item in result["items"]} == {"688347.SS", "ROUND.SS"}


def test_trade_records_keep_full_query_order_with_equal_timestamps(threshold_db):
    query = dict(days=1095, market="CN", page_size=100)
    original = signals_segment_queries.fetch_recent_signal_segment_trade_records(**query)
    with patch.object(service, "_prefilter_recent_segment_statement", side_effect=AssertionError("交易明细不能改变原 SQL 读取顺序")):
        filtered = signals_segment_queries.fetch_recent_signal_segment_trade_records(**query, min_win_rate=60, min_signal_count=2)
    assert filtered["items"] == [item for item in original["items"] if item["symbol"] in {"688347.SS", "ROUND.SS"}]
