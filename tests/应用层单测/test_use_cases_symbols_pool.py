"""应用层 use_cases.symbols 补 pool 管理契约测试。

目标：验证 ``list_symbol_pool_options`` / ``fetch_symbol_pool_detail`` /
``create_symbol_pool`` / ``update_symbol_pool`` / ``delete_symbol_pool`` /
``add_symbol_pool_member`` / ``update_symbol_pool_member`` /
``delete_symbol_pool_member`` 8 个薄包装 keyword-only 透传，让
``api/routes/market_data.py`` 不再直接 import symbols domain 的同名
函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def make_capture(key: str, default_return: Any = None):
        def fake(**kwargs: Any) -> Any:
            bag[key] = kwargs
            return default_return
        return fake

    def make_positional_capture(key: str, default_return: Any = None):
        def fake(*args: Any, **kwargs: Any) -> Any:
            bag[key] = {"args": args, "kwargs": kwargs}
            return default_return
        return fake

    from strategy_studio.application.use_cases import symbols as symbols_uc

    monkeypatch.setattr(symbols_uc, "list_symbol_pool_options", make_capture("list_opts", {"pools": []}))
    monkeypatch.setattr(symbols_uc, "fetch_symbol_pool_detail", make_positional_capture("get_detail", {"pool_key": "US_LARGE_CAP"}))
    monkeypatch.setattr(symbols_uc, "create_symbol_pool", make_capture("create", {"pool_key": "TEST"}))
    monkeypatch.setattr(symbols_uc, "update_symbol_pool", make_positional_capture("update", {"pool_key": "TEST"}))
    monkeypatch.setattr(symbols_uc, "delete_symbol_pool", make_positional_capture("delete", {"pool_key": "TEST", "deleted_member_count": 0}))
    monkeypatch.setattr(symbols_uc, "add_symbol_pool_member", make_positional_capture("add_member", {"pool_key": "TEST", "member": {"symbol": "AAPL"}}))
    monkeypatch.setattr(symbols_uc, "update_symbol_pool_member", make_positional_capture("update_member", {"pool_key": "TEST", "member": {"symbol": "AAPL"}}))
    monkeypatch.setattr(symbols_uc, "delete_symbol_pool_member", make_positional_capture("delete_member", {"pool_key": "TEST", "symbol": "AAPL"}))
    return bag


def test_list_symbol_pool_options(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import list_symbol_pool_options

    out = list_symbol_pool_options(active_only=False)

    assert captured["list_opts"]["active_only"] is False
    assert out == {"pools": []}


def test_fetch_symbol_pool_detail(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import fetch_symbol_pool_detail

    out = fetch_symbol_pool_detail(pool_key="US_LARGE_CAP")

    assert captured["get_detail"]["kwargs"] == {"pool_key": "US_LARGE_CAP"}
    assert out == {"pool_key": "US_LARGE_CAP"}


def test_create_symbol_pool(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import create_symbol_pool

    payload = {"pool_key": "TEST", "display_name": "Test Pool"}
    out = create_symbol_pool(payload=payload)

    assert captured["create"]["payload"] == payload
    assert out == {"pool_key": "TEST"}


def test_update_symbol_pool(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import update_symbol_pool

    payload = {"display_name": "Renamed"}
    out = update_symbol_pool(pool_key="TEST", payload=payload)

    assert captured["update"]["args"] == ()
    assert captured["update"]["kwargs"] == {"pool_key": "TEST", "payload": payload}
    assert out == {"pool_key": "TEST"}


def test_delete_symbol_pool(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import delete_symbol_pool

    out = delete_symbol_pool(pool_key="TEST")

    assert captured["delete"]["args"] == ()
    assert captured["delete"]["kwargs"] == {"pool_key": "TEST"}
    assert out == {"pool_key": "TEST", "deleted_member_count": 0}


def test_add_symbol_pool_member(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import add_symbol_pool_member

    payload = {"symbol": "AAPL", "rank": 0}
    out = add_symbol_pool_member(pool_key="TEST", payload=payload)

    assert captured["add_member"]["args"] == ()
    assert captured["add_member"]["kwargs"] == {"pool_key": "TEST", "payload": payload}
    assert out == {"pool_key": "TEST", "member": {"symbol": "AAPL"}}


def test_update_symbol_pool_member(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import update_symbol_pool_member

    payload = {"rank": 5}
    out = update_symbol_pool_member(pool_key="TEST", symbol="AAPL", payload=payload)

    assert captured["update_member"]["args"] == ()
    assert captured["update_member"]["kwargs"] == {"pool_key": "TEST", "symbol": "AAPL", "payload": payload}
    assert out == {"pool_key": "TEST", "member": {"symbol": "AAPL"}}


def test_delete_symbol_pool_member(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.symbols import delete_symbol_pool_member

    out = delete_symbol_pool_member(pool_key="TEST", symbol="AAPL")

    assert captured["delete_member"]["args"] == ()
    assert captured["delete_member"]["kwargs"] == {"pool_key": "TEST", "symbol": "AAPL"}
    assert out == {"pool_key": "TEST", "symbol": "AAPL"}