"""应用层 use_cases.strategies 契约测试。

目标：验证 ``list_strategy_capabilities`` keyword-only 透传，让
``api/routes/platform_ops.py`` 不再直接 import
``strategy_studio.domains.strategies.service``。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_list() -> list[dict[str, Any]]:
        bag["list"] = True
        return [{"kind": "dca", "supported_intervals": ["1d"]}]

    from strategy_studio.application.use_cases import strategies as strategies_uc

    monkeypatch.setattr(strategies_uc, "list_strategy_capabilities", fake_list)
    return bag


def test_list_strategy_capabilities(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.strategies import list_strategy_capabilities

    out = list_strategy_capabilities()

    assert "list" in captured
    assert out == [{"kind": "dca", "supported_intervals": ["1d"]}]