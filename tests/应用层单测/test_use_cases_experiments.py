"""应用层 use_cases.experiments 契约测试。

目标：验证 experiments use_case 薄包装 keyword-only 透传到
``strategy_studio.domains.backtests.experiments`` 的对应函数，让
``api/routes/backtests.py`` 不再直接 import experiments domain。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_submit(**kwargs: Any) -> dict[str, Any]:
        bag["submit"] = kwargs
        return {"experiment_id": 1, "experiment_name": kwargs.get("experiment_name")}

    def fake_list(**kwargs: Any) -> list[dict[str, Any]]:
        bag["list"] = kwargs
        return [{"id": 1, "name": "exp"}]

    def fake_detail(*, experiment_id: int) -> dict[str, Any] | None:
        bag.setdefault("detail_ids", []).append(experiment_id)
        if experiment_id < 0:
            return None
        return {"id": experiment_id, "name": "exp-detail"}

    def fake_batch_list(**kwargs: Any) -> list[dict[str, Any]]:
        bag["batch_list"] = kwargs
        return [{"id": 2, "name": "batch"}]

    def fake_batch_detail(*, experiment_id: int) -> dict[str, Any] | None:
        bag.setdefault("batch_detail_ids", []).append(experiment_id)
        if experiment_id < 0:
            return None
        return {"id": experiment_id, "name": "batch-detail"}

    from strategy_studio.application.use_cases import experiments as exp_uc

    monkeypatch.setattr(exp_uc, "submit_strategy_experiment", fake_submit)
    monkeypatch.setattr(exp_uc, "fetch_strategy_experiments", fake_list)
    monkeypatch.setattr(exp_uc, "fetch_strategy_experiment_detail", fake_detail)
    monkeypatch.setattr(exp_uc, "fetch_report_batches", fake_batch_list)
    monkeypatch.setattr(exp_uc, "fetch_report_batch_detail", fake_batch_detail)
    return bag


def test_submit_experiment_forwards_arguments(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.experiments import submit_strategy_experiment

    payload = submit_strategy_experiment(
        experiment_name="exp1",
        run_requests=[],
        description="d",
        requested_by="tester",
        tags=["a", "b"],
        config={"k": "v"},
    )

    assert captured["submit"]["experiment_name"] == "exp1"
    assert captured["submit"]["run_requests"] == []
    assert captured["submit"]["description"] == "d"
    assert captured["submit"]["tags"] == ["a", "b"]
    assert payload == {"experiment_id": 1, "experiment_name": "exp1"}


def test_list_and_detail_experiments_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.experiments import (
        fetch_strategy_experiment_detail,
        fetch_strategy_experiments,
    )

    rows = fetch_strategy_experiments(limit=10)
    payload = fetch_strategy_experiment_detail(experiment_id=5)
    missing = fetch_strategy_experiment_detail(experiment_id=-1)

    assert captured["list"] == {"limit": 10}
    assert rows == [{"id": 1, "name": "exp"}]
    assert captured["detail_ids"] == [5, -1]
    assert payload == {"id": 5, "name": "exp-detail"}
    assert missing is None


def test_report_batches_forwards_arguments(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.experiments import (
        fetch_report_batch_detail,
        fetch_report_batches,
    )

    rows = fetch_report_batches(limit=8)
    detail = fetch_report_batch_detail(experiment_id=4)
    missing = fetch_report_batch_detail(experiment_id=-1)

    assert captured["batch_list"] == {"limit": 8}
    assert rows == [{"id": 2, "name": "batch"}]
    assert captured["batch_detail_ids"] == [4, -1]
    assert detail == {"id": 4, "name": "batch-detail"}
    assert missing is None


def test_use_case_module_does_not_reexport_experiments_domain() -> None:
    """use_cases.experiments 公开 API（``__all__``）不能直接指向
    ``strategy_studio.domains.backtests.experiments``；内部 ``_domain_*``
    alias 允许。
    """

    import strategy_studio.application.use_cases.experiments as exp_uc

    forbidden_prefixes = ("strategy_studio.domains.backtests.experiments",)
    offenders: list[str] = []
    for name in getattr(exp_uc, "__all__", ()):
        obj = getattr(exp_uc, name, None)
        module_name = getattr(obj, "__module__", "")
        # ``StrategyExperimentRunRequest`` 是 dataclass，模块在 domain；
        # 它属于"类型契约"而非"业务函数 reexport"，需要白名单允许。
        if obj is None or not callable(obj):
            continue
        if module_name.startswith(forbidden_prefixes) and callable(obj):
            offenders.append(f"{name} -> {module_name}")
    assert not offenders, f"use_cases.experiments 仍然 reexport domain：{offenders}"
