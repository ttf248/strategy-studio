"""use_cases.market_data 契约测试。

覆盖 instruments / coverages / page-summary / stats 这几个 dashboard 首屏
直接消费的只读端点。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_instruments() -> list[dict[str, Any]]:
        bag["instruments"] = True
        return [{"symbol": "SPY"}]

    def fake_coverages() -> list[dict[str, Any]]:
        bag["coverages"] = True
        return [{"symbol": "SPY", "intervals": ["1d"]}]

    def fake_page_summary() -> dict[str, Any]:
        bag["page_summary"] = True
        return {"header_summary": {"total_symbols": 1}}

    def fake_stats() -> dict[str, Any]:
        bag["stats"] = True
        return {"symbols": 1}

    from strategy_studio.application.use_cases import market_data as md_uc

    monkeypatch.setattr(md_uc, "fetch_instruments", fake_instruments)
    monkeypatch.setattr(md_uc, "fetch_instrument_coverages", fake_coverages)
    monkeypatch.setattr(md_uc, "fetch_market_data_page_summary", fake_page_summary)
    monkeypatch.setattr(md_uc, "fetch_market_data_stats", fake_stats)
    return bag


def test_list_instruments(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import list_instruments

    payload = list_instruments()
    assert captured["instruments"] is True
    assert payload == [{"symbol": "SPY"}]


def test_list_coverages(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import list_coverages

    payload = list_coverages()
    assert captured["coverages"] is True
    assert payload == [{"symbol": "SPY", "intervals": ["1d"]}]


def test_get_page_summary(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import get_market_data_page_summary

    payload = get_market_data_page_summary()
    assert payload == {"header_summary": {"total_symbols": 1}}
    assert captured["page_summary"] is True


def test_get_stats(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import get_market_data_stats

    payload = get_market_data_stats()
    assert payload == {"symbols": 1}
    assert captured["stats"] is True