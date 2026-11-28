from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app
from strategy_studio.api.routes import market_data
from strategy_studio.api.schemas import SignalSegmentQueryModel, SignalSegmentSearchQueryModel
from strategy_studio.domains.signals import query_api


QUERY = {
    "days": 365, "start_year": 1970, "end_year": 2026,
    "start_date": "2024-01-01", "end_date": "2025-12-31",
    "signal_key": "ema_cross_20_100", "signal_keys": ["ema_cross_20_100", "merla_trend_sma_6_13"],
    "symbol": "510300.SS", "market": "CN", "symbol_pool": "hstech", "closed": True,
    "direction": "buy", "sort_by": "expectancy", "sort_order": "asc", "page": 2, "page_size": 100,
    "min_holding_days": 1, "max_holding_days": 300,
    "min_direction_return": -0.5, "max_direction_return": 1.5,
    "min_win_rate": 0, "min_signal_count": 1, "event_type": "golden_cross",
    "capital_limits": {"CNY": 10000}, "extras": {}, "query_key": "scope", "data_version": 42,
}
ROUTES = [("search", "search"), ("equity-curve/query", "equity"), ("trade-records/query", "trades")]


def test_parameter_audit_covers_every_query_model_field():
    assert set(QUERY) == set(SignalSegmentQueryModel.model_fields)
    assert set(QUERY) | {"benchmark_symbol"} == set(SignalSegmentSearchQueryModel.model_fields)


@pytest.mark.parametrize("route,method", ROUTES)
def test_all_parameters_reach_use_case_without_silent_drops(route, method):
    body = {**QUERY, **({"resolution": "weekly"} if method == "equity" else {})}
    if method == "search":
        body["benchmark_symbol"] = "1810.HK"
    with patch(f"strategy_studio.api.routes.platform.fetch_signal_segment_{method}_uc", return_value={}) as handler:
        response = TestClient(create_app()).post("/api/signals/segments/" + route, json=body)
    assert response.status_code == 200
    assert handler.call_args.kwargs == body


@pytest.mark.parametrize("route,method", ROUTES)
@pytest.mark.parametrize("field,value", [
    ("days", 0), ("days", 3651), ("start_year", 1969), ("end_year", 2101),
    ("page", 0), ("page_size", 0), ("page_size", 101),
    ("min_holding_days", 0), ("max_holding_days", 0), ("min_signal_count", 0),
    ("min_win_rate", -1), ("min_win_rate", 101), ("direction", "invalid"),
    ("sort_order", "invalid"), ("data_version", -1), ("signal_keys", "ema_cross_20_100"),
])
def test_invalid_parameter_stops_before_database(route, method, field, value):
    with patch(f"strategy_studio.api.routes.platform.fetch_signal_segment_{method}_uc") as handler:
        response = TestClient(create_app()).post("/api/signals/segments/" + route, json={field: value})
    assert response.status_code == 422
    handler.assert_not_called()


def test_trade_version_is_checked_through_real_http_model_and_use_case():
    with patch.object(query_api, "latest_signal_data_version", return_value=43), \
         patch.object(query_api, "fetch_recent_signal_segment_trade_records") as read:
        response = TestClient(create_app()).post("/api/signals/segments/trade-records/query", json={"data_version": 42})
    assert response.status_code == 409
    read.assert_not_called()


@pytest.mark.parametrize("limit", [0, -1, 12001, "invalid"])
def test_bars_limit_is_bounded_before_database(limit):
    with patch("strategy_studio.api.routes.market_data.fetch_price_bars") as read:
        response = TestClient(create_app()).get(f"/api/market-data/bars?symbol=SPY&interval=1d&limit={limit}")
    assert response.status_code == 422
    read.assert_not_called()


def test_bars_forward_dates_and_report_invalid_values_as_client_error():
    query = {"symbol": "SPY", "interval": "1d", "start": "2020-01-01", "end": "2026-01-01", "limit": 12000}
    with patch("strategy_studio.api.routes.market_data.fetch_price_bars", return_value=[]) as read:
        client = TestClient(create_app())
        assert client.get("/api/market-data/bars", params=query).status_code == 200
        assert read.call_args.kwargs == query
        read.side_effect = ValueError("日期格式无效")
        assert client.get("/api/market-data/bars", params={**query, "start": "bad"}).status_code == 400


def test_bars_json_serialization_preserves_schema_and_non_finite_float_behavior():
    rows = [{
        "symbol": "SPY", "interval": "1d", "bar_time": "2024-01-01 00:00:00",
        "open": float("nan"), "high": float("inf"), "low": -float("inf"),
        "close": 1.0, "adj_close": None, "volume": 0, "source": "yahoo",
    }]
    client = TestClient(create_app())
    with patch("strategy_studio.api.routes.market_data.fetch_price_bars", return_value=rows):
        response = client.get("/api/market-data/bars?symbol=SPY&interval=1d&limit=1")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == [{**rows[0], "open": None, "high": None, "low": None}]
    schema = (
        client.get("/openapi.json").json()["paths"]["/api/market-data/bars"]["get"]["responses"]["200"]
        ["content"]["application/json"]["schema"]
    )
    assert schema["type"] == "array"
    assert schema["items"] == {"type": "object", "additionalProperties": True}


def test_bars_response_cache_reuses_bytes_per_parameter_key_and_refreshes_new_payload(monkeypatch):
    first_payload = [{
        "symbol": "SPY", "interval": "1d", "bar_time": "2024-01-01 00:00:00",
        "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5,
        "adj_close": 10.5, "volume": 100, "source": "yahoo",
    }]
    current_payload = {"value": first_payload}
    serialization_calls = []
    adapter = market_data._BARS_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    monkeypatch.setattr(market_data, "_BARS_RESPONSE_ADAPTER", _CountingAdapter())
    with patch(
        "strategy_studio.api.routes.market_data.fetch_price_bars",
        side_effect=lambda **_kwargs: current_payload["value"],
    ) as read:
        client = TestClient(create_app())
        first = client.get("/api/market-data/bars", params={"symbol": "SPY", "interval": "1d", "limit": 1})
        repeated = client.get("/api/market-data/bars", params={"symbol": "SPY", "interval": "1d", "limit": 1})
        different_key = client.get("/api/market-data/bars", params={"symbol": "SPY", "interval": "1d", "limit": 2})

        current_payload["value"] = [{**first_payload[0], "close": 10.75}]
        refreshed = client.get("/api/market-data/bars", params={"symbol": "SPY", "interval": "1d", "limit": 1})

    assert first.status_code == repeated.status_code == different_key.status_code == refreshed.status_code == 200
    assert first.content == repeated.content
    assert first.content == different_key.content
    assert refreshed.content != first.content
    assert refreshed.json()[0]["close"] == 10.75
    assert len(serialization_calls) == 3
    assert read.call_count == 4


@pytest.mark.parametrize("kind", ["signals", "indicators"])
@pytest.mark.parametrize("limit", [0, -1, 12001])
def test_derived_batches_reject_invalid_limits(kind, limit):
    body = {"symbol": "SPY", "interval": "1d", kind: [], "limit": limit}
    with patch(f"strategy_studio.api.routes.market_data.fetch_{kind[:-1]}_batch") as read:
        response = TestClient(create_app()).post(f"/api/market-data/{kind}/batch", json=body)
    assert response.status_code == 422
    read.assert_not_called()


@pytest.mark.parametrize("kind", ["signals", "indicators"])
def test_all_derived_batch_parameters_reach_service(kind):
    singular = kind[:-1]
    requests = [{f"{singular}_key": "ema_cross_20_100" if kind == "signals" else "ema", "parameters": {"span": 10}}]
    body = {"symbol": "SPY", "interval": "1d", kind: requests, "provider": "yahoo", "adjustment_kind": "raw",
            "start": "2020-01-01", "end": "2026-01-01", "limit": 1}
    with patch(f"strategy_studio.api.routes.market_data.fetch_{singular}_batch", return_value={}) as read:
        response = TestClient(create_app()).post(f"/api/market-data/{kind}/batch", json=body)
    assert response.status_code == 200
    assert read.call_args.kwargs == {"symbol": "SPY", "interval": "1d", f"{singular}_requests": requests,
        "provider_key": "yahoo", "adjustment_kind": "raw", "start": "2020-01-01", "end": "2026-01-01", "limit": 1}
