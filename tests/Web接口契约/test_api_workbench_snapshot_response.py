import json

from fastapi import FastAPI
from starlette.responses import JSONResponse, Response

from strategy_studio.api.routes import dashboard as platform_routes


def test_workbench_snapshot_reuses_serialized_bytes_for_same_payload(monkeypatch):
    payload = {
        "stats": {"instrument_count": 12, "total_bars": 3456},
        "coverages": [],
        "backtest_coverages": [],
        "ingestion_jobs": [],
        "jobs": [{"id": 7, "status": "running"}],
        "backtest_summary": {"running": 1},
        "reports": [],
        "report_summary": {"total": 0},
        "templates": [],
        "strategy_capabilities": [],
        "header_summary": {"generated_at": "2026-10-28 19:30:00"},
    }
    current_payload = {"value": payload}
    serialization_calls = []
    adapter = platform_routes._WORKBENCH_SNAPSHOT_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    monkeypatch.setattr(
        platform_routes,
        "_WORKBENCH_SNAPSHOT_RESPONSE_ADAPTER",
        _CountingAdapter(),
    )
    monkeypatch.setattr(
        platform_routes,
        "fetch_workbench_snapshot",
        lambda **_kwargs: current_payload["value"],
    )

    response = platform_routes.get_workbench_snapshot()
    repeated_response = platform_routes.get_workbench_snapshot()

    assert isinstance(response, Response)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert repeated_response.body == response.body
    assert len(serialization_calls) == 1
    assert json.loads(response.body) == payload

    current_payload["value"] = {
        **payload,
        "header_summary": {"generated_at": "2026-10-28 19:30:05"},
    }
    refreshed_response = platform_routes.get_workbench_snapshot()
    assert refreshed_response.body != response.body
    assert json.loads(refreshed_response.body)["header_summary"]["generated_at"] == "2026-10-28 19:30:05"
    assert len(serialization_calls) == 2

    app = FastAPI()
    app.include_router(platform_routes.router)
    schema = app.openapi()["paths"]["/api/workbench/snapshot"]["get"]["responses"]["200"]
    object_schema = schema["content"]["application/json"]["schema"]
    assert object_schema["type"] == "object"
    assert object_schema["additionalProperties"] is True
