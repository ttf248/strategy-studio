# CLI 使用与编排

Strategy Studio 以声明式 YAML 任务作为 CLI 核心工作方式。日常数据下载、码表刷新、合约池维护、指标与信号派生、回测导出及定时调度均通过根目录的 `strategy_studio_cli.py` 驱动（历史入口 `main.py` 已退役，调用将提示新入口并以退出码 `2` 退出）。

## 命令行入口与动作

在仓库根目录执行：

```powershell
# 1. 校验任务 YAML（不写库）
python strategy_studio_cli.py --config config/cli-single-instrument-signal-backtest.example.yaml --action validate

# 2. 预览执行计划（不执行下载与计算）
python strategy_studio_cli.py --config config/cli-single-instrument-signal-backtest.example.yaml --action dry-run

# 3. 执行任务（--action 默认为 run）
python strategy_studio_cli.py --config config/cli-single-instrument-signal-backtest.example.yaml
```

### 全部参数与 `--action` 列表

| 参数 | 说明 |
| --- | --- |
| `--action` | 执行动作，默认 `run`，可选 `run`、`validate`、`dry-run`、`schedule`、`init-db`、`check-db`、`check-runtime` |
| `--config` | 任务 YAML 路径（`run`/`validate`/`dry-run` 必填，且文件名不得以 `strategy-studio` 开头）；`schedule` 模式下为调度 YAML 路径；`init-db`/`check-db`/`check-runtime` 模式下可作为 `--base-config` 的简写别名（不可与 `--base-config` 同时传入） |
| `--base-config` | 公共运行配置路径，默认优先读取 `config/strategy-studio.local.yaml`，不存在时回退到 `config/strategy-studio.example.yaml` |
| `--once` | 仅用于 `--action schedule`，只检查当前分钟并执行到期项后退出 |

| `--action` | 行为说明 |
| --- | --- |
| `validate` | 解析并校验任务 YAML / JSON 的全部字段与取值边界，输出任务摘要 |
| `dry-run` | 展示任务执行计划，不执行实际下载与业务写库 |
| `run` | 在 CLI 进程中直接执行任务链，通过执行编号串联日志 |
| `schedule` | 启动分钟级定时调度循环，按调度 YAML 触发任务并按需发送飞书通知 |
| `init-db` | 创建目标数据库（如不存在）、执行 Alembic 迁移并初始化内置模板与研究池 |
| `check-db` | 检查 PostgreSQL 连通性与基础状态 |
| `check-runtime` | 检查运行配置、数据库、队列及平台心跳状态 |

**退出码约定**：`0` 表示执行成功；`1` 表示任务执行失败；`2` 表示配置或参数校验失败；`130` 表示用户按 `Ctrl+C` 中断。

> 内部还保留按子命令组织的管理入口（如 `symbol-pool update`、`symbol-pool sync-fixed`、`rebuild-coverage`、`indicators-backfill`、`macro-sync`、`platform-cleanup-jobs` 等），供运维脚本与测试调用；日常研究推荐统一通过 `strategy_studio_cli.py` 与 YAML 任务编排完成。

## 任务 YAML 结构与 `execution` 选项

任务配置支持 `.yaml` / `.yml` 与 `.json`，顶层包含 4 个节点：

```yaml
version: 1 # 必填，当前仅支持 1
execution: # 可选，并发、重算与终端显示控制
  max_processes: 4
  compute_workers: 12
  skip_download_stage: false
  force_derivative_recalculation: false
  force_read_model_rebuild: false
  progress_interval_seconds: 15
  console_display: compact
  derivative_memory_limit_mb: auto
  derivative_batch_symbols: auto
market_data_runtime: # 可选，临时覆盖公共配置中的行情与派生默认参数
  download_intervals: ["1d"]
  derivative:
    indicator_keys: ["ema"]
    signal_keys: ["ema_cross_20_100"]
    signal_parameters:
      ema_cross_20_100_filtered:
        min_slow_slope_return: 0.001
    include_short_segments: false
tasks: # 必填，非空任务数组，按顺序执行
  - kind: ...
```

### `execution` 全部字段与约束

| 字段 | 默认值 | 取值范围 / 约束 | 说明 |
| --- | --- | --- | --- |
| `max_processes` | 继承公共配置 `cli.max_processes`（兜底 `1`） | `1..8` | 行情下载与子进程并发上限 |
| `compute_workers` | 自动（`min(16, max(1, CPU核数×2))`） | `1..32` | 阶段 2 指标与信号派生并发线程/进程上限 |
| `skip_download_stage` | `false` | 布尔 | 跳过阶段 1 行情下载，直接基于本地已有行情执行派生 |
| `force_derivative_recalculation` | `false` | 布尔 | 忽略内容版本新鲜度检查，强制重算指标与信号 |
| `force_read_model_rebuild` | `false` | 布尔 | 强制重建 Signals 查询读模型 |
| `progress_interval_seconds` | `15` | `5..300`（秒） | 非交互或文本进度刷新间隔 |
| `console_display` | `compact` | `compact` / `detailed` / `plain` | 交互终端展示模式（日常批量模板使用 `plain`） |
| `derivative_memory_limit_mb` | `auto` | `auto` 或 `>= 256` | 派生分片内存预算（MiB） |
| `derivative_batch_symbols` | `auto` | `auto` 或 `8..256` | 派生初始每批合约数 |

## 支持的 7 种任务类型（`tasks[].kind`）

| `kind` | 核心用途 | 必填字段 | 常用可选字段 |
| --- | --- | --- | --- |
| `instrument_pipeline` | 下载单个合约行情并维护指标与信号 | `symbol` | `proxy`、`force`（默认 `false`） |
| `market_universe_refresh` | 刷新东方财富全市场股票码表快照 | `market`（仅支持 `CN` / `HK`） | `max_symbols`（别名 `limit`） |
| `symbol_pool_update` | 在线更新支持的指数成分股池 | `pool`（`csi_300`、`sse_50`、`star_50`、`csi_a500`、`chi_next_50`、`hstech` 或 `all`） | — |
| `symbol_pool_csv_import` | 从本地报价 CSV 归一化代码并写入按日版本化合约池 | `csv_path`、`pool_key`（`^[a-z0-9][a-z0-9_-]{1,63}$`）、`pool_name` | `description`、`source_date`、`version_date`、`strict`（默认 `false`） |
| `market_signal_pipeline` | 批量下载行情并执行分片指标、信号与读模型派生 | `symbol_pool`（别名 `symbol_set`）与 `market` 至少填一项；同时填写时取交集 | `interval`（`all`/`1d`/`15m`/`1m`，默认 `all`）、`signal_keys`（默认 `["ema_cross_20_100"]`）、`force_download`（别名 `force`）、`max_symbols`、`proxy`、`include_historical_pool_members`（默认 `false`） |
| `signal_backtest` | 基于已派生信号事件执行单标的回测并导出报告 | `symbol`、`signal_key` | `interval`（默认 `1d`）、`signal_parameters`、`entry_event_types`、`exit_event_types`、`execution_profile`（默认 `realistic`）、`benchmark`、`benchmarks`、`position_sizing_kind`、`risk_per_trade_pct`、`commission_bps`、`slippage_bps`、`max_position_ratio`、`stop_loss_pct`、`cooldown_bars`、`left_side_policy`、`force_exit_loss_pct`、`validation_start`/`validation_end`/`lookback_days`/`validation_ratio`、`export`、`in_memory`（布尔）、`cache_payload`；滚动窗口字段 `years_total`/`window_years`/`step_years`/`end_date`（需 `in_memory: true`） |
| `symbol_pool_signal_backtest` | 对整个合约池运行多标的滚动窗口信号回测并输出池级汇总报告 | `symbol_pool`（别名 `symbol_set`）、`signal_key` | 除回测与导出字段（不支持 `export.format: pdf`）外，还包括 `years_total`（默认 `10`）、`window_years`（默认 `5`）、`step_years`（默认 `1`）、`end_date`、`download`（默认 `true`）、`force_download`、`download_limit`、`max_symbols`、`jobs`、`in_memory`（三态：`false` / `true` / `fast_persist`）、`in_memory_workers`、`cache_payload` |

所有内置样例模板清单见 [配置模板目录](../config/README.md)。

## 推荐的日常研究流水线

1. **维护研究样本**：在线指数池用 `symbol_pool_update`，本地报价清单用 `symbol_pool_csv_import`（详见 [CSV 合约池导入](CSV合约池导入.md)）。每个合约池按 `version_date` 保存成员快照，默认读取最新版本；若需回溯历史曾经入选过的标的，可在 `market_signal_pipeline` 中设置 `include_historical_pool_members: true`。
2. **刷新市场码表（按市场取样时）**：运行 `cli-market-universe-refresh.example.yaml` 刷新 CN 与 HK 快照。刷新成功会原子替换目标市场快照并回填占位名称，失败则保留上一份有效快照。CN 码表中标记为 `delisted` 的代码会在下载与派生前自动跳过，同时保留其历史行情与历史成员记录。
3. **批量同步行情与派生信号**：运行 `cli-market-signal-pipeline.example.yaml`。日常模板配置 `symbol_pool: all`，自动去重展开全部已启用研究池（含 18 只「全球指数合集」`global_indices`）。系统先依据序列内容版本和参数指纹批量判断新鲜度——未变化的合约直接跳过 K 线读取与计算；需要计算的合约按有界分片完成指标、信号与读模型更新。
4. **回测或打开工作台研究**：通过 `signal_backtest` / `symbol_pool_signal_backtest` 生成静态报告（回测应使用与派生一致的 `signal_parameters`），或启动 Web 工作台在 `/market-data/kline`、`/signals`、`/dca-pools` 中交互分析。

## 终端进度展示

`execution.console_display` 支持三种显示风格：

- `compact`（默认）：交互式终端优先展示剩余工作量、阶段进度、耗时与基于完整分片吞吐估算的 ETA。
- `detailed`：在紧凑视图基础上展开更细粒度的资源与分片信息。
- `plain`：纯逐行日志输出，适合重定向到文件或 Windows 任务计划程序（日常模板默认使用 `plain`）。

市场流水线会分别跟踪计算、落库与最终完成状态，并在结束时统计成功、下载失败、派生失败与跳过数量。性能分析与固定复测基线见 [CLI 信号派生性能基线](cli-信号计算性能优化.md)。

## 定时调度（`--action schedule`）

调度器通过独立的调度 YAML 定义定时触发规则，样例位于 [deploy/config/schedules.example.yaml](../deploy/config/schedules.example.yaml)：

```yaml
version: 1
timezone: Asia/Shanghai
defaults:
  max_processes: 4
  poll_interval: 1.0
  notify_feishu: true

schedules:
  - name: 刷新 A 股 + 港股全市场码表
    enabled: true
    config: ../../config/cli-market-universe-refresh.example.yaml
    weekdays: [mon, tue, wed, thu, fri]
    times: ["15:35"]
```

### 调度规则要点

- **路径解析**：每条调度项的 `config` 若为相对路径，按**调度 YAML 文件所在目录**解析；调度 YAML 自身若通过公共配置 `scheduler.config` 引用，则按公共配置所在目录解析。
- **触发条件**：`times` 为 `HH:MM` 列表；`weekdays` 支持 `0..6`（周一至周日）或 `mon`..`sun` / `monday`..`sunday`，省略表示每天触发。同一调度项在同一分钟内最多触发一次，跨日自动清理旧触发记录。
- **执行与通知**：到期任务在当前调度进程内执行；若开启 `notify_feishu` 且公共配置启用了 `feishu.enabled: true`，任务结束后自动推送中文执行摘要（含状态、执行编号、成功/失败数、耗时与错误片段）。通知异常不会中断调度循环。

启动命令：

```powershell
# 常驻运行调度循环
python strategy_studio_cli.py --action schedule --config deploy/config/schedules.local.yaml

# 仅检查当前分钟（适合由外部 cron 或任务计划驱动）
python strategy_studio_cli.py --action schedule --config deploy/config/schedules.local.yaml --once
```

Windows 任务计划程序的无交互定时调用方式见 [Windows 定时流水线](02-部署·运维·开发.md#windows-定时流水线)。
