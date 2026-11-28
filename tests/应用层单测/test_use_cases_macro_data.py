"""应用层 use_cases.macro_data 契约测试。"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_series_catalog() -> list[dict[str, Any]]:
        bag["series_catalog_called"] = True
        return [{"key": "cpi"}]

    def fake_chart_summary() -> dict[str, Any]:
        bag["chart_summary_called"] = True
        return {"cpi": {"last": 1.0}}

    def fake_points(**kwargs: Any) -> dict[str, Any]:
        bag["points"] = kwargs
        return {"points": [1, 2, 3]}

    from strategy_studio.application.use_cases import macro_data as macro_uc

    monkeypatch.setattr(macro_uc, "fetch_macro_series_catalog", fake_series_catalog)
    monkeypatch.setattr(macro_uc, "fetch_macro_chart_summary", fake_chart_summary)
    monkeypatch.setattr(macro_uc, "fetch_macro_points", fake_points)
    return bag


def test_workspace_combines_catalog_and_chart(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.macro_data import get_macro_workspace

    payload = get_macro_workspace()

    assert payload == {
        "series": [{"key": "cpi"}],
        "chart_summary": {"cpi": {"last": 1.0}},
    }
    assert captured["series_catalog_called"] is True
    assert captured["chart_summary_called"] is True


def test_get_macro_points_forwards_kwargs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.macro_data import get_macro_points

    payload = get_macro_points(
        series_key="cpi", start="2024-01-01", end="2024-12-31", limit=500
    )

    assert captured["points"] == {
        "series_key": "cpi",
        "start": "2024-01-01",
        "end": "2024-12-31",
        "limit": 500,
    }
    assert payload == {"points": [1, 2, 3]}