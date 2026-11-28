"""定投接口保留异常状态码，通过用例处理任务动作。"""
import pytest
from fastapi import HTTPException

from strategy_studio.api.routes import dca_pools as routes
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
