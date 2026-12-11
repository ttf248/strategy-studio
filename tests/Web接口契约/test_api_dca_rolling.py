from unittest.mock import patch
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from strategy_studio.api.routes.dca import market_router as router

app = FastAPI()
app.include_router(router)
client = TestClient(app)


def test_context_contract_uses_existing_parameters_without_chart_range():
    with patch("strategy_studio.api.routes.dca.get_dca_rolling_context", return_value={"status": "ready"}) as context:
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
    with patch("strategy_studio.api.routes.dca.stream_dca_rolling", return_value=events) as run:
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
    ("dca-rolling-context", {"symbol": "SPY", "start_step": "monthly"}),
    ("dca-rolling-context", {"symbol": "SPY", "opening_amount": 10000}),
    ("dca-rolling-context", {"symbol": "SPY", "opening_amount": 10000, "opening_return_pct": -100}),
    ("dca-rolling-context", {"symbol": "SPY", "opening_amount": 10000, "opening_return_pct": -10, "opening_cost": 10000, "opening_units": 100}),
    ("dca-rolling", {"symbol": "SPY", "fingerprint": "stale"})])
def test_invalid_inputs_rejected(path, body):
    assert client.post(f"/api/market-data/{path}", json=body).status_code == 422


def test_context_and_stream_forward_optional_opening_fields():
    with patch("strategy_studio.api.routes.dca.get_dca_rolling_context", return_value={"status": "ready"}) as ctx:
        res = client.post("/api/market-data/dca-rolling-context", json={
            "symbol": "SPY", "opening_amount": 20000, "opening_return_pct": -15.5,
        })
    assert res.status_code == 200
    assert float(ctx.call_args.kwargs["opening_amount"]) == 20000.0
    assert float(ctx.call_args.kwargs["opening_return_pct"]) == -15.5
    events = Events()
    with patch("strategy_studio.api.routes.dca.stream_dca_rolling", return_value=events) as run:
        res = client.post("/api/market-data/dca-rolling", json={
            "symbol": "SPY", "fingerprint": "a" * 64, "opening_cost": 15000, "opening_units": 120.5,
        })
    assert res.status_code == 200
    assert float(run.call_args.kwargs["opening_cost"]) == 15000.0
    assert float(run.call_args.kwargs["opening_units"]) == 120.5
    with patch("strategy_studio.api.routes.dca.get_dca_rolling_context", return_value={"status": "ready"}) as ctx_step:
        res_step = client.post("/api/market-data/dca-rolling-context", json={"symbol": "SPY", "start_step": "weekly"})
    assert res_step.status_code == 200
    assert ctx_step.call_args.kwargs["start_step"] == "weekly"


def test_stale_snapshot_is_clear_bad_request():
    with patch("strategy_studio.api.routes.dca.stream_dca_rolling", side_effect=ValueError("行情已变化")):
        response = client.post("/api/market-data/dca-rolling", json={"symbol": "SPY", "fingerprint": "a" * 64})
    assert response.status_code == 400
    assert "已变化" in response.json()["detail"]


def test_v10_extrema_and_metrics_are_preserved_in_cached_context_and_result_stream():
    point = dict(date="2021-06-01", return_pct=40, profit=4000, invested_amount=10000)
    window = dict(start_date="2020-01-02", end_date="2023-01-02", return_pct=10, profit=1000, invested_amount=10000, buy_count=36)
    data = dict(model_version="dca-rolling-v10", duration_rows=[dict(months=36, strategies=[dict(strategy="fixed",
        profit_distribution=dict(worst=-500, p10=0, p25=300, p50=1000, p75=2000, p90=3000, best=5000),
        recovery=dict(sample_count=10, recovered_count=8, unrecovered_count=2, recovery_rate_pct=80.0, p50_days=120.0),
        volatility=dict(annualized_volatility_pct=dict(mean=18.2, p50=17.5, p90=24.1)),
        extrema=dict(terminal={"highest_return": dict(value=10, window=window, point={**point, "date": window["end_date"], "return_pct": 10, "profit": 1000})},
                     path={"highest_return": dict(value=40, window=window, point=point)}))])])
    with patch("strategy_studio.api.routes.dca.get_dca_rolling_context", return_value={"status": "ready", "result": data}):
        context = client.post("/api/market-data/dca-rolling-context", json={"symbol": "SPY"}).json()
    assert context["result"] == data
    class ResultEvents(Events):
        def __iter__(self):
            yield {"type": "result", "data": data}
    with patch("strategy_studio.api.routes.dca.stream_dca_rolling", return_value=ResultEvents()):
        response = client.post("/api/market-data/dca-rolling", json={"symbol": "SPY", "fingerprint": "a" * 64})
    assert json.loads(response.text)["data"] == data
