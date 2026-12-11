"""Workbench 快照用例。"""

from __future__ import annotations

from strategy_studio.domains.workbench import fetch_workbench_snapshot


__all__ = ["get_workbench_snapshot"]


def get_workbench_snapshot(
    *,
    coverage_limit: int = 80,
    job_limit: int = 20,
    report_limit: int = 20,
    template_limit: int = 80,
    compact: bool = False,
) -> dict[str, object]:
    return fetch_workbench_snapshot(
        coverage_limit=coverage_limit,
        job_limit=job_limit,
        report_limit=report_limit,
        template_limit=template_limit,
        compact=compact,
    )