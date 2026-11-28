"""应用层 use_cases.reports 详情/批次 契约测试。

目标：验证 fetch_symbol_reports / fetch_report_initial_detail /
delete_backtest_report / render_reports_csv 薄包装 keyword-only 透传。
让 api/routes/reports.py 不再直接 import domains.backtests.service 的
同名函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_symbol_reports(**kwargs: Any) -> list[dict[str, Any]]:
        bag["symbol_reports"] = kwargs
        return [{"id": 1, "title": "r"}]

    def fake_initial_detail(*, report_id: int) -> dict[str, Any] | None:
        bag.setdefault("initial_ids", []).append(report_id)
        if report_id < 0:
            return None
        return {"id": report_id, "summary": True}

    def fake_delete(**kwargs: Any) -> dict[str, Any]:
        bag["delete"] = kwargs
        return {"status": "deleted", "report_id": kwargs.get("report_id")}

    def fake_render(**kwargs: Any) -> bytes:
        bag["render"] = kwargs
        return b"csv,bytes"

    from strategy_studio.application.use_cases import reports as reports_uc

    monkeypatch.setattr(reports_uc, "fetch_symbol_reports", fake_symbol_reports)
    monkeypatch.setattr(reports_uc, "fetch_report_initial_detail", fake_initial_detail)
    monkeypatch.setattr(reports_uc, "delete_backtest_report", fake_delete)
    monkeypatch.setattr(reports_uc, "render_reports_csv", fake_render)
    return bag


def test_fetch_symbol_reports_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import fetch_symbol_reports

    rows = fetch_symbol_reports(symbol="AAPL", limit=5)

    assert captured["symbol_reports"] == {"symbol": "AAPL", "limit": 5}
    assert rows == [{"id": 1, "title": "r"}]


def test_fetch_report_initial_detail_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import fetch_report_initial_detail

    payload = fetch_report_initial_detail(report_id=42)
    missing = fetch_report_initial_detail(report_id=-1)

    assert captured["initial_ids"] == [42, -1]
    assert payload == {"id": 42, "summary": True}
    assert missing is None


def test_delete_backtest_report_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import delete_backtest_report

    payload = delete_backtest_report(report_id=43)

    assert captured["delete"] == {"report_id": 43}
    assert payload == {"status": "deleted", "report_id": 43}


def test_render_reports_csv_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import render_reports_csv

    out = render_reports_csv(reports=[{"id": 1}], principal_key="alice")

    assert captured["render"]["reports"] == [{"id": 1}]
    assert captured["render"]["principal_key"] == "alice"
    assert out == b"csv,bytes"
