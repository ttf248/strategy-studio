"""数据访问层（persistence）。

- :mod:`strategy_studio.persistence.engine`：SQLAlchemy 声明式基类、引擎、
  会话工厂与事务上下文（``managed_session`` / ``open_session`` /
  ``session_scope`` / ``read_only_session``）。
- :mod:`strategy_studio.persistence.models`：ORM 模型（用户、报告、行情、信号、
  任务、心跳等）。
- :mod:`strategy_studio.persistence.settings`：数据库连接串与连接池配置加载。
- :mod:`strategy_studio.persistence.bootstrap`：建表与种子数据初始化。
- :mod:`strategy_studio.persistence.principal`：当前 principal（用户）解析。
- :mod:`strategy_studio.persistence.repositories`：按业务域拆分的仓库层
  （backtests / experiments / indicators / macro_data / market_data /
  market_universe / platform / processing_watermarks / signals / symbol_pools /
  templates / user_artifacts）。

业务域代码（位于 :mod:`strategy_studio.domains`）通过这些仓库读写数据库；
运行时（位于 :mod:`strategy_studio.runtime`）也只通过仓库与模型交互，
不直接拼 SQL。
"""