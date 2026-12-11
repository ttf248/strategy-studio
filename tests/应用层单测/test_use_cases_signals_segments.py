"""应用层 use_cases.signals_segments 契约测试。

目标：验证 ``fetch_signal_segment_options`` /
``fetch_signal_segment_search`` / ``fetch_signal_segment_equity`` /
``fetch_signal_segment_trades`` 4 个薄包装 keyword-only 透传，
让 ``api/routes/platform_ops.py`` 不再直接 import
``strategy_studio.domains.signals.query_api`` 的同名函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_options() -> dict[str, Any]:
        bag["options"] = True
        return {"kinds": ["entry", "exit"], "default_kind": "entry"}

    def fake_search(payload: dict[str, Any]) -> dict[str, Any]:
        bag["search"] = payload
        return {"rows": [{"signal_id": 1, "symbol": "SPY"}], "stale": False}

    def fake_equity(payload: dict[str, Any]) -> dict[str, Any]:
        bag["equity"] = payload
        return {"curve": [{"t": "2024-01-02", "v": 1.0}], "stale": False}

    def fake_trades(payload: dict[str, Any]) -> dict[str, Any]:
        bag["trades"] = payload
        return {"rows": [{"ts": "2024-01-02", "side": "buy"}], "stale": False}

    from strategy_studio.application.use_cases import signals_segments as seg_uc

    monkeypatch.setattr(seg_uc, "_domain_fetch_options", fake_options)
    monkeypatch.setattr(seg_uc, "_domain_fetch_search", fake_search)
    monkeypatch.setattr(seg_uc, "_domain_fetch_equity", fake_equity)
    monkeypatch.setattr(seg_uc, "_domain_fetch_trades", fake_trades)
    return bag


def test_fetch_signal_segment_options(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signals_segments import fetch_signal_segment_options

    out = fetch_signal_segment_options()

    assert "options" in captured
    assert out == {"kinds": ["entry", "exit"], "default_kind": "entry"}


def test_fetch_signal_segment_search(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signals_segments import fetch_signal_segment_search

    out = fetch_signal_segment_search(symbol="SPY", limit=50)

    assert captured["search"] == {"symbol": "SPY", "limit": 50}
    assert out["rows"][0]["symbol"] == "SPY"


def test_fetch_signal_segment_equity(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signals_segments import fetch_signal_segment_equity

    out = fetch_signal_segment_equity(signal_id=1)

    assert captured["equity"] == {"signal_id": 1}
    assert out["curve"][0]["v"] == 1.0


def test_fetch_signal_segment_trades(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signals_segments import fetch_signal_segment_trades

    out = fetch_signal_segment_trades(signal_id=2, limit=10)

    assert captured["trades"] == {"signal_id": 2, "limit": 10}
    assert out["rows"][0]["side"] == "buy"
