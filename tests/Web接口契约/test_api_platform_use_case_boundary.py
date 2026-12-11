"""API 路由 → use_case 边界哨兵。

保证 ``strategy_studio/api/routes/platform_ops.py`` 里所有"业务读"端点都通过
``strategy_studio.application.use_cases.*`` 触达业务，不直接 import
``strategy_studio.domains.platform_ops`` 调 read 函数。

约定：

- ``MIGRATED_ROUTES``：当前已经走 use_case 的端点名；
- ``FORBIDDEN_ROUTE_HANDLERS``：已经迁走的业务函数仍然出现在文件里即
  视为回归。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path


_API_PLATFORM_FILE = Path("strategy_studio/api/routes/platform_ops.py")


_FORBIDDEN_ROUTE_HANDLERS: tuple[str, ...] = (
    r"\bfetch_platform_status\b",
    r"\bfetch_platform_health_check\b",
    r"\bfetch_database_diagnostics\b",
)


_MIGRATED_ROUTE_FUNCTIONS: tuple[str, ...] = (
    "get_platform_health_check",
    "get_platform_status",
    "get_platform_database_check",
)


class ApiPlatformUseCaseBoundaryTests(unittest.TestCase):
    def test_business_route_functions_still_defined(self) -> None:
        text = _API_PLATFORM_FILE.read_text(encoding="utf-8")
        for function_name in _MIGRATED_ROUTE_FUNCTIONS:
            self.assertRegex(
                text,
                rf"def {function_name}\b",
                msg=f"{function_name} 不在 api/routes/platform_ops.py，"
                "请更新 _MIGRATED_ROUTE_FUNCTIONS 名单。",
            )

    def test_route_functions_route_through_use_case(self) -> None:
        """三个端点的实现必须形如 ``return fetch_*``，且 fetch_* 来自 use_case。

        通过静态分析 import 来源实现粗粒度守护：

        - 文件 import 行包含 ``application.use_cases.database_diagnostics
          import check_database as fetch_database_diagnostics``；
        - 文件 import 行包含 ``application.use_cases.platform_ops import
          get_platform_status as fetch_platform_status`` / ``get_platform_health_check``。
        """

        text = _API_PLATFORM_FILE.read_text(encoding="utf-8")
        self.assertRegex(
            text,
            r"from\s+strategy_studio\.application\.use_cases\.database_diagnostics",
        )
        self.assertRegex(
            text,
            r"from\s+strategy_studio\.application\.use_cases\.platform_ops",
        )

    def test_no_forbidden_domain_business_calls_remain(self) -> None:
        """已经迁走的业务函数名若直接出现在 import 行内，哨兵失败。

        注意：只看单独一行，跨 import 块的 DOTALL 匹配容易误伤其它
        ``as fetch_xxx`` 别名（那些都来自 use_case）。
        """

        text = _API_PLATFORM_FILE.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "from strategy_studio.domains.platform_ops" not in line:
                continue
            for pattern in _FORBIDDEN_ROUTE_HANDLERS:
                self.assertNotRegex(
                    line,
                    pattern,
                    msg=f"api/routes/platform_ops.py 仍有禁止行：{line.strip()!r}",
                )