"""API 路由包。

原 ``strategy_studio/api/app.py`` 已拆成 4 个 APIRouter：

- ``market_data.py``：行情 / 指标 / 信号 / 宏观 / sync / 标的池
- ``reports.py``：报告 / 报告批次 / 分享 / 收藏 / 备注
- ``backtests.py``：回测任务 / 实验 / 模板
- ``platform.py``：平台运维 / 仪表盘 / 搜索 / 资金快照

``app.py`` 只保留 ``create_app()``、中间件与 ``include_router``。

本包对外暴露 4 个 ``router`` 别名（按字母序），方便新增 / 调整路由时
只动一处。
"""

from strategy_studio.api.routes.backtests import router as backtests_router
from strategy_studio.api.routes.market_data import router as market_data_router
from strategy_studio.api.routes.platform import router as platform_router
from strategy_studio.api.routes.reports import router as reports_router


__all__ = [
    "backtests_router",
    "market_data_router",
    "platform_router",
    "reports_router",
]