"""定投接口保留异常状态码，通过用例处理任务动作。"""
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from strategy_studio.api.routes import dca as routes
from strategy_studio.core.runtime_config import RuntimeConfig
from strategy_studio.domains.dca.errors import JobActiveError


@pytest.mark.parametrize("error,status", [
    (LookupError("missing"), 404),
    (JobActiveError("active"), 409),
    (ValueError("invalid"), 400),
])
def test_dca_pool_http_error_mapping(error, status):
    def fail():
        raise error
    with pytest.raises(HTTPException) as caught:
        routes.invoke(fail)
    assert caught.value.status_code == status
    assert caught.value.detail == str(error)


@pytest.mark.parametrize("action,status", [("cancel", "cancel_requested"), ("retry", "queued")])
def test_task_action_returns_application_snapshot(monkeypatch, action, status):
    payload = {"id": "job-one", "status": status}
    calls = []
    def run(job_id):
        calls.append(job_id)
        return payload
    monkeypatch.setattr(routes.service, action + "_job", run)
    assert getattr(routes, action)("job-one") == payload
    assert calls == ["job-one"]


def test_holding_review_requires_local_config_and_local_request(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(routes.portfolio_router)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50100))
    path = "/api/dca-pools/holding-review"
    monkeypatch.setattr(routes, "get_runtime_config", RuntimeConfig)
    assert client.get(path).status_code == 404
    monkeypatch.setattr(routes, "get_runtime_config", lambda: RuntimeConfig(dca_ledger_dir=str(tmp_path)))
    assert client.get(path, headers={"origin": "https://external.example"}).status_code == 403
    assert client.get(path, headers={"x-forwarded-host": "external.example"}).status_code == 403
    assert client.get(path, params={"horizon": 5}).status_code == 422
    monkeypatch.setattr(routes, "run_holding_review", lambda directory, **params: {"matched": directory == tmp_path, **params})
    response = client.get(path, params={"horizon": 24, "fee_bps": 5})
    assert response.json() == {"matched": True, "horizon": 24, "fee_bps": 5}
    assert response.headers["Cache-Control"] == "private, no-store"


def test_holding_review_curve_reuses_local_access_and_validates_options(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(routes.portfolio_router)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50100))
    path = "/api/dca-pools/holding-review/curve"
    monkeypatch.setattr(routes, "get_runtime_config", lambda: RuntimeConfig(dca_ledger_dir=str(tmp_path)))
    monkeypatch.setattr(routes, "run_holding_review_curve", lambda directory, **params: {"matched": directory == tmp_path, **params})
    params = {"start_date": "2024-01-01", "alternative": "monthly", "symbol": "QQQ"}
    assert client.get(path, params=params, headers={"origin": "https://external.example"}).status_code == 403
    assert client.get(path, params={**params, "alternative": "current"}).status_code == 422
    response = client.get(path, params=params)
    assert response.json() == {"matched": True, **params, "horizon": 18, "fee_bps": 0}
    assert response.headers["Cache-Control"] == "private, no-store"
