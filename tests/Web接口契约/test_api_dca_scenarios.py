from unittest.mock import patch
import asyncio
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect
import pytest

from strategy_studio.api.routes.market_data import router, post_dca_scenarios
from strategy_studio.application.use_cases.dca_scenarios import get_dca_scenarios
from strategy_studio.api.schemas import DcaScenarioRequestModel
from strategy_studio.api.compression import NegotiatedGZipMiddleware

app = FastAPI()
app.add_middleware(NegotiatedGZipMiddleware, minimum_size=1024)
app.include_router(router)
client = TestClient(app)
BODY = {"symbol": "SPY", "fingerprint": "a" * 64, "cost": 1000, "units": 10.5}


def test_context_and_simulation_defaults():
    with patch("strategy_studio.api.routes.market_data.get_dca_scenario_context", return_value={"price": 100}) as context:
        assert client.post("/api/market-data/dca-scenario-context", json={"symbol": "SPY"}).json() == {"price": 100}
    assert context.call_args.kwargs["ma_window"] == 250
    events = ({"type": "result", "data": {"scenarios": []}} for _ in range(1))
    with patch("strategy_studio.api.routes.market_data.stream_dca_scenarios", return_value=events) as simulate:
        response = client.post("/api/market-data/dca-scenarios", json=BODY)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        assert "content-encoding" not in response.headers
        assert response.json() == {"type": "result", "data": {"scenarios": []}}
    params = simulate.call_args.kwargs
    assert params["months"] == 12
    assert params["seed"] == 42
    assert "cash" not in params
    assert len(params["assumptions"]) == 4
    assert params["assumptions"][0]["return_pct"] == -40
    assert "start_date" not in params["parameters"]


@pytest.mark.parametrize("change", [{"units": 0}, {"cost": -1}, {"cost": 1.001}, {"cash": -1},
    {"units": 1.0000001}, {"months": 120}, {"seed": -1}, {"manual_volatility": 301},
    {"fingerprint": "invalid"}, {"assumptions": []}, {"model_version": "unknown"}])
def test_invalid_scenario_inputs(change):
    assert client.post("/api/market-data/dca-scenarios", json={**BODY, **change}).status_code == 422


@pytest.mark.parametrize("path_id", [-1, 200])
def test_details_reject_invalid_path(path_id):
    assert client.post("/api/market-data/dca-scenario-details", json={**BODY, "scenario": "fall", "strategy": "fixed", "path_id": path_id}).status_code == 422


def test_snapshot_mismatch_rejected_before_execution():
    request = DcaScenarioRequestModel(**BODY).model_dump()
    with patch("strategy_studio.application.use_cases.dca_scenarios._context", return_value=(
        {"fingerprint": "b" * 64, "model_version": "dca-scenario-v5"}, {}, None)), patch(
        "strategy_studio.application.use_cases.dca_scenarios.iterate_scenarios") as compute:
        with pytest.raises(ValueError, match="快照"):
            get_dca_scenarios(**request)
        compute.assert_not_called()


@pytest.mark.parametrize("change", [{"cash": 0}, {"parameters": {"funding_mode": "periodic"}}, {"model_version": "dca-scenario-v1"}])
def test_old_cash_model_is_rejected(change):
    assert client.post("/api/market-data/dca-scenarios", json={**BODY, **change}).status_code == 422


def test_details_pass_same_snapshot_seed_and_path():
    with patch("strategy_studio.api.routes.market_data.get_dca_scenarios", return_value={"path_id": 17}) as compute:
        response = client.post("/api/market-data/dca-scenario-details", json={**BODY, "scenario": "fall", "strategy": "danjuan", "path_id": 17})
    assert response.status_code == 200
    assert compute.call_args.kwargs["path_id"] == 17
    assert compute.call_args.kwargs["fingerprint"] == BODY["fingerprint"]
    assert compute.call_args.kwargs["seed"] == 42


def test_scenario_errors_have_explanation():
    with patch("strategy_studio.api.routes.market_data.stream_dca_scenarios", side_effect=ValueError("行情快照已变化")):
        response = client.post("/api/market-data/dca-scenarios", json=BODY)
    assert response.status_code == 400
    assert "快照" in response.json()["detail"]


def test_stream_reports_partial_progress_then_error_without_success():
    closed = []
    def events():
        try:
            yield {"type": "progress", "completed": 1, "total": 800, "stage": "大幅下跌"}
            raise ValueError("缺少有效成交量")
        finally:
            closed.append(True)
    with patch("strategy_studio.api.routes.market_data.stream_dca_scenarios", return_value=events()):
        response = client.post("/api/market-data/dca-scenarios", json=BODY)
    messages = [json.loads(line) for line in response.text.splitlines()]
    assert messages[0]["completed"] == 1
    assert messages[-1] == {"type": "error", "message": "缺少有效成交量"}
    assert all(message["type"] != "result" for message in messages)
    assert closed == [True]
    assert "no-transform" in response.headers["cache-control"]


@pytest.mark.parametrize("spec_version", ["2.0", "2.4"])
def test_disconnect_stops_iteration_and_closes_computation(spec_version):
    closed = []
    completed = []
    def events():
        try:
            for index in range(800):
                completed.append(index)
                yield {"type": "progress", "completed": index, "total": 800}
        finally:
            closed.append(True)
    with patch("strategy_studio.api.routes.market_data.stream_dca_scenarios", return_value=events()):
        response = post_dca_scenarios(DcaScenarioRequestModel(**BODY))
    async def disconnect():
        disconnected = asyncio.Event()
        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}
        async def send(message):
            if message["type"] == "http.response.body":
                if spec_version == "2.4":
                    raise OSError("客户端已关闭连接")
                disconnected.set()
        try:
            await response({"type": "http", "asgi": {"spec_version": spec_version}}, receive, send)
        except ClientDisconnect:
            pass
    asyncio.run(disconnect())
    assert len(completed) < 5
    # 保留 response 引用，清理不能依赖垃圾回收。
    assert closed == [True]
