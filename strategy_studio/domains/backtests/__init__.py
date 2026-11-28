"""回测域（backtests）。

业务核心是"把策略引擎跑在历史 K 线上，产出回测报告"。本域是项目里调用链
最长、与策略 / 报告 / 行情 / 信号域都有耦合的中央枢纽。

- :mod:`.service`（原 services/backtests.py，1789 行）：单次回测任务
  ``execute_next_job`` / 任务 CRUD / 报告 CRUD / 报告渲染辅助。
- :mod:`.experiments`（原 services/experiments.py，341 行）：实验批次
  submission + 多 run 编排（按合约池 / 市场批量回测）。
- :mod:`.derivatives`（原 services/derivatives.py，262 行）：默认信号 / 默认指标
  在 K 线更新后重算的入口。

依赖：
- 调用 :mod:`strategy_studio.core.workflow`（CLI 工作流）与
  :mod:`strategy_studio.core.strategy.registry`（9 个策略引擎）。
- 入库依赖 :mod:`strategy_studio.persistence.repositories.backtests` 与
  :mod:`strategy_studio.persistence.repositories.experiments`。
- 报告渲染依赖 :mod:`strategy_studio.domains.dashboard.page_summary`（暂时留在
  services/，后续 commit 拆到 domains/platform_ops/page_summary）。
"""
