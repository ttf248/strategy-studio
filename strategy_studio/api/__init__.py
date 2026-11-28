"""HTTP 层（api）。

- :mod:`strategy_studio.api.app`：FastAPI 应用工厂；只保留 create_app()、
  middleware（CORS + HTTP 日志）、lifespan 钩子；路由通过 include_router
  按域拼装。
- :mod:`strategy_studio.api.schemas`：Pydantic 请求/响应模型（保持原
  web/schemas.py 命名空间，供 routers 引用）。
- :mod:`strategy_studio.api.routers`：按业务域拆分的 FastAPI APIRouter
  集合（health / platform / market_data / macro_data / backtests /
  reports / portfolio / symbol_pools / templates / dashboard / signals /
  indicators）。

业务逻辑位于 :mod:`strategy_studio.domains`，数据层位于
:mod:`strategy_studio.persistence`，运行时位于 :mod:`strategy_studio.runtime`。
API 层只做 HTTP 边缘（参数解析 / 异常包装 / 路径绑定），不持有业务状态。
"""