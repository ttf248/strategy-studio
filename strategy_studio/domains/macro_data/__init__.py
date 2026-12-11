"""宏观数据域。

- :mod:`.catalog`：宏观序列定义（FX 国债收益率等）。
- :mod:`.adapters`：数据源适配器（Yahoo Finance 拉取逻辑）。
- :mod:`.service`：业务服务层（同步 / 拉取 / 批量查询 / 图表摘要）。

宏观数据不入主行情数据仓库，独立走 ``macro_data_*`` 表；
与 :mod:`strategy_studio.persistence.repositories.macro_data` 配套。
"""