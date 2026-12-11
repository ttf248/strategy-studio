"""模块路由契约与冷启动惰性导出。"""

import subprocess
import sys

from fastapi import APIRouter


def test_expected_routers_are_lazy_and_exported():
    from strategy_studio.api import routes

    expected = {
        "runtime", "symbols", "market_data", "macro_data", "indicators", "signals",
        "dca", "strategies", "backtests", "reports", "dashboard", "platform_ops",
    }
    assert set(routes.__all__) == {f"{name}_router" for name in expected}
    for name in routes.__all__:
        router = getattr(routes, name)
        assert isinstance(router, APIRouter) and router.routes
    subprocess.run([sys.executable, "-c", """
import sys
from strategy_studio.api import routes
assert not any(name.startswith('strategy_studio.api.routes.') for name in sys.modules)
from strategy_studio.api.routes import runtime_router
assert runtime_router.routes
assert [name for name in sys.modules if name.startswith('strategy_studio.api.routes.')] == [
    'strategy_studio.api.routes.runtime'
]
assert not {'pandas', 'numba', 'yfinance'} & sys.modules.keys()
"""], check=True)
