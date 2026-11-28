"""策略实验用例：提交 / 列表 / 详情 / 批次报告。

薄包装：参数透传到 ``strategy_studio.domains.backtests.experiments``。
"""

from __future__ import annotations

from strategy_studio.domains.backtests.experiments import (
    fetch_report_batch_detail as _domain_fetch_report_batch_detail,
)
from strategy_studio.domains.backtests.experiments import (
    fetch_report_batches as _domain_fetch_report_batches,
)
from strategy_studio.domains.backtests.experiments import (
    fetch_strategy_experiment_detail as _domain_fetch_strategy_experiment_detail,
)
from strategy_studio.domains.backtests.experiments import (
    fetch_strategy_experiments as _domain_fetch_strategy_experiments,
)
from strategy_studio.domains.backtests.experiments import (
    submit_strategy_experiment as _domain_submit_strategy_experiment,
)


__all__ = [
    "submit_strategy_experiment",
    "fetch_strategy_experiments",
    "fetch_strategy_experiment_detail",
    "fetch_report_batches",
    "fetch_report_batch_detail",
]


def submit_strategy_experiment(**kwargs):
    return _domain_submit_strategy_experiment(**kwargs)


def fetch_strategy_experiments(*, limit: int = 50) -> list[dict[str, object]]:
    return _domain_fetch_strategy_experiments(limit=limit)


def fetch_strategy_experiment_detail(
    *, experiment_id: int
) -> dict[str, object] | None:
    return _domain_fetch_strategy_experiment_detail(experiment_id)


def fetch_report_batches(*, limit: int = 50) -> list[dict[str, object]]:
    return _domain_fetch_report_batches(limit=limit)


def fetch_report_batch_detail(
    *, experiment_id: int
) -> dict[str, object] | None:
    return _domain_fetch_report_batch_detail(experiment_id)
