"""策略模板用例：列表 / 详情 / 创建 / 更新 / 删除 / 版本历史。

薄包装：参数透传到 ``strategy_studio.domains.templates.service``。
"""

from __future__ import annotations

from strategy_studio.domains.templates.service import (
    create_strategy_template_entry as _domain_create_strategy_template_entry,
)
from strategy_studio.domains.templates.service import (
    delete_strategy_template_entry as _domain_delete_strategy_template_entry,
)
from strategy_studio.domains.templates.service import (
    fetch_template_report_context as _domain_fetch_template_report_context,
)
from strategy_studio.domains.templates.service import (
    get_strategy_template_detail as _domain_get_strategy_template_detail,
)
from strategy_studio.domains.templates.service import (
    list_strategy_templates as _domain_list_strategy_templates,
)
from strategy_studio.domains.templates.service import (
    list_template_revisions_entry as _domain_list_template_revisions_entry,
)
from strategy_studio.domains.templates.service import (
    update_strategy_template_entry as _domain_update_strategy_template_entry,
)


__all__ = [
    "list_strategy_templates",
    "fetch_template_report_context",
    "get_strategy_template_detail",
    "create_strategy_template_entry",
    "update_strategy_template_entry",
    "delete_strategy_template_entry",
    "list_template_revisions_entry",
]


def fetch_template_report_context() -> list[dict[str, object]]:
    return _domain_fetch_template_report_context()


def list_strategy_templates(
    *,
    strategy_kind: str | None = None,
    interval: str | None = None,
    active_only: bool = False,
) -> list[dict[str, object]]:
    return _domain_list_strategy_templates(
        strategy_kind=strategy_kind,
        interval=interval,
        active_only=active_only,
    )


def get_strategy_template_detail(
    *, template_id: int
) -> dict[str, object] | None:
    return _domain_get_strategy_template_detail(template_id)


def create_strategy_template_entry(
    *, payload: dict[str, object]
) -> dict[str, object]:
    return _domain_create_strategy_template_entry(payload)


def update_strategy_template_entry(
    *, template_id: int, payload: dict[str, object]
) -> dict[str, object]:
    return _domain_update_strategy_template_entry(template_id, payload)


def delete_strategy_template_entry(*, template_id: int) -> dict[str, object]:
    return _domain_delete_strategy_template_entry(template_id)


def list_template_revisions_entry(
    *, template_id: int
) -> list[dict[str, object]]:
    return _domain_list_template_revisions_entry(template_id)
