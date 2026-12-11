# 报告与导出目录说明

Strategy Studio 区分 **Web 数据库报告** 与 **CLI 本地静态导出** 两条报告通道，具体计算与阅读口径见 [策略、回测与报告](../doc/03-策略、回测与报告.md)。

## 报告存储与访问方式

- **Web 报告库**：网页回测、实验批次以及启用 `in_memory: true` / `in_memory: fast_persist` 的 CLI 回测结果统一保存为**数据库中的结构化记录**（`backtest_reports`、`backtest_equity_curves`、`backtest_trades`、`backtest_events`、`strategy_experiments`）。可在浏览器访问 `/reports` 按单份报告或实验批次检索，并按需导出 CSV 或 PDF。
- **CLI 静态报告**：通过 CLI 直跑 `signal_backtest` 或 `symbol_pool_signal_backtest` 时，默认导出静态 HTML（及配套 CSV/SVG 侧车文件）到 `outputs/cli-reports/`（合约池模板为 `outputs/cli-reports/pools/`），也可通过任务 YAML 的 `export.path` 与 `export.format`（`html` / `svg` / `pdf` / `csv`，其中合约池与滚动汇总不支持 `pdf`）自定义路径与格式。

## 版本控制边界

- 历史 Markdown 报告不应再随仓库提交。
- `reports/` 目录仅保留本说明文件 `reports/README.md` 作为目录脚手架，不得提交本地生成的报告产物（由 `tests/基础与仓库契约/test_open_source_readiness.py` 强制校验）。
