"""use_case 模块注册表：供 CLI / 文档 / 一致性测试统一发现。

约定：

- 每个 use_case 模块在 ``__all__`` 列出对外函数。
- ``list_read_use_cases()`` 返回"只读"模块；只读模块必须满足：
  - 函数签名仅含基本类型参数；
  - 不抛 `ValueError` 之外的副作用异常；
  - 返回 dict / list。
"""

from __future__ import annotations

from types import ModuleType

from strategy_studio.application.use_cases import (
    dashboard,
    database_diagnostics,
    macro_data,
    market_data,
    platform_ops,
    reports,
    search,
    workbench,
)


_READ_USE_CASE_MODULES: tuple[ModuleType, ...] = (
    dashboard,
    database_diagnostics,
    macro_data,
    market_data,
    platform_ops,
    reports,
    search,
    workbench,
)


def list_read_use_case_modules() -> tuple[ModuleType, ...]:
    """返回当前所有只读 use_case 模块，顺序固定。"""

    return _READ_USE_CASE_MODULES


def list_read_use_case_functions() -> list[tuple[str, str]]:
    """返回 (module_name, function_name) 列表，便于 CLI 帮助/发现。"""

    rows: list[tuple[str, str]] = []
    for module in _READ_USE_CASE_MODULES:
        exported = getattr(module, "__all__", None) or (
            name for name in dir(module) if not name.startswith("_")
        )
        for name in sorted(exported):
            obj = getattr(module, name, None)
            if callable(obj):
                rows.append((module.__name__.rsplit(".", 1)[-1], name))
    return rows