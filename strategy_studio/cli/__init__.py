"""命令行入口。

- :mod:`strategy_studio.cli.main`：基础子命令（run / batch / market），
  处理"单标的 / 批量 / 实验批次"的同步行情 + 回测流程。
- :mod:`strategy_studio.cli.platform_commands`：平台运维子命令
  （serve / init-db / check-db / check-runtime / sync-now /
  rebuild-coverage / macro-sync / macro-check / indicators-backfill /
  indicators-check / market-universe-refresh / platform-cleanup-jobs /
  list-read-use-cases）。
- :mod:`strategy_studio.cli.task_commands`：CLI 任务编排子命令
  （validate / dry-run / run / schedule）。
- :mod:`strategy_studio.cli.symbol_pool_commands`：合约池管理子命令。
- :mod:`strategy_studio.cli.printers`：CLI 输出格式化助手（JSON / KV / 表格）。
- :mod:`strategy_studio.cli.task_config` / :mod:`strategy_studio.cli.task_progress`：
  任务编排配置加载与进度展示。

``main.py`` 顶层入口调用 :func:`strategy_studio.cli.main.main` 进入 CLI。
所有业务逻辑都委托给 :mod:`strategy_studio.domains` /
:mod:`strategy_studio.application.use_cases` /
:mod:`strategy_studio.persistence`，CLI 层只负责参数解析、命令分发与
stdout 格式化。

读数据路径必须走 :mod:`strategy_studio.application.use_cases`；这条规约
由 :mod:`tests.cli业务流程.test_cli_uses_use_case_for_read_paths` 守护。
"""