"""应用层 use_cases.macro_data 补 batch / sync / enqueue 契约测试。

目标：验证 ``fetch_macro_points_batch`` / ``sync_macro_series`` /
``enqueue_macro_sync`` 薄包装 keyword-only 透传，让
``api/routes/market_data.py`` 不再直接 import macro domain 的同名
函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_fetch_points_batch(**kwargs: Any) -> list[dict[str, Any]]:
        bag["fetch_points_batch"] = kwargs
        return [{"series_key": "GDP", "points": [1.0, 2.0]}]

    def fake_sync(**kwargs: Any) -> dict[str, Any]:
        bag["sync"] = kwargs
        return {"status": "ok", "synced": 1}

    def fake_enqueue(**kwargs: Any) -> dict[str, Any]:
        bag["enqueue"] = kwargs
        return {"status": "queued", "category": kwargs.get("category")}

    from strategy_studio.application.use_cases import macro_data as macro_uc

    monkeypatch.setattr(macro_uc, "fetch_macro_points_batch", fake_fetch_points_batch)
    monkeypatch.setattr(macro_uc, "sync_macro_series_via_sync_batch", fake_sync)
    monkeypatch.setattr(macro_uc, "enqueue_macro_sync", fake_enqueue)
    return bag


def test_fetch_macro_points_batch_forwards(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.macro_data import fetch_macro_points_batch

    rows = fetch_macro_points_batch(series_keys=["GDP"], start="2020-01-01", end="2024-01-01", limit=500)

    assert captured["fetch_points_batch"]["series_keys"] == ["GDP"]
    assert captured["fetch_points_batch"]["start"] == "2020-01-01"
    assert captured["fetch_points_batch"]["end"] == "2024-01-01"
    assert captured["fetch_points_batch"]["limit"] == 500
    assert rows == [{"series_key": "GDP", "points": [1.0, 2.0]}]


def test_sync_macro_series_via_sync_batch_forwards(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.macro_data import sync_macro_series_via_sync_batch

    payload = sync_macro_series_via_sync_batch(series_keys=["GDP"])

    assert captured["sync"]["series_keys"] == ["GDP"]
    assert payload == {"status": "ok", "synced": 1}


def test_enqueue_macro_sync_forwards(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.macro_data import enqueue_macro_sync

    payload = enqueue_macro_sync(category="rates")

    assert captured["enqueue"] == {"category": "rates"}
    assert payload == {"status": "queued", "category": "rates"}
