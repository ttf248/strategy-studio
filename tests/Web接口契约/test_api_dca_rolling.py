from unittest.mock import patch
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from strategy_studio.api.routes.market_data import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)


def test_context_contract_uses_existing_parameters_without_chart_range():
    with patch("strategy_studio.api.routes.market_data.get_dca_rolling_context", return_value={"status": "ready"}) as context:
        response = client.post("/api/market-data/dca-rolling-context", json={"symbol": "SPY", "fee_rate_bps": 8})
    assert response.status_code == 200
    assert context.call_args.kwargs["fee_rate_bps"] == 8
    assert "start_date" not in context.call_args.kwargs
    assert context.call_args.kwargs["base_quantity"] is None


class Events:
    def __init__(self):
        self.closed = False
    def __iter__(self):
        yield {"type": "progress", "completed": 1, "total": 2, "stage": "computing",
               "progress_pct": 65.3, "remaining_ms": 12000, "elapsed_ms": 5000}
        yield {"type": "result", "data": {"future_profit_guaranteed": False}}
    def close(self):
        self.closed = True


def test_stream_contract_and_cleanup():
    events = Events()
    with patch("strategy_studio.api.routes.market_data.stream_dca_rolling", return_value=events) as run:
        response = client.post("/api/market-data/dca-rolling", json={"symbol": "SPY", "fingerprint": "a" * 64})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert response.headers["x-accel-buffering"] == "no"
    assert [json.loads(line)["type"] for line in response.text.splitlines()] == ["progress", "result"]
    progress = json.loads(response.text.splitlines()[0])
    assert progress["progress_pct"] == 65.3 and progress["remaining_ms"] == 12000
    assert run.call_args.kwargs["automatic"] is False
    assert events.closed


@pytest.mark.parametrize("path,body", [("dca-rolling-context", {"symbol": ""}),
    ("dca-rolling-context", {"symbol": "SPY", "frequency": "daily"}),
    ("dca-rolling-context", {"symbol": "SPY", "minimum_fee": -1}),
    ("dca-rolling", {"symbol": "SPY", "fingerprint": "stale"})])
def test_invalid_inputs_rejected(path, body):
    assert client.post(f"/api/market-data/{path}", json=body).status_code == 422


def test_stale_snapshot_is_clear_bad_request():
    with patch("strategy_studio.api.routes.market_data.stream_dca_rolling", side_effect=ValueError("行情已变化")):
        response = client.post("/api/market-data/dca-rolling", json={"symbol": "SPY", "fingerprint": "a" * 64})
    assert response.status_code == 400
    assert "已变化" in response.json()["detail"]


def test_v9_extrema_are_preserved_in_cached_context_and_result_stream():
    point = dict(date="2021-06-01", return_pct=40, profit=4000, invested_amount=10000)
    window = dict(start_date="2020-01-02", end_date="2023-01-02", return_pct=10, profit=1000, invested_amount=10000, buy_count=36)
    data = dict(model_version="dca-rolling-v9", duration_rows=[dict(months=36, strategies=[dict(strategy="fixed",
        extrema=dict(terminal={"highest_return": dict(value=10, window=window, point={**point, "date": window["end_date"], "return_pct": 10, "profit": 1000})},
                     path={"highest_return": dict(value=40, window=window, point=point)}))])])
    with patch("strategy_studio.api.routes.market_data.get_dca_rolling_context", return_value={"status": "ready", "result": data}):
        context = client.post("/api/market-data/dca-rolling-context", json={"symbol": "SPY"}).json()
    assert context["result"] == data
    class ResultEvents(Events):
        def __iter__(self):
            yield {"type": "result", "data": data}
    with patch("strategy_studio.api.routes.market_data.stream_dca_rolling", return_value=ResultEvents()):
        response = client.post("/api/market-data/dca-rolling", json={"symbol": "SPY", "fingerprint": "a" * 64})
    assert json.loads(response.text)["data"] == data
