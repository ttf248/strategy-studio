# CLI 信号派生性能基线与复测指南

本文件定义 Strategy Studio **唯一的 CLI 黑盒性能回归基线**、复测环境配置、阶段分析方法以及历史实测记录。根据仓库规则（[AGENTS.md](../AGENTS.md)），禁止新增其他 CLI 性能模板或另设小样本替代。

## 固定黑盒性能基线模板

固定模板位于 [config/cli-hstech-market-signal-perf-test.yaml](../config/cli-hstech-market-signal-perf-test.yaml)，核心锁定参数如下：

| 参数 | 固定值 | 说明 |
| --- | --- | --- |
| `symbol_pool` | `hstech` | 固定恒生科技 30 只成分股 |
| `download_intervals` / `interval` | `[1d]` / `all` | Yahoo 日线（`period_by_interval: {"1d": ""}`） |
| `skip_download_stage` | `true` | 跳过阶段 1 网络下载，隔离外部网络抖动 |
| `force_derivative_recalculation` | `true` | 强制执行阶段 2 指标与信号全量重算 |
| `force_read_model_rebuild` | `false` | 按正常派生逻辑维护读模型 |
| `indicator_keys` / `signal_keys` | `[ema]` / `[ema_cross_20_100]` | 聚焦基础双均线指标与信号派生链路 |
| `max_processes` / `compute_workers` | `8` / `12` | 固定并发上限 |
| `derivative_memory_limit_mb` / `derivative_batch_symbols` | `auto` / `auto` | 自动内存与分片预算 |
| `console_display` | `compact` | 紧凑进度视图 |

黑盒回归分别使用完整工作台配置与最小流水线清单 `--modules market_data,symbols,indicators,signals` 执行同一固定模板，校验耗时上限、落库结果与读模型覆盖。两次运行采用相同的恒生科技样本和派生设置。

## 复测步骤

仅在执行性能优化任务时运行性能测试作为对照。所有复测须在**已有冻结行情的独立隔离 PostgreSQL 数据库**中完成，并确保改前与改后使用相同的数据库快照、模板和硬件环境。

### 1. 配置测试运行文件

复制 [tests/test-runtime.example.yaml](../tests/test-runtime.example.yaml) 为 `tests/test-runtime.local.yaml`，配置以下节点：

- `database.allowed_names`：加入目标隔离测试库名。
- `perf.enabled: true`
- `perf.market_signal_base_config`：指向隔离库公共 YAML 的仓库相对路径（留空会跳过实库 CLI 用例）。

### 2. 执行性能套件或单次 CLI 采集

```powershell
# 运行 CLI 市场信号流水线性能套件（含序列化、增量规划、5531 新鲜序列零读盘规划及两次黑盒 CLI 基线校验）
python -m pytest tests/perf/test_perf_market_signal_pipeline.py -q

# 或通过统一性能入口运行全部 perf 用例
python tools/run_perf.py --suite all

# 手工执行单次黑盒 CLI 采集（将 base-config 替换为实际隔离库配置）
python strategy_studio_cli.py --base-config config/strategy-studio-perf.local.yaml --config config/cli-hstech-market-signal-perf-test.yaml
```

> 建议先预热一次，再连续采集至少 3 次稳定运行的中位数墙钟、各阶段耗时、峰值内存与写入行数。

## 派生流水线结构与正确性核对

1. **阶段 1（行情同步）**：拉取 K 线与公司行动，维护 `content_revision` 与 `content_dirty_from`。
2. **阶段 2（分片派生）**：先批量查询序列内容版本与派生参数指纹——新鲜命中时零 K 线读取直接跳过（性能测试守护 5,531 个新鲜序列规划耗时 `<= 1.0s` 且 `market_data_read_queries == 0`）；存在新增或修订时按脏区间判定能否增量计算，必要时全量回算并按分片预加载 -> 计算 -> 持久化 -> 更新读模型。
3. **优化正确性验收**：任何性能优化前后，必须按业务键逐字段核对行情与复权、指标、信号点、事件、闭环/进行中信号段、读模型覆盖、滚动聚合与水位完全一致；同时验证新鲜跳过、追加行情、历史复权修订、参数变更以及任务取消/失败恢复场景。

## 历史性能基线记录

表中「指标累计」「信号累计」为计算线程累计耗时，「预加载」「写库」「总计」为阶段墙钟时间，数据均取自当时隔离库与本机环境：

| 日期 | 口径 / 变更说明 | 预加载 | 指标累计 | 信号累计 | 写库 | 总计 | 写入行数 | 核心结论 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 2026-07-18 | 强制全量基线：所有冲突指标行均执行 UPDATE，Signals 读模型全量删建 | 2.261s | 2.694s | 9.580s | 4.305s | 8.104s | 76,932 | 写库为主要墙钟瓶颈；读模型删建累计 CPU 约 18s |
| 2026-07-18 | 指标 `ON CONFLICT` 仅在数值变化时更新；输入指纹未变的强制重算复用读模型 | 1.753s | 2.177s | 9.614s | 2.451s | 5.679s | 966 | 总计降低 **29.9%**，写库降低 **43.0%**；避免无意义 WAL 与读模型重建 |
| 2026-10-24 | 优化前对照（恒生科技 30 只、78,606 根日线，三次稳定运行中位数） | 0.723s | 2.077s | 7.641s | 2.434s | 4.715s | 980 | CLI 进程墙钟中位数 7.108s；暴露出重复强制重算会级联清空读模型的问题 |
| 2026-10-24 | 保留闭环段 ID、补齐读模型覆盖检查、批量增量规划（同模板与数据） | 0.718s | 2.217s | 7.629s | 2.513s | 4.845s | 980 | CLI 进程墙钟中位数 7.109s，读模型保持完整；日常增量规划从 90 次 SQL / 43.60 ms 降至 **4 次 SQL / 19.61 ms** |

> 更早期的逐轮性能实验与实库修复记录可通过 `git log -- "doc/cli-信号计算性能优化.md"` 查阅。日常流水线与配置关系见 [CLI 使用与编排](01-CLI使用与编排.md) 与 [行情数据表关联](06-行情数据表关联.md)。
