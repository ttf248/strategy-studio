import pytest
from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app


@pytest.mark.parametrize("accept,compressed", [
    ("gzip", True), ("gzip, br", True), ("GZIP; q=0.5", True), ("*;q=0.5", True),
    ("identity", False), ("gzip;q=0", False), ("gzip;q=0, *;q=1", False),
    ("gzip;q=invalid", False), ("gzip;q=2", False),
])
def test_compression_preserves_json_and_respects_encoding_weights(accept, compressed):
    app = create_app()
    payload = {"items": [{"symbol": "510300.SS", "price": index / 10} for index in range(500)]}
    @app.get("/__compression_probe")
    def probe():
        return payload
    response = TestClient(app).get("/__compression_probe", headers={"Accept-Encoding": accept})
    assert response.status_code == 200
    assert response.json() == payload
    assert response.headers.get("content-encoding") == ("gzip" if compressed else None)
    assert "Accept-Encoding" in response.headers["vary"]


def test_small_response_is_not_compressed():
    response = TestClient(create_app()).get("/health", headers={"Accept-Encoding": "gzip"})
    assert response.json() == {"status": "ok"}
    assert "content-encoding" not in response.headers
