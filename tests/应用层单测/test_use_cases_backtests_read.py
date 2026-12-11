"""应用层 use_cases.backtests 只读接口契约测试。

目标：验证 fetch_job / fetch_jobs / fetch_backtest_summary 薄包装
keyword-only 透传；让 api/routes/backtests.py 的 ``GET /api/backtests``
``GET /api/backtests/{id}`` ``GET /api/backtests/summary`` 三条只读
路由不再直接 import ``domains.backtests.service`` 的同名函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_fetch_job(**kwargs: Any) -> dict[str, Any] | None:
        bag.setdefault("job_ids", []).append(kwargs.get("job_id"))
        if kwargs.get("job_id", 0) < 0:
            return None
        return {"id": kwargs.get("job_id"), "status": "queued"}

    def fake_fetch_jobs(**kwargs: Any) -> list[dict[str, Any]]:
        bag["fetch_jobs"] = kwargs
        return [{"id": 1, "status": "queued"}]

    def fake_fetch_backtest_summary() -> dict[str, Any]:
        bag["fetch_summary_called"] = True
        return {"queued": 0, "running": 0, "completed": 0}

    from strategy_studio.application.use_cases import backtests as backtests_uc

    monkeypatch.setattr(backtests_uc, "fetch_job", fake_fetch_job)
    monkeypatch.setattr(backtests_uc, "fetch_jobs", fake_fetch_jobs)
    monkeypatch.setattr(backtests_uc, "fetch_backtest_summary", fake_fetch_backtest_summary)
    return bag


def test_fetch_job_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import fetch_job

    payload = fetch_job(job_id=42)
    missing = fetch_job(job_id=-1)

    assert captured["job_ids"] == [42, -1]
    assert payload == {"id": 42, "status": "queued"}
    assert missing is None


def test_fetch_jobs_forwards_limit(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import fetch_jobs

    rows = fetch_jobs(limit=50)

    assert captured["fetch_jobs"] == {"limit": 50}
    assert rows == [{"id": 1, "status": "queued"}]


def test_fetch_backtest_summary_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import fetch_backtest_summary

    payload = fetch_backtest_summary()

    assert captured["fetch_summary_called"] is True
    assert payload == {"queued": 0, "running": 0, "completed": 0}


def test_use_case_read_functions_appear_in_all() -> None:
    """新增的 3 个函数必须出现在 ``__all__`` 里，否则 API 边缘虽然能调用，
    但 ``use_case.__all__`` 列表发现不到它们。
    """

    import strategy_studio.application.use_cases.backtests as backtests_uc

    required = {"fetch_job", "fetch_jobs", "fetch_backtest_summary"}
    assert required.issubset(set(getattr(backtests_uc, "__all__", ()))), (
        f"use_cases.backtests.__all__ 缺少：{required - set(getattr(backtests_uc, '__all__', ()))}"
    )
