"""分页复用必须保持统计、当页明细及请求之间的数据隔离。"""

import strategy_studio.domains.signals.segment_queries as signals_segment_queries

import strategy_studio.domains.signals.query_cache as signals_query_cache
import strategy_studio.domains.signals.query_parameters as signals_query_parameters
import strategy_studio.domains.signals.segment_statistics as signals_segment_statistics
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from strategy_studio.core.cache import TTLCache
from strategy_studio.domains.signals import segment_queries as service
from tests.服务层单测 import test_recent_signal_segments as fixtures


@pytest.fixture
def research_db(monkeypatch):
    factory = fixtures._make_sqlite_session_factory()
    with factory() as session:
        fixtures.RecentSegmentDateFilterTests()._seed(session)
        from strategy_studio.persistence.models import Instrument, MarketDataSeries, MarketDataBar
        source = session.query(MarketDataSeries).one()
        source.last_bar_time = datetime.combine(datetime.now().date(), datetime.min.time())
        benchmark = Instrument(symbol="510300.SS", name="基准", exchange="SH", asset_type="etf")
        session.add(benchmark)
        session.flush()
        series = MarketDataSeries(instrument_id=benchmark.id, provider_id=source.provider_id, interval="1d", market="CN", exchange="SH")
        session.add(series)
        session.flush()
        for offset in range(120):
            session.add(MarketDataBar(series_id=series.id, bar_time=source.last_bar_time-timedelta(days=offset), open=100, high=101, low=99, close=100+offset, adj_close=90+offset, volume=100))
        session.commit()
    monkeypatch.setattr(service, "open_session", factory)
    monkeypatch.setattr(service, "ensure_fixed_symbol_pools", lambda: {})
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    yield factory
    signals_query_cache.invalidate_recent_segments_dataset_cache()


@pytest.mark.parametrize("sort_by", sorted(signals_query_parameters._RECENT_SEGMENT_SORT_FIELDS))
@pytest.mark.parametrize("sort_order", ["asc", "desc"])
def test_all_sorts_pages_and_sizes_match_cold_results(research_db, sort_by, sort_order):
    query = dict(days=365, sort_by=sort_by, sort_order=sort_order, include_summary=True, force_full_fetch=True)
    first = signals_segment_queries.fetch_recent_signal_segments(**query, page=2, page_size=1)
    original = deepcopy(first)
    with patch.object(service, "_finalize_recent_segment_full_fetch", wraps=signals_segment_queries._finalize_recent_segment_full_fetch) as full_fetch:
        actual = signals_segment_queries.fetch_recent_signal_segments(**query, page=1, page_size=3)
        empty = signals_segment_queries.fetch_recent_signal_segments(**query, page=99, page_size=1)
    assert full_fetch.call_count == 0
    assert empty["items"] == []
    assert empty["total"] == 4
    assert first == original
    for item in actual["items"]:
        assert item["calculation_details"] is not None
        assert item["benchmark"]["returnPct"] is not None
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    expected = signals_segment_queries.fetch_recent_signal_segments(**query, page=1, page_size=3)
    assert actual == expected


@pytest.mark.parametrize("filters", [
    {"closed": True}, {"closed": False}, {"direction": "sell"}, {"market": "HK"},
    {"min_holding_days": 20}, {"max_holding_days": 20}, {"min_direction_return": .2},
    {"max_direction_return": .05}, {"min_win_rate": 99}, {"min_signal_count": 9},
    {"event_type": "missing"}, {"capital_limits": {"CNY": 1}},
    {"symbol": "missing"}, {"signal_keys": ["merla_trend_sma_6_13"]},
])
def test_filters_do_not_share_dataset(research_db, filters):
    query = dict(days=365, include_summary=True, force_full_fetch=True)
    signals_segment_queries.fetch_recent_signal_segments(**query)
    actual = signals_segment_queries.fetch_recent_signal_segments(**query, **filters)
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    assert actual == signals_segment_queries.fetch_recent_signal_segments(**query, **filters)


def test_summary_is_reused_and_sql_page_keeps_total(research_db):
    query = dict(days=365, include_summary=True, force_full_fetch=True)
    signals_segment_queries.fetch_recent_signal_segments(**query, page_size=1)
    with patch.object(service, "_build_recent_signal_segment_summary", wraps=signals_segment_statistics._build_recent_signal_segment_summary) as summary:
        signals_segment_queries.fetch_recent_signal_segments(**query, page=2, page_size=2)
    assert summary.call_count == 0
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    first = signals_segment_queries.fetch_recent_signal_segments(days=365, page=2, page_size=1)
    assert first["total"] == 4
    assert first == signals_segment_queries.fetch_recent_signal_segments(days=365, page=2, page_size=1)


def test_bounded_cache_reclaims_unvisited_expired_keys():
    with patch("strategy_studio.core.cache.time.monotonic", return_value=1) as clock:
        cache = TTLCache(2, max_entries=2)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.set("c", 3)
        assert len(cache) == 2 and cache.get("a") is None
        clock.return_value = 4
        cache.set("d", 4)
        assert len(cache) == 1 and cache.get("d") == 4


@pytest.mark.parametrize("sort_by,expected_symbols", [("direction_return", 1), ("asset_delta", 1), ("win_rate", 2), ("best_return", 2), ("profit_factor", 2)])
def test_all_time_summary_scope_depends_on_sort(research_db, sort_by, expected_symbols):
    from strategy_studio.persistence.models import Instrument, MarketDataSeries, MarketDataSignalSegment
    with research_db() as session:
        provider_id = session.query(MarketDataSeries).first().provider_id
        instrument = Instrument(symbol="000001.SZ", exchange="SZ", asset_type="stock", name="第二合约")
        session.add(instrument)
        session.flush()
        series = MarketDataSeries(instrument_id=instrument.id, provider_id=provider_id, interval="1d", market="CN", currency="CNY")
        session.add(series)
        session.flush()
        session.add(MarketDataSignalSegment(series_id=series.id, signal_key="ema_cross_20_100", parameter_hash="other", start_time=datetime.now()-timedelta(days=2), end_time=datetime.now()-timedelta(days=1), signal=1, signal_status=0, start_price=100, end_price=120, since_ret=.2))
        session.commit()
    with patch.object(service, "_fetch_all_time_symbol_summary_map", wraps=signals_segment_queries._fetch_all_time_symbol_summary_map) as fetch:
        result = signals_segment_queries.fetch_recent_signal_segments(days=365, page_size=1, sort_by=sort_by, include_summary=True, force_full_fetch=True)
    assert result["total"] == 5
    assert len(fetch.call_args.kwargs["symbols"]) == expected_symbols


def test_benchmark_uses_same_active_yahoo_raw_source_as_chart(research_db):
    from strategy_studio.persistence.models import Instrument, MarketDataSeries, MarketDataBar, DataProvider
    query = dict(days=365, include_summary=True, force_full_fetch=True)
    expected = signals_segment_queries.fetch_recent_signal_segments(**query)
    with research_db() as session:
        instrument = session.query(Instrument).filter_by(symbol="510300.SS").one()
        provider = DataProvider(provider_key="other", provider_name="其他渠道")
        session.add(provider)
        session.flush()
        series = MarketDataSeries(instrument_id=instrument.id, provider_id=provider.id, interval="1d", is_active=True)
        session.add(series)
        session.flush()
        session.add(MarketDataBar(series_id=series.id, bar_time=datetime.now(), open=999, high=999, low=999, close=999, adj_close=999))
        session.commit()
    signals_query_cache.invalidate_recent_segments_dataset_cache()
    actual = signals_segment_queries.fetch_recent_signal_segments(**query)
    assert [item["benchmark"] for item in actual["items"]] == [item["benchmark"] for item in expected["items"]]
