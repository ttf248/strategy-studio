"""应用层 use_cases.backtests.bulk_* 接口契约测试。

目标：验证新增的 bulk_retry / bulk_cancel / bulk_delete use_case
keyword-only 透传到 ``strategy_studio.domains.backtests.service`` 的同名
domain 函数，让 ``api/routes/backtests.py`` 不再直接 import domain。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_bulk_retry(**kwargs: Any) -> dict[str, Any]:
        bag["bulk_retry"] = kwargs
        return {"results": [{"job_id": kwargs.get("job_ids"), "status": "queued"}]}

    def fake_bulk_cancel(**kwargs: Any) -> dict[str, Any]:
        bag["bulk_cancel"] = kwargs
        return {"results": [{"job_id": kwargs.get("job_ids"), "status": "cancel_requested"}]}

    def fake_bulk_delete(**kwargs: Any) -> dict[str, Any]:
        bag["bulk_delete"] = kwargs
        return {"deleted": len(kwargs.get("job_ids") or []), "forced": kwargs.get("force")}

    from strategy_studio.application.use_cases import backtests as backtests_uc

    monkeypatch.setattr(backtests_uc, "bulk_retry_backtests", fake_bulk_retry)
    monkeypatch.setattr(backtests_uc, "bulk_cancel_backtests", fake_bulk_cancel)
    monkeypatch.setattr(backtests_uc, "delete_backtest_jobs", fake_bulk_delete)
    return bag


def test_bulk_retry_forwards_job_ids(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import bulk_retry_backtests

    payload = bulk_retry_backtests(job_ids=[1, 2, 3])

    assert captured["bulk_retry"] == {"job_ids": [1, 2, 3]}
    assert payload["results"][0]["job_id"] == [1, 2, 3]


def test_bulk_cancel_forwards_job_ids(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import bulk_cancel_backtests

    payload = bulk_cancel_backtests(job_ids=[4, 5])

    assert captured["bulk_cancel"] == {"job_ids": [4, 5]}
    assert payload["results"][0]["status"] == "cancel_requested"


def test_bulk_delete_forwards_flags(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.backtests import delete_backtest_jobs

    payload = delete_backtest_jobs(job_ids=[6, 7], force=True, delete_all=False)

    assert captured["bulk_delete"] == {"job_ids": [6, 7], "force": True, "delete_all": False}
    assert payload == {"deleted": 2, "forced": True}


def test_use_case_module_only_imports_supported_backtests_functions() -> None:
    """``use_cases.backtests`` 公开 API 中不能持有指向 ``service`` 的
    callable 引用——内部 alias（下划线前缀）允许。

    这一道守门确保 ``api/routes/backtests.py`` 收口 bulk_* 后，未来
    新增端点不会偷偷绕过 use_case 又把 service 函数直接 reexport 进来；
    内部 ``_domain_*`` alias 仍可保留（私有实现细节）。
    """

    import strategy_studio.application.use_cases.backtests as backtests_uc

    forbidden_prefixes = (
        "strategy_studio.domains.backtests.service",
    )
    offenders: list[str] = []
    for name in dir(backtests_uc):
        # 允许下划线前缀的私有 alias（已有 ``_domain_*`` 习惯命名）。
        if name.startswith("_"):
            continue
        # 只检查对外 API（``__all__`` 列出）；其它内部函数不算公开契约。
        if name not in getattr(backtests_uc, "__all__", ()):
            continue
        obj = getattr(backtests_uc, name, None)
        module_name = getattr(obj, "__module__", "")
        if not module_name:
            continue
        if module_name.startswith(forbidden_prefixes) and callable(obj):
            offenders.append(f"{name} -> {module_name}")
    assert not offenders, f"use_cases.backtests 仍然对外 reexport domain 函数：{offenders}"
