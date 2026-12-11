from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app


def test_http_only_app_never_starts_background_components_or_connects_database():
    with (
        patch("strategy_studio.application.tasks.dca_pool_worker.PoolWorker.start") as worker,
        patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("unexpected database access")),
        TestClient(create_app()) as client,
    ):
        assert client.get("/health").json() == {"status": "ok"}
    worker.assert_not_called()


def test_explicit_host_owns_start_and_stop():
    runtime = Mock()
    with TestClient(create_app(runtime)) as client:
        runtime.start.assert_called_once_with()
        runtime.stop.assert_not_called()
        assert client.get("/health").status_code == 200
    runtime.stop.assert_called_once_with()
