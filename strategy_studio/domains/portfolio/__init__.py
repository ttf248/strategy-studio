"""投资组合快照域（portfolio）。

- :mod:`.snapshot`（原 services/portfolio_snapshot.py，180 行）：
  顶栏资金条快照构建；前端 8s 轮询 ``POST /api/principal/portfolio/snapshot``
  的入口。

依赖：
- 读取 :mod:`strategy_studio.persistence.models.BacktestReport` 与
  :class:`BacktestEquityCurve`，从焦点报告的 validation 指标派生 total_capital
  / today_pnl / holding_pnl 等字段。
- 与 :mod:`strategy_studio.core.principal` 配合，principal 不存在时返回
  empty snapshot 而非 404。
"""