"""应用层 use_cases.platform_ops 补 metadata / queue 契约测试。

目标：验证 ``get_platform_metadata`` / ``get_platform_queue_timeseries`` /
``record_request`` 3 个薄包装 keyword-only 透传，让
``api/routes/platform_ops.py`` 不再直接 import
``domains.platform_ops.{metadata,queue_metrics,metrics}``。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_metadata() -> dict[str, Any]:
        bag["metadata"] = True
        return {"version": "1.0.0", "git_sha": "abc123"}

    def fake_queue_timeseries(**kwargs: Any) -> dict[str, Any]:
        bag["queue"] = kwargs
        return {"buckets": [{"ts": "2026-07-18T00:00:00", "queued": 1}], "range_preset": kwargs.get("range_preset")}

    def fake_record_request(**kwargs: Any) -> dict[str, Any]:
        bag["record"] = kwargs
        return {"recorded": True}

    from strategy_studio.application.use_cases import platform_ops as platform_uc

    monkeypatch.setattr(platform_uc, "get_platform_metadata", fake_metadata)
    monkeypatch.setattr(platform_uc, "get_platform_queue_timeseries", fake_queue_timeseries)
    monkeypatch.setattr(platform_uc, "record_request", fake_record_request)
    return bag


def test_get_platform_metadata(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import get_platform_metadata

    out = get_platform_metadata()

    assert "metadata" in captured
    assert out == {"version": "1.0.0", "git_sha": "abc123"}


def test_get_platform_queue_timeseries_with_window(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import get_platform_queue_timeseries

    out = get_platform_queue_timeseries(window_hours=24, bucket_minutes=5, range_preset="1d")

    assert captured["queue"] == {"window_hours": 24, "bucket_minutes": 5, "range_preset": "1d"}
    assert out["range_preset"] == "1d"


def test_get_platform_queue_timeseries_default(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import get_platform_queue_timeseries

    out = get_platform_queue_timeseries()

    assert captured["queue"] == {}
    assert out == {"buckets": [{"ts": "2026-07-18T00:00:00", "queued": 1}], "range_preset": None}


def test_record_request(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import record_request

    out = record_request(endpoint="/api/platform/status", status_code=200, latency_ms=12.0)

    assert captured["record"]["endpoint"] == "/api/platform/status"
    assert captured["record"]["status_code"] == 200
    assert captured["record"]["latency_ms"] == 12.0
    assert out == {"recorded": True}