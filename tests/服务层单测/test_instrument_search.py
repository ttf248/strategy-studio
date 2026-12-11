from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app
from strategy_studio.api.routes.market_data import get_kline_context
from strategy_studio.persistence.models import Instrument, MarketDataCoverageSummary
from strategy_studio.persistence.repositories.market_data import list_instruments, search_instruments
from tests.服务层单测.test_recent_signal_segments import _make_sqlite_session_factory


@pytest.mark.parametrize("query", ["", "a", "中文", "HK", "%", "_", "  spy ", "none"])
@pytest.mark.parametrize("limit", [1, 8, 50])
def test_search_matches_full_list_filter(query, limit):
    factory = _make_sqlite_session_factory()
    with factory() as session:
        for index, (symbol, name, exchange) in enumerate([
            ("AAA", "中文合约", "HK"), ("SPY", "S&P", "US"),
            ("P%", "literal%", "US"), ("P_", "literal_", "SH"),
        ]):
            instrument = Instrument(symbol=symbol, name=name, exchange=exchange, asset_type="etf")
            session.add(instrument)
            session.flush()
            for interval, count, active in [("1d", 10, True), ("15m", 2, True), ("1m", 0, True), ("5m", 1, False)]:
                session.add(MarketDataCoverageSummary(
                    summary_key=f"{index}-{interval}", source_kind="market_data_series",
                    instrument_id=instrument.id, instrument_symbol=symbol, instrument_name=name,
                    instrument_exchange=exchange, interval=interval, bar_count=count, is_active=active,
                    last_bar_time=datetime(2026, 1, 1), provider_key="yahoo", adjustment_kind="raw",
                ))
        session.commit()
        needle = query.strip().lower()
        expected = [item for item in list_instruments(session)
                    if any(needle in item[field].lower() for field in ("symbol", "name", "exchange"))][:limit]
        assert search_instruments(session, query=query, limit=limit) == expected


def test_context_does_not_read_all_instruments():
    with patch("strategy_studio.api.routes.market_data.market_data_use_cases.list_instruments", side_effect=AssertionError), \
         patch("strategy_studio.api.routes.market_data.fetch_market_data_chart_summary", return_value={"symbol": "SPY"}) as summary:
        assert get_kline_context("SPY") == {"chart_summary": {"symbol": "SPY"}}
        assert get_kline_context() == {"chart_summary": None}
        summary.assert_called_once_with("SPY")


@pytest.mark.parametrize("suffix", ["limit=0", "limit=51", "limit=no", "q=" + "a" * 129])
def test_search_api_rejects_invalid_parameters(suffix):
    with TestClient(create_app()) as client:
        assert client.get("/api/market-data/instruments/search?" + suffix).status_code == 422
