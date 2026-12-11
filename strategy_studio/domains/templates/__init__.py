"""策略模板域（templates）。

- :mod:`.service`（原 services/templates.py，733 行）：策略模板 CRUD +
  模板版本管理 + 提交回测时的模板解析。

模板是"用户保存的回测配置"，与单次回测任务（:mod:`strategy_studio.domains.backtests.service`）
是上下游关系：模板创建回测任务，回测任务产生报告。
"""