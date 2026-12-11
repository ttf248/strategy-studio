"""信号域（signals）。

- :mod:`.service`（原 services/signals.py，1200 行）：信号定义注册表、
  单标的信号计算、信号事件入库、批量查询与默认信号维护。
- :mod:`.backtest`（原 services/signal_backtests.py，274 行）：
  ``run_signal_event_backtest`` 单序列事件回测入口。

依赖：
- 读取 :mod:`strategy_studio.domains.indicators.parameter_hash` 作为信号参数
  hash 键（避免在回测报告里用相同参数的不同信号历史混淆）。
- 入库依赖 :mod:`strategy_studio.persistence.repositories.signals`。
- 调用 :mod:`strategy_studio.domains.indicators.service` 重算信号并写入
  indicator_calculations 表。
"""