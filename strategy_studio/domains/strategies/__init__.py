"""策略域（strategies）。

业务上是"9 个回测策略引擎"：每个策略文件是一个独立可注册的策略实现
（grid / bollinger / dca / donchian / macd / trend / volume_breakout /
rebound / index_grid）。所有引擎都遵循本模块 :func:`register_strategy`
规定的 ``optimize_<strategy>_parameters`` 与 ``run_<strategy>_backtest``
接口约定。

依赖：
- 被 :mod:`strategy_studio.core.workflow`（CLI 工作流编排）调用。
- 被 :mod:`strategy_studio.domains.backtests`（未来 commit）调用，
  执行单次回测任务。

不在本目录：与具体策略无关的"质量工具"（指标打分 / 样本切分 / 注册表）
放在 :mod:`strategy_studio.core.strategy`，被所有策略引擎与回测服务复用。
"""