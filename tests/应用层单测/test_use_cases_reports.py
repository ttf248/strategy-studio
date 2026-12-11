"""应用层 use_cases.reports 的契约测试。

目标：验证薄包装层参数透传、过滤项排序稳定、避免悄悄改写。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_fetch_reports(**kwargs: Any) -> list[dict[str, Any]]:
        bag["fetch_reports"] = kwargs
        return [{"id": 1, "title": "fake"}]

    def fake_fetch_report_detail(report_id: int) -> dict[str, Any] | None:
        bag.setdefault("detail_ids", []).append(report_id)
        if report_id < 0:
            return None
        return {"id": report_id, "title": "detail"}

    from strategy_studio.application.use_cases import reports as reports_uc

    monkeypatch.setattr(reports_uc, "fetch_reports", fake_fetch_reports)
    monkeypatch.setattr(reports_uc, "fetch_report_detail", fake_fetch_report_detail)
    return bag


def test_list_reports_passes_all_filters(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import list_reports

    rows = list_reports(
        limit=20,
        sort="latest",
        order="desc",
        search="spy",
        favorite_only=True,
        principal_key="owner",
        symbol="SPY",
        interval="1d",
        experiment_id=3,
    )

    assert captured["fetch_reports"] == {
        "limit": 20,
        "sort": "latest",
        "order": "desc",
        "search": "spy",
        "favorite_only": True,
        "principal_key": "owner",
        "symbol": "SPY",
        "interval": "1d",
        "experiment_id": 3,
    }
    assert rows == [{"id": 1, "title": "fake"}]


def test_get_report_detail_forwards_id(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import get_report_detail

    payload = get_report_detail(report_id=42)

    assert captured["detail_ids"] == [42]
    assert payload == {"id": 42, "title": "detail"}


def test_get_report_detail_returns_none_for_missing(captured: dict[str, Any]) -> None:
    """保持 domain 行为：detail 不存在时返回 ``None``，由调用方判 404。"""

    from strategy_studio.application.use_cases.reports import get_report_detail

    payload = get_report_detail(report_id=-1)
    assert payload is None