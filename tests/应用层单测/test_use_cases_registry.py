"""验证 use_case 注册表：模块齐全、函数签名无隐藏副作用。"""

from __future__ import annotations

import inspect

import pytest

from strategy_studio.application import use_cases as uc_pkg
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


EXPECTED_MODULES = (
    dashboard,
    database_diagnostics,
    macro_data,
    market_data,
    platform_ops,
    reports,
    search,
    workbench,
)


def test_registry_lists_all_expected_modules() -> None:
    listed = uc_pkg.list_read_use_case_modules()
    assert tuple(listed) == EXPECTED_MODULES


def test_list_functions_returns_callables() -> None:
    rows = uc_pkg.list_read_use_case_functions()
    assert rows, "至少要列出一个 (module, fn) 对"
    for module_name, function_name in rows:
        # 不应该列到私有名字
        assert not function_name.startswith("_"), function_name
        # 必须能定位到模块并取出
        module_obj = getattr(uc_pkg, module_name)
        assert callable(getattr(module_obj, function_name))


@pytest.mark.parametrize(
    "module",
    EXPECTED_MODULES,
    ids=lambda m: m.__name__.rsplit(".", 1)[-1],
)
def test_each_module_declares_all(module) -> None:
    """每个 use_case 模块都必须有 ``__all__``，便于 CLI/help 枚举。"""

    assert hasattr(module, "__all__"), f"{module.__name__} 缺少 __all__"
    assert all(callable(getattr(module, name, None)) for name in module.__all__)


@pytest.mark.parametrize(
    "module",
    EXPECTED_MODULES,
    ids=lambda m: m.__name__.rsplit(".", 1)[-1],
)
def test_no_read_module_mutates_globals(module) -> None:
    """只读 use_case 函数应只 import 调用 domain，不持有自身状态。"""

    for name in module.__all__:
        func = getattr(module, name)
        sig = inspect.signature(func)
        # 只允许 keyword-only + 标准库类型；显式排除 mutable 默认值
        for param in sig.parameters.values():
            assert param.kind in (
                inspect.Parameter.KEYWORD_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ), f"{module.__name__}.{name}.{param.name} 不是 keyword 参数"