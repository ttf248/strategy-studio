"""应用层 use_cases.portfolio 契约测试。

目标：验证 ``build_portfolio_snapshot`` 薄包装 keyword-only 透传，
让 ``api/routes/platform_ops.py`` 不再直接 import
``domains.portfolio.snapshot``。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_build(*args: Any, **kwargs: Any) -> dict[str, Any]:
        bag["build"] = {"args": args, "kwargs": kwargs}
        return {
            "principal": "default",
            "equity": 100000.0,
            "focus_report_id": kwargs.get("focus_report_id"),
        }

    from strategy_studio.application.use_cases import portfolio as portfolio_uc

    monkeypatch.setattr(portfolio_uc, "build_portfolio_snapshot", fake_build)
    return bag


def test_build_portfolio_snapshot_default(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.portfolio import build_portfolio_snapshot

    out = build_portfolio_snapshot()

    assert captured["build"] == {"args": (), "kwargs": {}}
    assert out["principal"] == "default"
    assert out["focus_report_id"] is None


def test_build_portfolio_snapshot_with_focus(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.portfolio import build_portfolio_snapshot

    out = build_portfolio_snapshot(focus_report_id=42)

    assert captured["build"] == {"args": (), "kwargs": {"focus_report_id": 42}}
    assert out["focus_report_id"] == 42