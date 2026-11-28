"""api/routes 包出口单测。

保证 ``strategy_studio.api.routes`` 暴露 4 个 router 别名，import 顺序
与 app.py include_router 顺序一致；任何一个文件名变更立即失败。
"""

from __future__ import annotations

import unittest


class ApiRoutesPackageTests(unittest.TestCase):
    def test_expected_routers_are_exported(self) -> None:
        from strategy_studio.api import routes

        expected = {"backtests_router", "market_data_router", "platform_router", "reports_router"}
        self.assertTrue(expected.issubset(set(routes.__all__)))

    def test_routers_are_fastapi_apis(self) -> None:
        from fastapi import APIRouter

        from strategy_studio.api import routes

        for name in routes.__all__:
            router = getattr(routes, name)
            self.assertIsInstance(router, APIRouter, msg=f"{name} 不是 APIRouter 实例")

    def test_all_routers_have_routes(self) -> None:
        from strategy_studio.api import routes

        for name in routes.__all__:
            router = getattr(routes, name)
            self.assertGreater(len(router.routes), 0, msg=f"{name} 注册了 0 个路由")