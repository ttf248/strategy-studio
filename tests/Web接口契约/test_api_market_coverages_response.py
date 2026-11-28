import json

from fastapi import FastAPI
from starlette.responses import JSONResponse, Response

from strategy_studio.api.routes import market_data


def test_market_coverages_response_serializes_json_safe_payload_directly(monkeypatch):
    payload = [
        {
            "symbol": "510300.SS",
            "name": "沪深300",
            "exchange": "SSE",
            "interval": "1d",
            "bar_count": 123456,
            "start_time": "2010-01-04T00:00:00",
            "end_time": "2026-10-27T00:00:00",
            "last_ingested_at": None,
            "market_data_provider": "yahoo",
            "market_data_adjustment_kind": "raw",
            "backtest_source_kind": "market_data_series",
            "series_id": 7,
        }
    ]
    current_payload = {"value": payload}
    serialization_calls = []
    adapter = market_data._COVERAGES_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    monkeypatch.setattr(market_data, "_COVERAGES_RESPONSE_ADAPTER", _CountingAdapter())
    monkeypatch.setattr(
        market_data.market_data_use_cases,
        "list_coverages",
        lambda: current_payload["value"],
    )

    response = market_data.get_coverages()
    repeated_response = market_data.get_coverages()

    assert isinstance(response, Response)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert repeated_response.body == response.body
    assert len(serialization_calls) == 1
    assert json.loads(response.body) == payload

    current_payload["value"] = list(payload)
    refreshed_response = market_data.get_coverages()
    assert refreshed_response.body == response.body
    assert len(serialization_calls) == 2

    app = FastAPI()
    app.include_router(market_data.router)
    schema = app.openapi()["paths"]["/api/market-data/coverages"]["get"]["responses"]["200"]
    array_schema = schema["content"]["application/json"]["schema"]
    assert array_schema["type"] == "array"
    assert array_schema["items"]["additionalProperties"] is True
