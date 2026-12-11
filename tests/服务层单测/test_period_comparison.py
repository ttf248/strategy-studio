from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.dialects import postgresql

from strategy_studio.api.routes.market_data import router
from strategy_studio.application.use_cases.period_comparison import get_period_comparison
from strategy_studio.domains.signals.segment_queries import _attach_recent_segment_benchmark_returns
from strategy_studio.persistence.repositories.market_data import get_daily_period_endpoints


START, END = date(2026, 1, 3), date(2026, 1, 11)
FIRST, LAST = date(2026, 1, 5), date(2026, 1, 9)
MODULE = "strategy_studio.application.use_cases.period_comparison"


def compare(asset, benchmark, **kwargs):
    with patch(f"{MODULE}.managed_session"), patch(
        f"{MODULE}.get_daily_period_endpoints", side_effect=[asset, benchmark],
    ) as load:
        result = get_period_comparison(symbol="300464.SZ", start_date=START, end_date=END, **kwargs)
    return result, load


@pytest.mark.parametrize(("end_price", "expected"), [(110, 10), (80, -20), (100, 0)])
def test_adjusted_returns_share_actual_dates(end_price, expected):
    result, load = compare([(FIRST, 100), (LAST, end_price)], [(FIRST, 100), (LAST, 105)])
    assert result["asset"]["return_pct"] == pytest.approx(expected)
    assert result["excess_return_pp"] == pytest.approx(expected - 5)
    assert result["start_date"] == str(START)
    assert result["asset"]["first_bar_date"] == str(FIRST)
    assert result["benchmark"]["price_basis"] == "adj_close"
    assert load.call_args.kwargs == {"symbol": "510300.SS", "start_date": FIRST, "end_date": LAST}


def test_same_contract_returns_zero_excess_and_reads_once():
    result, load = compare([(FIRST, 100), (LAST, 123)], [], benchmark_symbol="300464.SZ")
    assert result["excess_return_pp"] == 0
    assert load.call_count == 1


def test_single_day_is_zero_return():
    result, _ = compare([(FIRST, 100)] * 2, [(FIRST, 300)] * 2)
    assert result["excess_return_pp"] == 0


@pytest.mark.parametrize("price", [None, 0, -1, float("nan"), float("inf")])
def test_invalid_endpoint_does_not_invent_return(price):
    result, load = compare([(FIRST, price), (LAST, 100)], [])
    assert result["asset"]["status"] == "unavailable"
    assert result["excess_return_pp"] is None
    assert "复权" in result["reason"]
    assert load.call_count == 1


@pytest.mark.parametrize("benchmark", [[], [(FIRST, 100)], [(date(2026, 1, 6), 100), (LAST, 110)], [(FIRST, None), (LAST, 110)]])
def test_missing_benchmark_keeps_asset_but_no_excess(benchmark):
    result, _ = compare([(FIRST, 100), (LAST, 110)], benchmark)
    assert result["asset"]["return_pct"] == 10
    assert result["benchmark"]["return_pct"] is None
    assert result["excess_return_pp"] is None
    assert result["reason"]


def test_empty_asset_and_precision():
    assert compare([], [])[0]["asset"]["first_bar_date"] is None
    result, _ = compare([(FIRST, 3), (LAST, 4)], [(FIRST, 7), (LAST, 8)])
    assert result["excess_return_pp"] == pytest.approx((4 / 3 - 8 / 7) * 100)
    assert result["excess_return_pp"] != 33.33 - 14.29


def test_endpoint_repository_uses_bounds_and_orders():
    session = MagicMock()
    session.execute.return_value.first.side_effect = [
        SimpleNamespace(bar_time=datetime(2026, 1, 5), adj_close=100),
        SimpleNamespace(bar_time=datetime(2026, 1, 9), adj_close=110),
    ]
    with patch("strategy_studio.persistence.repositories.market_data.get_active_market_data_series_for_symbol", return_value=SimpleNamespace(id=9)):
        assert get_daily_period_endpoints(session, symbol="510300.SS", start_date=START, end_date=END) == [(FIRST, 100), (LAST, 110)]
    queries = [str(call.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})) for call in session.execute.call_args_list]
    for sql in queries:
        assert "2026-01-03 00:00:00" in sql and "2026-01-11 23:59:59.999999" in sql
        assert "adj_close" in sql and "LIMIT 1" in sql
    assert "bar_time ASC" in queries[0] and "bar_time DESC" in queries[1]


def test_api_contract_and_validation():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    params = {"symbol": "300464.sz", "benchmark_symbol": "1810.hk", "start_date": str(START), "end_date": str(END)}
    with patch(f"{MODULE}.managed_session"), patch(f"{MODULE}.get_daily_period_endpoints", return_value=[(FIRST, 100), (LAST, 110)]):
        response = client.get("/api/market-data/period-comparison", params=params)
    assert response.status_code == 200
    assert response.json()["benchmark_symbol"] == "1810.HK"
    assert response.json()["excess_return_pp"] == 0
    assert client.get("/api/market-data/period-comparison", params={**params, "start_date": "2026-01-12"}).status_code == 400
    assert client.get("/api/market-data/period-comparison", params={**params, "symbol": " "}).status_code == 400
    assert client.get("/api/market-data/period-comparison", params={**params, "end_date": "invalid"}).status_code == 422
    assert client.get("/api/market-data/benchmark-return", params=params).status_code == 404


def test_segment_batch_long_short_open_and_missing_dates():
    session = MagicMock()
    session.execute.return_value.scalars.return_value = [
        SimpleNamespace(bar_time=datetime(2026, 1, 5), adj_close=100, close=90),
        SimpleNamespace(bar_time=datetime(2026, 1, 9), adj_close=102, close=95),
    ]
    items = [
        {"start_time": str(FIRST), "end_time": str(LAST), "direction_return": .0355},
        {"start_time": str(FIRST), "end_time": "", "latest_date": str(LAST), "direction_return": -.0355},
        {"start_time": "2026-01-06", "end_time": str(LAST), "direction_return": .10},
        {"start_time": str(FIRST), "end_time": "", "direction_return": .10},
    ]
    with patch("strategy_studio.domains.signals.segment_queries.get_active_market_data_series_for_symbol", return_value=SimpleNamespace(id=1)):
        _attach_recent_segment_benchmark_returns(session, items, benchmark_symbol="1810.HK")
    assert session.execute.call_count == 1
    assert items[0]["excess_return_pp"] == pytest.approx(1.55)
    assert items[1]["excess_return_pp"] == pytest.approx(-5.55)
    assert items[1]["benchmark"]["lastBarDate"] == str(LAST)
    assert items[0]["benchmark"]["symbol"] == "1810.HK"
    assert items[2]["excess_return_pp"] is None
    assert items[3]["excess_return_pp"] is None


def test_segment_missing_adjustment_never_falls_back_to_close():
    session = MagicMock()
    session.execute.return_value.scalars.return_value = [
        SimpleNamespace(bar_time=datetime(2026, 1, 5), adj_close=None, close=100),
        SimpleNamespace(bar_time=datetime(2026, 1, 9), adj_close=110, close=110),
    ]
    item = {"start_time": str(FIRST), "end_time": str(LAST), "direction_return": .1}
    with patch("strategy_studio.domains.signals.segment_queries.get_active_market_data_series_for_symbol", return_value=SimpleNamespace(id=1)):
        _attach_recent_segment_benchmark_returns(session, [item])
    assert item["benchmark_return"] is None and item["excess_return_pp"] is None
    assert "复权" in item["benchmark"]["reason"]


def test_missing_benchmark_series_clears_previous_result():
    item = {"start_time": str(FIRST), "end_time": str(LAST), "benchmark_return": .1, "excess_return_pp": 10}
    with patch("strategy_studio.domains.signals.segment_queries.get_active_market_data_series_for_symbol", return_value=None):
        _attach_recent_segment_benchmark_returns(MagicMock(), [item], benchmark_symbol="MISSING")
    assert item["benchmark_return"] is None and item["excess_return_pp"] is None
    assert item["benchmark"]["symbol"] == "MISSING"
