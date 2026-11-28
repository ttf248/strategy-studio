"""报告用例：列表 / 详情 / 库摘要 / 收藏 / 备注 / 分享。

薄包装：参数透传到 ``strategy_studio.domains.*``。
"""

from __future__ import annotations

from strategy_studio.domains.backtests.service import (
    delete_backtest_report as _domain_delete_backtest_report,
)
from strategy_studio.domains.backtests.service import (
    fetch_report_detail,
    fetch_report_initial_detail as _domain_fetch_report_initial_detail,
)
from strategy_studio.domains.backtests.service import (
    fetch_report_library_summary,
    fetch_reports,
)
from strategy_studio.domains.backtests.service import (
    fetch_symbol_reports as _domain_fetch_symbol_reports,
)
from strategy_studio.domains.backtests.service import (
    render_reports_csv as _domain_render_reports_csv,
)
from strategy_studio.domains.reports.artifacts import (
    add_favorite_for_report as _domain_add_favorite_for_report,
)
from strategy_studio.domains.reports.artifacts import (
    get_note_for_report as _domain_get_note_for_report,
)
from strategy_studio.domains.reports.artifacts import (
    list_favorites_for_principal as _domain_list_favorites_for_principal,
)
from strategy_studio.domains.reports.artifacts import (
    remove_favorite_for_report as _domain_remove_favorite_for_report,
)
from strategy_studio.domains.reports.artifacts import (
    upsert_note_for_report as _domain_upsert_note_for_report,
)
from strategy_studio.domains.reports.shares import (
    create_share_for_report as _domain_create_share_for_report,
)
from strategy_studio.domains.reports.shares import (
    fetch_shared_report as _domain_fetch_shared_report,
)
from strategy_studio.domains.reports.shares import (
    revoke_share_by_token as _domain_revoke_share_by_token,
)


__all__ = [
    "list_reports",
    "get_report_detail",
    "get_report_library_summary",
    "fetch_symbol_reports",
    "fetch_report_initial_detail",
    "delete_backtest_report",
    "render_reports_csv",
    "list_favorites_for_principal",
    "add_favorite_for_report",
    "remove_favorite_for_report",
    "get_note_for_report",
    "upsert_note_for_report",
    "create_share_for_report",
    "revoke_share_by_token",
    "fetch_shared_report",
]


def list_reports(
    *,
    limit: int = 100,
    sort: str = "latest",
    order: str = "desc",
    search: str | None = None,
    favorite_only: bool = False,
    principal_key: str | None = None,
    symbol: str | None = None,
    interval: str | None = None,
    experiment_id: int | None = None,
) -> list[dict[str, object]]:
    return fetch_reports(
        limit=limit,
        sort=sort,
        order=order,
        search=search,
        favorite_only=favorite_only,
        principal_key=principal_key,
        symbol=symbol,
        interval=interval,
        experiment_id=experiment_id,
    )


def get_report_detail(report_id: int) -> dict[str, object] | None:
    return fetch_report_detail(report_id)


def get_report_library_summary() -> dict[str, object]:
    return fetch_report_library_summary()


def fetch_symbol_reports(
    *, symbol: str, limit: int = 8
) -> list[dict[str, object]]:
    """按 symbol 返回最近 ``limit`` 份报告；供市场详情页调用。"""

    return _domain_fetch_symbol_reports(symbol, limit)


def fetch_report_initial_detail(
    *, report_id: int
) -> dict[str, object] | None:
    """返回报告初版详情（首屏摘要使用）；不存在返回 ``None``。"""

    return _domain_fetch_report_initial_detail(report_id)


def delete_backtest_report(*, report_id: int) -> dict[str, object]:
    """物理删除一条报告记录。"""

    return _domain_delete_backtest_report(report_id)


def render_reports_csv(
    *, reports: list[dict[str, object]], principal_key: str | None = None
) -> bytes:
    """把报告列表渲染成 CSV 字节流，供前端批量导出。"""

    return _domain_render_reports_csv(reports, principal_key=principal_key)


# --- 用户级收藏 / 备注 ----------------------------------------------


def list_favorites_for_principal(*, principal_key: str | None = None) -> list[int]:
    return _domain_list_favorites_for_principal(principal_key=principal_key)


def add_favorite_for_report(
    *,
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    return _domain_add_favorite_for_report(report_id, principal_key=principal_key)


def remove_favorite_for_report(
    *,
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    return _domain_remove_favorite_for_report(report_id, principal_key=principal_key)


def get_note_for_report(
    *,
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    return _domain_get_note_for_report(report_id, principal_key=principal_key)


def upsert_note_for_report(
    *,
    report_id: int,
    body: str,
    principal_key: str | None = None,
) -> dict[str, object]:
    return _domain_upsert_note_for_report(report_id, body, principal_key=principal_key)


# --- 分享链接 -------------------------------------------------------


def create_share_for_report(
    *,
    report_id: int,
    principal_key: str | None = None,
    ttl_seconds: int | None = None,
) -> dict[str, object]:
    return _domain_create_share_for_report(
        report_id, principal_key=principal_key, ttl_seconds=ttl_seconds
    )


def revoke_share_by_token(
    *,
    token: str,
    principal_key: str | None = None,
) -> bool:
    return _domain_revoke_share_by_token(token, principal_key=principal_key)


def fetch_shared_report(*, token: str) -> dict[str, object] | None:
    return _domain_fetch_shared_report(token)
