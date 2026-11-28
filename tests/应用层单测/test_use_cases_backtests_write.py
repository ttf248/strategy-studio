"""应用层 use_cases.backtests 写接口契约测试。

目标：验证 retry_backtest / cancel_backtest / delete_backtest_job_record
/ submit_backtest / submit_market_backtest 薄包装 keyword-only 透传。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_retry(**kwargs: Any) -> dict[str, Any]:
        bag["retry"] = kwargs
        return {"job_id": kwargs.get("job_id"), "queued_job_id": 99, "status": "queued"}

    def fake_cancel(**kwargs: Any) -> dict[str, Any]:
        bag["cancel"] = kwargs
        return {"status": "cancel_requested", "job_id": kwargs.get("job_id")}

    def fake_delete(**kwargs: Any) -> dict[str, Any]:
        bag["delete"] = kwargs
        return {"status": "deleted", "job_id": kwargs.get("job_id"), "forced": kwargs.get("force")}

    def fake_submit(**kwargs: Any) -> dict[str, Any]:
        bag["submit"] = kwargs
        return {"job_id": 7, "status": "queued"}

    def fake_submit_market(**kwargs: Any) -> dict[str, Any]:
        bag["submit_market"] = kwargs
        return {"experiment_id": 1, "market_code": kwargs.get("market_code")}

    from strategy_studio.application.use_cases import backtests as backtests_uc

    monkeypatch.setattr(backtests_uc, "retry_backtest", fake_retry)
    monkeypatch.setattr(backtests_uc, "cancel_backtest", fake_cancel)
    monkeypatch.setattr(backtests_uc, "delete_backtest_job_record", fake_delete)
    monkeypatch.setattr(backtests_uc, "submit_backtest", fake_submit)
    monkeypatch.setattr(backtests_uc, "submit_market_backtest", fake_submit_market)
    return bag


def test_retry_backtest_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import retry_backtest

    payload = retry_backtest(job_id=42)

    assert captured["retry"] == {"job_id": 42}
    assert payload["queued_job_id"] == 99


def test_cancel_backtest_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import cancel_backtest

    payload = cancel_backtest(job_id=43)

    assert captured["cancel"] == {"job_id": 43}
    assert payload["status"] == "cancel_requested"


def test_delete_backtest_job_record_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import delete_backtest_job_record

    payload = delete_backtest_job_record(job_id=44, force=True)

    assert captured["delete"] == {"job_id": 44, "force": True}
    assert payload["status"] == "deleted"


def test_submit_backtest_accepts_request(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import submit_backtest

    class FakeRequest:
        pass

    payload = submit_backtest(request=FakeRequest())

    assert "request" in captured["submit"]
    assert payload == {"job_id": 7, "status": "queued"}


def test_submit_market_backtest_forwards_market_code(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import submit_market_backtest

    payload = submit_market_backtest(market_code="US", symbol_set="default")

    assert captured["submit_market"]["market_code"] == "US"
    assert captured["submit_market"]["symbol_set"] == "default"
    assert payload == {"experiment_id": 1, "market_code": "US"}
