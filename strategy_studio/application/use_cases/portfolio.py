"""组合快照用例：principal 顶栏资金条 / 焦点报告快照。"""

from __future__ import annotations

from strategy_studio.domains.portfolio.snapshot import (
    build_portfolio_snapshot as _domain_build_portfolio_snapshot,
)


__all__ = ["build_portfolio_snapshot"]


def build_portfolio_snapshot(*, focus_report_id: int | None = None) -> dict[str, object]:
    """薄包装 ``domains.portfolio.snapshot.build_portfolio_snapshot``。

    API 边缘（``api/routes/platform.py`` 的
    ``POST /api/principal/portfolio/snapshot``）和未来 CLI 都从这里
    进入 domain；保留 ``focus_report_id`` keyword-only 便于和
    ``PortfolioSnapshotRequestModel`` 字段对齐。
    """

    return _domain_build_portfolio_snapshot(focus_report_id=focus_report_id)