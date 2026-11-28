"""策略域质量工具。

与具体策略（位于 :mod:`strategy_studio.domains.strategies`）无关的通用
工具：策略注册表、指标打分、样本切分等。被所有策略引擎与回测服务复用。

- :mod:`.registry`：策略注册表，定义 ``optimize_<strategy>_parameters`` 与
  ``run_<strategy>_backtest`` 的接口约定；
- :mod:`.metrics`：单次回测 / Walk-Forward 的指标汇总；
- :mod:`.sampling`：样本内 / 样本外切分与 Walk-Forward 窗口生成。
"""