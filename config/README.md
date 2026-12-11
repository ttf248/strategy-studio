# 配置模板目录

本目录集中存放 Strategy Studio 的**公共运行配置模板**与 **CLI 任务编排模板**。所有 CLI 命令默认从仓库根目录执行：

- `--base-config` 指定公共运行配置（未传时优先读取 `config/strategy-studio.local.yaml`，不存在则回退到 `config/strategy-studio.example.yaml`）。
- `--config` 指定任务 YAML（或调度 YAML）。

> **安全约定**：请将模板复制为 `*.local.yaml` 后在本地副本中填写数据库口令、代理地址、API Key 和飞书密钥，切勿向版本控制提交明文凭据。

## 公共运行配置模板

| 文件 | 用途 | 关键默认设置 |
| --- | --- | --- |
| [strategy-studio.example.yaml](strategy-studio.example.yaml) | CLI、Web 后端与前端共用的完整运行配置模板 | PostgreSQL 默认连本机 `strategy_studio`；API `127.0.0.1:8000`；前端 `127.0.0.1:3000`；默认仅下载 `1d` 日线，日线同步窗口 `overlap=5d / action_lookback=45d / full_audit=31d` |
| [strategy-studio-init-db.example.yaml](strategy-studio-init-db.example.yaml) | 独立执行 `--action init-db` 时的精简模板 | 聚焦 `database.*` 连接参数，关闭额外并发与外部通知字段 |
| [deploy/config/strategy-studio.example.yaml](../deploy/config/strategy-studio.example.yaml) | 服务器手工部署配置模板 | API 监听 `0.0.0.0:8000`，`worker.max_processes: 8`，`principal_key: manual` |
| [deploy/config/schedules.example.yaml](../deploy/config/schedules.example.yaml) | CLI 定时调度器样例（`Asia/Shanghai`） | 包含工作日盘后码表刷新、日常行情信号派生及周六合约池滚动回测 3 条计划 |

各字段的类型、默认值与路径解析规则详见 [后端启动参数与配置清单](../doc/05-后端启动参数与配置清单.md)。

## CLI 任务模板（8 个）

所有任务 YAML 均采用 `version: 1` 声明式结构，并由 `tools/validate_cli_templates.py` 统一校验（以 `strategy-studio` 开头的公共配置文件自动排除）：

| 模板文件 | 任务类型（`kind`） | 默认样本 / 目标 | 用途与关键配置 |
| --- | --- | --- | --- |
| [cli-single-instrument-signal.example.yaml](cli-single-instrument-signal.example.yaml) | `instrument_pipeline` | `510300.SS` | 下载单合约 `1d` 日线，仅计算 `ema` 指标与 `ema_cross_20_100` 信号（不回测） |
| [cli-single-instrument-signal-backtest.example.yaml](cli-single-instrument-signal-backtest.example.yaml) | `instrument_pipeline` + `signal_backtest` | `510300.SS` | 同步日线、计算 `ema_cross_20_100` 并执行 `realistic` 信号回测（`stop_loss_pct: 20.0`，含 `buy_hold`/`dca_weekly`/`dca_monthly` 对照），输出 HTML 至 `outputs/cli-reports` |
| [cli-market-signal-pipeline.example.yaml](cli-market-signal-pipeline.example.yaml) | `market_signal_pipeline` | `symbol_pool: all`（全部启用池，含 `global_indices`） | 日常行情同步与阶段 2 派生（`max_processes: 4`、`compute_workers: 12`、`console_display: plain`），计算 `ema_cross_20_100` 与 `ema_cross_20_100_fast_rising_filtered` 等信号并维护读模型 |
| [cli-market-universe-refresh.example.yaml](cli-market-universe-refresh.example.yaml) | `market_universe_refresh` | `CN`（沪深北 A 股）与 `HK`（港股主板） | 从东方财富全量刷新 A 股与港股主板码表快照并回填占位名称 |
| [cli-symbol-pool-update.example.yaml](cli-symbol-pool-update.example.yaml) | `symbol_pool_update` | `pool: all` | 在线更新全部 6 个支持自动同步的指数成分池（`csi_300`、`sse_50`、`star_50`、`csi_a500`、`chi_next_50`、`hstech`） |
| [cli-symbol-pool-csv-import.example.yaml](cli-symbol-pool-csv-import.example.yaml) | `symbol_pool_csv_import` | `../samples/symbol-pool-quotes.csv` → `yahoo_quote_sample` | 将样例代码归一化为 Yahoo symbol 并写入按日版本化合约池，详见 [CSV 合约池导入](../doc/CSV合约池导入.md) |
| [cli-symbol-pool-rolling-signal-backtest.example.yaml](cli-symbol-pool-rolling-signal-backtest.example.yaml) | `symbol_pool_signal_backtest` | `sse_50`、`csi_300`、`hstech` | 对 3 个指数池运行 10 年总跨度 / 5 年窗口 / 1 年步长滚动信号回测，输出池级 HTML 至 `outputs/cli-reports/pools` |
| [cli-hstech-market-signal-perf-test.yaml](cli-hstech-market-signal-perf-test.yaml) | `market_signal_pipeline` | `symbol_pool: hstech`（固定 30 只） | **唯一的 CLI 黑盒性能回归基线模板**：跳过下载（`skip_download_stage: true`）、强制阶段 2 重算（`force_derivative_recalculation: true`）、`compute_workers: 12`、`console_display: compact` |

## 校验与预览命令

修改任何任务模板或新增本地副本后，先校验再预览计划：

```powershell
# 校验 config/ 下全部 CLI 任务模板
python tools/validate_cli_templates.py

# 仅校验单个模板
python strategy_studio_cli.py --config config/cli-market-signal-pipeline.example.yaml --action validate

# 打印执行计划（不执行下载与写库）
python strategy_studio_cli.py --config config/cli-market-signal-pipeline.example.yaml --action dry-run
```

> 调整日常模板 `cli-market-signal-pipeline.example.yaml` 的运行时设置时，需按 [项目协作规则](../AGENTS.md) 同步评估 `cli-hstech-market-signal-perf-test.yaml` 与 [CLI 信号派生性能基线](../doc/cli-信号计算性能优化.md)，并保留性能模板的专属基线参数。
