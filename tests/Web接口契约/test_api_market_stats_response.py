import json

from fastapi import FastAPI
from starlette.responses import JSONResponse

from strategy_studio.api.routes import market_data


def test_market_stats_response_serializes_json_safe_payload_directly(monkeypatch):
    payload = {
        "instrument_count": 2,
        "coverages": [
            {"symbol": "510300.SS", "name": "沪深300", "bar_count": 123456, "series_id": 7},
            {"symbol": "SPY", "name": "SPDR S&P 500", "bar_count": 789, "series_id": 8},
        ],
        "recent_sync_runs": None,
    }
    monkeypatch.setattr(market_data.market_data_use_cases, "get_market_data_stats", lambda: payload)

    response = market_data.get_market_stats()

    assert isinstance(response, JSONResponse)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert json.loads(response.body) == payload

    app = FastAPI()
    app.include_router(market_data.router)
    schema = app.openapi()["paths"]["/api/market-data/stats"]["get"]["responses"]["200"]
    assert schema["content"]["application/json"]["schema"]["type"] == "object"
    assert schema["content"]["application/json"]["schema"]["additionalProperties"] is True
