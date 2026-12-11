"""所有 use_case 模块的 keyword-only 签名约定守护。

约定（见 ``strategy_studio.application.__init__``）：

- 所有 use_case 函数的非 self 参数必须 keyword-only 或
  POSITIONAL_OR_KEYWORD（CLI / API 边缘层靠 ``key=value`` 调用，不会
  依赖位置）；
- 不允许 ``VAR_POSITIONAL`` / ``VAR_KEYWORD`` / ``POSITIONAL_ONLY``。

新增 / 修改 use_case 时若违反约定，本测试立即失败。
"""

from __future__ import annotations

import inspect
import unittest

from strategy_studio.application.use_cases import _registry


class UseCaseKeywordOnlyContractTests(unittest.TestCase):
    def test_all_use_case_signatures_are_keyword_friendly(self) -> None:
        offenders: list[str] = []
        for module in _registry.list_read_use_case_modules():
            module_name = module.__name__.rsplit(".", 1)[-1]
            exported = getattr(module, "__all__", ()) or (
                name for name in dir(module) if not name.startswith("_")
            )
            for name in sorted(exported):
                func = getattr(module, name, None)
                if not callable(func):
                    continue
                try:
                    sig = inspect.signature(func)
                except (TypeError, ValueError):
                    continue
                for param in sig.parameters.values():
                    if param.kind in (
                        inspect.Parameter.VAR_POSITIONAL,
                        inspect.Parameter.VAR_KEYWORD,
                        inspect.Parameter.POSITIONAL_ONLY,
                    ):
                        offenders.append(
                            f"{module_name}.{name} 的参数 {param.name} "
                            f"kind={param.kind.name} 不符合 keyword 约定"
                        )

        self.assertEqual(
            offenders,
            [],
            "以下 use_case 签名不符合 keyword-only 约定：\n"
            + "\n".join(offenders),
        )

    def test_no_use_case_module_is_empty(self) -> None:
        modules = _registry.list_read_use_case_modules()
        for module in modules:
            module_name = module.__name__.rsplit(".", 1)[-1]
            exported = list(getattr(module, "__all__", ()) or [])
            self.assertGreater(
                len(exported),
                0,
                msg=f"use_case 模块 {module_name} __all__ 为空，"
                "要么删除注册，要么补齐函数。",
            )