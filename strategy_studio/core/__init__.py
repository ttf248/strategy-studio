"""strategy_studio 横切基础设施。

汇聚与具体业务无关的基础设施模块：

- ``config``：常量默认值（CLI 默认标的 / 周期）
- ``settings``：业务常量（参数寻优默认值、daily rebound/grid 默认窗口）
- ``logging``：日志路由与日期子目录 sink
- ``symbols``：SymbolSpec 类型工具（兼容旧 ``strategy_studio.symbols`` 路径）
- ``proxy``：代理解析（兼容旧 ``strategy_studio.proxy`` 路径）
- ``workflow``：高层 CLI / 服务共用工作流入口（兼容旧 ``strategy_studio.workflow``）

业务域位于 :mod:`strategy_studio.domains`，HTTP 层位于 :mod:`strategy_studio.api`，
运行时位于 :mod:`strategy_studio.runtime`，数据层位于 :mod:`strategy_studio.persistence`。
"""