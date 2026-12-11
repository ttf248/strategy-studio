"""use_cases.workbench / use_cases.search 契约测试。"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_workbench(**kwargs: Any) -> dict[str, Any]:
        bag["workbench"] = kwargs
        return {"compact": True, "size": 1}

    def fake_search(**kwargs: Any) -> dict[str, Any]:
        bag["search"] = kwargs
        return {"q": kwargs.get("q"), "results": []}

    from strategy_studio.application.use_cases import workbench as workbench_uc
    from strategy_studio.application.use_cases import search as search_uc

    monkeypatch.setattr(workbench_uc, "fetch_workbench_snapshot", fake_workbench)
    monkeypatch.setattr(search_uc, "search", fake_search)
    return bag


def test_workbench_snapshot_forwards_kwargs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.workbench import get_workbench_snapshot

    payload = get_workbench_snapshot(
        coverage_limit=10,
        job_limit=20,
        report_limit=20,
        template_limit=80,
        compact=True,
    )

    assert captured["workbench"] == {
        "coverage_limit": 10,
        "job_limit": 20,
        "report_limit": 20,
        "template_limit": 80,
        "compact": True,
    }
    assert payload == {"compact": True, "size": 1}


def test_search_forwards_kwargs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.search import search

    payload = search(q="spy", limit=5)

    assert captured["search"] == {"q": "spy", "limit": 5}
    assert payload == {"q": "spy", "results": []}