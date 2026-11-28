"""Dashboard 首页快照用例。

薄包装：把 ``strategy_studio.domains.dashboard.fetch_dashboard_snapshot``
的能力以更稳定的接口暴露给 API 与 CLI。当前没有任何额外裁剪/转换，
仅保留参数命名与默认值，方便后续在不破坏调用方的前提下做行为收敛。
"""

from __future__ import annotations

from strategy_studio.domains.dashboard import fetch_dashboard_snapshot


__all__ = ["get_dashboard_snapshot"]


def get_dashboard_snapshot(
    *,
    job_limit: int = 8,
    report_limit: int = 8,
) -> dict[str, object]:
    """返回首页 dashboard 的轻量快照。

    参数默认值与 ``strategy_studio.api.routes.platform.get_dashboard_snapshot``
    保持一致（job_limit=8, report_limit=8），保证迁移期间行为不漂移。
    """

    return fetch_dashboard_snapshot(
        job_limit=job_limit,
        report_limit=report_limit,
    )