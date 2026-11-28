"""应用层 use_cases.platform_ops 契约测试。

目标：保证 ``strategy_studio.application.use_cases.platform_ops`` 把
``strategy_studio.domains.platform_ops`` 的核心读取函数薄包装一层，
供 CLI 与 API 路由共用。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_status(**kwargs: Any) -> dict[str, Any]:
        bag["status_kwargs"] = kwargs
        return {"api": {"status": "ok"}}

    def fake_health() -> dict[str, Any]:
        bag["health_called"] = True
        return {"status": "ok", "summary": {"total": 1}}

    from strategy_studio.application.use_cases import platform_ops as platform_uc

    monkeypatch.setattr(platform_uc, "get_platform_status", fake_status)
    monkeypatch.setattr(platform_uc, "get_platform_health_check", fake_health)
    return bag


def test_get_platform_status_forwards_kwargs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import get_platform_status

    payload = get_platform_status(include_diagnostics=True)

    assert captured["status_kwargs"] == {"include_diagnostics": True}
    assert payload == {"api": {"status": "ok"}}


def test_get_platform_health_check_passes_through(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import get_platform_health_check

    payload = get_platform_health_check()

    assert payload == {"status": "ok", "summary": {"total": 1}}
    assert captured["health_called"] is True