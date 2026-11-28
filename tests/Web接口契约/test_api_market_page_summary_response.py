import json

from fastapi import FastAPI
from starlette.responses import JSONResponse, Response

from strategy_studio.api.routes import market_data


def test_market_page_summary_response_serializes_json_safe_payload_directly(monkeypatch):
    payload = {
        "instrument_count": 2,
        "total_bars": 123456,
        "coverages": [
            {"symbol": "510300.SS", "interval": "1d", "bar_count": 123456},
            {"symbol": "SPY", "interval": "1d", "bar_count": 789},
        ],
        "header_summary": {"source": "本地行情", "last_ingested_at": None},
        "management_overview": {"market_counts": {"CN": 1, "US": 1}},
    }
    current_payload = {"value": payload}
    serialization_calls = []
    adapter = market_data._PAGE_SUMMARY_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    monkeypatch.setattr(market_data, "_PAGE_SUMMARY_RESPONSE_ADAPTER", _CountingAdapter())
    monkeypatch.setattr(
        market_data.market_data_use_cases,
        "get_market_data_page_summary",
        lambda: current_payload["value"],
    )

    response = market_data.get_market_page_summary()
    repeated_response = market_data.get_market_page_summary()

    assert isinstance(response, Response)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert repeated_response.body == response.body
    assert len(serialization_calls) == 1
    assert json.loads(response.body) == payload

    current_payload["value"] = dict(payload)
    refreshed_response = market_data.get_market_page_summary()
    assert refreshed_response.body == response.body
    assert len(serialization_calls) == 2

    app = FastAPI()
    app.include_router(market_data.router)
    schema = app.openapi()["paths"]["/api/market-data/page-summary"]["get"]["responses"]["200"]
    assert schema["content"]["application/json"]["schema"]["type"] == "object"
    assert schema["content"]["application/json"]["schema"]["additionalProperties"] is True
