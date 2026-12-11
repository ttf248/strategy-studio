import hashlib
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app
from strategy_studio.modules import resolve_module_graph


def test_full_openapi_matches_pre_split_endpoint_set():
    paths = create_app(module_graph=resolve_module_graph()).openapi()["paths"]
    assert list(paths.pop("/api/runtime/capabilities")) == ["get"]
    assert sum(map(len, paths.values())) == 136
    canonical = json.dumps({path: sorted(methods) for path, methods in paths.items()}, sort_keys=True)
    assert hashlib.sha256(canonical.encode()).hexdigest() == "8f37d182926ad525935acaae1284b4178a797d5dbe254f7adfe961203380b21d"


def test_dca_only_registers_dependencies_and_diagnoses_disabled_routes():
    graph = resolve_module_graph(cli_profile="dca-only")
    app = create_app(module_graph=graph)
    paths = app.openapi()["paths"]
    assert {"/api/dca-pools/jobs", "/api/market-data/dca-comparison",
            "/api/market-data/bars", "/api/symbol-pools"} <= paths.keys()
    with TestClient(app) as client:
        assert client.get("/api/runtime/capabilities").json() == graph.to_capabilities_payload()
        for path, module in (
            ("/api/backtests", "backtests"), ("/api/signals/segments/search", "signals"),
            ("/api/templates", "strategies"), ("/api/reports", "reports"),
            ("/api/market-data/signals/batch", "signals"), ("/api/market-data/instruments/SPY/reports", "reports"),
        ):
            response = client.get(path)
            assert response.status_code == 503
            assert response.headers["X-Strategy-Studio-Module-Disabled"] == module
            assert response.headers["Cache-Control"] == "no-store"
            assert response.json()["code"] == "MODULE_DISABLED"
        assert client.get("/api/does-not-exist").status_code == 404


def test_report_viewer_cannot_queue_market_data_sync():
    app = create_app(module_graph=resolve_module_graph(cli_profile="report-viewer"))
    response = TestClient(app).post("/api/market-data/sync", json={"symbol": "SPY"})
    assert response.status_code == 503
    assert response.json()["code"] == "WORKER_DISABLED"


def test_dashboard_only_skips_unloaded_domain_queries():
    app = create_app(module_graph=resolve_module_graph(cli_modules="dashboard"))
    client = TestClient(app)
    with patch("strategy_studio.domains.search.open_session") as session:
        result = client.get("/api/search?q=SPY").json()
        assert all(not rows for rows in result["categories"].values())
        session.return_value.__enter__.return_value.scalars.assert_not_called()
    assert client.get("/api/dashboard/snapshot").json()["jobs"] == []
