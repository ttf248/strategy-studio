"""业务域（domains）。

每个子目录对应一个完整的业务域，承载该域的服务入口、计算与适配器。
域目录之间不互相依赖；跨域共享的工具放到 :mod:`strategy_studio.core`，
跨域数据访问走 :mod:`strategy_studio.persistence`。

- :mod:`strategy_studio.domains.indicators`：技术指标域（计算 + 目录 + 服务）
- :mod:`strategy_studio.domains.macro_data`：宏观数据域（适配器 + 目录 + 服务）
- :mod:`strategy_studio.domains.market_data`：行情域（同步 + pipeline + 宇宙）
- :mod:`strategy_studio.domains.symbols`：标的池域
- :mod:`strategy_studio.domains.signals`：信号域
- :mod:`strategy_studio.domains.strategies`：策略域（9 个策略引擎）
- :mod:`strategy_studio.domains.backtests`：回测域
- :mod:`strategy_studio.domains.reports`：报告域（导出 + 分享 + 用户收藏）
- :mod:`strategy_studio.domains.templates`：策略模板域
- :mod:`strategy_studio.domains.portfolio`：投资组合快照域
- :mod:`strategy_studio.domains.watermarks`：处理水印域
- :mod:`strategy_studio.domains.platform_ops`：平台运维域

域层替代了原 services/ 平铺 + data/{yahoo,market_universe,market_rules} +
indicators/ + macro_data/ 散落的目录布局；每个域都遵循同样的 service /
calculator / catalog / adapters 分文件约定。
"""