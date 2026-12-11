import json

from fastapi import FastAPI
from starlette.responses import JSONResponse, Response

from strategy_studio.api.routes import market_data


def test_market_instruments_reuses_serialized_bytes_and_refreshes_new_payload(monkeypatch):
    payload = [
        {
            "symbol": "510300.SS",
            "name": "沪深300",
            "exchange": "SSE",
            "intervals": ["1d", "1wk"],
            "last_end_time": "2026-10-28 00:00:00",
        }
    ]
    current_payload = {"value": payload}
    serialization_calls = []
    adapter = market_data._INSTRUMENTS_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    monkeypatch.setattr(market_data, "_INSTRUMENTS_RESPONSE_ADAPTER", _CountingAdapter())
    monkeypatch.setattr(
        market_data.market_data_use_cases,
        "list_instruments",
        lambda: current_payload["value"],
    )

    response = market_data.get_instruments()
    repeated_response = market_data.get_instruments()

    assert isinstance(response, Response)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert repeated_response.body == response.body
    assert len(serialization_calls) == 1
    assert json.loads(response.body) == payload

    current_payload["value"] = [{**payload[0], "name": "沪深300指数"}]
    refreshed_response = market_data.get_instruments()
    assert refreshed_response.body != response.body
    assert json.loads(refreshed_response.body)[0]["name"] == "沪深300指数"
    assert len(serialization_calls) == 2

    app = FastAPI()
    app.include_router(market_data.router)
    schema = app.openapi()["paths"]["/api/market-data/instruments"]["get"]["responses"]["200"]
    array_schema = schema["content"]["application/json"]["schema"]
    assert array_schema["type"] == "array"
    assert array_schema["items"]["additionalProperties"] is True
