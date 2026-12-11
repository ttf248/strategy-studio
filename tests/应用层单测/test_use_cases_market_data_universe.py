"""应用层 use_cases.market_data 补 universe 契约测试。

目标：验证 ``list_market_universe_entries`` / ``count_market_universe_entries`` /
``get_market_universe_freshness`` / ``list_all_market_freshness`` /
``run_market_universe_refresh`` 5 个薄包装 keyword-only 透传，让
``api/routes/market_data.py`` 不再直接 import universe_service。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def make_positional_capture(key: str, default_return: Any = None):
        def fake(*args: Any, **kwargs: Any) -> Any:
            bag[key] = {"args": args, "kwargs": kwargs}
            return default_return
        return fake

    def make_capture(key: str, default_return: Any = None):
        def fake(**kwargs: Any) -> Any:
            bag[key] = kwargs
            return default_return
        return fake

    from strategy_studio.application.use_cases import market_data as md_uc

    monkeypatch.setattr(md_uc, "list_market_universe_entries", make_positional_capture("entries", []))
    monkeypatch.setattr(md_uc, "count_market_universe_entries", make_positional_capture("count", 0))
    monkeypatch.setattr(md_uc, "get_market_universe_freshness", make_positional_capture("freshness", {"market": "US", "stale": False}))
    monkeypatch.setattr(md_uc, "list_all_market_freshness", make_capture("all_fresh", [{"market": "US"}]))
    monkeypatch.setattr(md_uc, "run_market_universe_refresh", make_capture("refresh", {"status": "ok"}))
    return bag


def test_list_market_universe_entries(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import list_market_universe_entries

    out = list_market_universe_entries("US", limit=50, offset=0)

    assert captured["entries"]["args"] == ("US",)
    assert captured["entries"]["kwargs"] == {"limit": 50, "offset": 0}
    assert out == []


def test_count_market_universe_entries(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import count_market_universe_entries

    out = count_market_universe_entries("US")

    assert captured["count"]["args"] == ("US",)
    assert out == 0


def test_get_market_universe_freshness(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import get_market_universe_freshness

    out = get_market_universe_freshness("US")

    assert captured["freshness"]["args"] == ("US",)
    assert out == {"market": "US", "stale": False}


def test_list_all_market_freshness(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import list_all_market_freshness

    out = list_all_market_freshness()

    assert "all_fresh" in captured
    assert out == [{"market": "US"}]


def test_run_market_universe_refresh(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import run_market_universe_refresh

    out = run_market_universe_refresh(market="US", proxy=None, max_symbols=200, force=True)

    assert captured["refresh"]["market"] == "US"
    assert captured["refresh"]["max_symbols"] == 200
    assert captured["refresh"]["force"] is True
    assert out == {"status": "ok"}