"""策略能力用例：列出策略种类 / 周期支持等元数据。"""

from __future__ import annotations

from strategy_studio.domains.strategies.service import (
    list_strategy_capabilities as _domain_list_capabilities,
)


__all__ = ["list_strategy_capabilities"]


def list_strategy_capabilities() -> list[dict[str, object]]:
    """薄包装 ``domains.strategies.service.list_strategy_capabilities``。"""

    return _domain_list_capabilities()