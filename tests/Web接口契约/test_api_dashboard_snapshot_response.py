import json

from fastapi import FastAPI
from starlette.responses import JSONResponse, Response

from strategy_studio.api.routes import dashboard as platform_routes


def test_dashboard_snapshot_reuses_serialized_bytes_for_same_payload(monkeypatch):
    payload = {
        "stats": {"instrument_count": 12},
        "jobs": [{"id": 9, "status": "running"}],
        "ingestion_jobs": [],
        "reports": [],
        "header_summary": {"generated_at": "2026-10-28 19:35:00"},
    }
    current_payload = {"value": payload}
    serialization_calls = []
    forwarded = []
    adapter = platform_routes._DASHBOARD_SNAPSHOT_RESPONSE_ADAPTER

    class _CountingAdapter:
        def dump_json(self, value):
            serialization_calls.append(value)
            return adapter.dump_json(value)

    def fake_fetch(*, job_limit, report_limit):
        forwarded.append((job_limit, report_limit))
        return current_payload["value"]

    monkeypatch.setattr(
        platform_routes,
        "_DASHBOARD_SNAPSHOT_RESPONSE_ADAPTER",
        _CountingAdapter(),
    )
    monkeypatch.setattr(platform_routes, "fetch_dashboard_snapshot", fake_fetch)

    response = platform_routes.get_dashboard_snapshot(job_limit=4, report_limit=3)
    repeated_response = platform_routes.get_dashboard_snapshot(job_limit=4, report_limit=3)

    assert isinstance(response, Response)
    assert response.media_type == "application/json"
    assert response.body == JSONResponse(content=payload).body
    assert repeated_response.body == response.body
    assert len(serialization_calls) == 1
    assert forwarded == [(4, 3), (4, 3)]
    assert json.loads(response.body) == payload

    current_payload["value"] = {
        **payload,
        "header_summary": {"generated_at": "2026-10-28 19:35:15"},
    }
    refreshed_response = platform_routes.get_dashboard_snapshot(job_limit=4, report_limit=3)
    assert json.loads(refreshed_response.body)["header_summary"]["generated_at"] == "2026-10-28 19:35:15"
    assert len(serialization_calls) == 2

    app = FastAPI()
    app.include_router(platform_routes.router)
    schema = app.openapi()["paths"]["/api/dashboard/snapshot"]["get"]["responses"]["200"]
    object_schema = schema["content"]["application/json"]["schema"]
    assert object_schema["type"] == "object"
    assert object_schema["additionalProperties"] is True
