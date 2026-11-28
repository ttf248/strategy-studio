# Signals 查询读模型与一致性协议

`/signals`（信号预览）的底层事实来自 `market_data_signal_segments`、`market_data_bars`、`symbol_pools` 等业务表。为支撑跨市场、跨合约池的大样本筛选、累计收益曲线及交易活动热力图，系统同时维护一套可随时重建的 **Signals 查询读模型** 与基于触发器的 **全局数据版本号机制**。核心实现位于 [signal_read_models.py](../strategy_studio/persistence/repositories/signal_read_models.py)、[read_model_queries.py](../strategy_studio/domains/signals/read_model_queries.py) 与 [query_api.py](../strategy_studio/domains/signals/query_api.py)。

## 读模型与版本表结构

| 表名 | 作用域 / 键 | 用途 |
| --- | --- | --- |
| `signal_segment_read_models` | PK `segment_id`（级联关联 `market_data_signal_segments`） | 宽索引筛选窄表，冗余 `signal_key`、`parameter_hash`、`market`、`currency`、`symbol`、`signal`、`signal_status`、`start_date`/`end_date`、`holding_days`、`direction_return`、`is_win`、`max_gain`、`max_drawdown` 与 `data_version` |
| `signal_segment_pool_memberships` | UK `(pool_key, segment_id)` | 信号段与合约池的映射关系，避免查询时重复关联成员快照 |
| `signal_segment_daily_pnl` | UK `(segment_id, trade_date)` | 每个信号段按交易日与币种拆分的增量收益（`pnl_delta`、`return_delta`）及 `entry_count`/`exit_count`/`buy_count`/`sell_count` 精确计数，通过 PostgreSQL `COPY ... FROM STDIN` 批量写入 |
| `signal_segment_pnl_rollups` | PK `(bucket_kind, segment_id, bucket_date, currency)`（PG 专属） | 按 `weekly` / `monthly` 预聚合的收益增量与买卖计数，由 `signal_segment_daily_pnl` 的 `AFTER INSERT` 语句级触发器 `trg_signal_segment_daily_pnl_rollups_insert` 自动维护 |
| `signal_segment_pnl_rollup_backfill_state` | PK `series_id`（PG 专属） | 记录周/月滚动聚合回填进度，支持断点续跑 |
| `signal_read_model_versions` | PK `version` | 追踪读模型重建批次状态（`building` -> `ready`）与覆盖日期范围 |
| `signal_data_versions` | PK `shard`（`0..63` 共 64 分片） | 由触发器 `bump_signal_data_version()` 维护的全局数据变更修订号 |
| `signal_segment_filter_presets` | UK `name` | 保存用户在 `/signals` 创建的筛选方案 |

## API 接口契约

路由定义于 [strategy_studio/api/routes/platform.py](../strategy_studio/api/routes/platform.py)：

| 接口 | 方法 | 作用与关键机制 |
| --- | --- | --- |
| `/api/signals/segments/options` | `GET` | 返回信号、市场、合约池、事件选项、已保存方案及 `data_version`；内置 SHA-256 `ETag` 与 `Cache-Control: private, no-cache`（命中返回 `304`） |
| `/api/signals/segments/search` | `POST` | 返回筛选条件下的总数、KPI 汇总、热门标的、分页信号段、`query_key` 与 `data_version` |
| `/api/signals/segments/equity-curve/query` | `POST` | 按筛选条件与 `data_version` 返回分币种累计收益曲线、Top 10 进行中持仓及 `510300.SS` 基准 K 线 |
| `/api/signals/segments/trade-records/query` | `POST` | 按筛选条件与 `data_version` 返回分页闭合交易记录（按 `exit_time, entry_time` 排序） |
| `/api/signals/segments/presets` | `POST` | 创建或覆盖命名筛选方案 |
| `/api/signals/segments/presets/{preset_id}` | `DELETE` | 删除指定筛选方案 |

## 数据版本一致性与 HTTP 409 协议

为避免页面在并发同步或重算期间出现「汇总 KPI、收益曲线与交易记录基于不同数据快照」的错位，系统采用轻量级分片版本号：

1. **64 分片写触发器**：对 `instruments`、`data_providers`、`market_data_series`、`market_data_signal_segments`、`symbol_pools`、`symbol_pool_members` 6 张表的任意 `INSERT/UPDATE/DELETE/TRUNCATE`，均触发 `bump_signal_data_version()`，递增 `shard = mod(txid_current(), 64)` 的 `revision`，避免单行锁热点。
2. **JS 安全版本号**：`latest_signal_data_version()` 读取 64 个分片并取 SHA-256 前 13 位十六进制作为 52-bit 整数（非 PostgreSQL 环境返回 `0`）。
3. **一致读与自动失效**：`_read_consistently()` 对同一 `query_key` 使用 64 路分段锁，若全局版本变化则立即清空 2.5 秒 TTL 的进程内数据集与基准缓存。读取完成后会二次核对版本号，若期间发生写入则清缓存自动重试 1 次；仍不一致则抛出 `StaleSignalDataVersion`（**HTTP 409**）。
4. **客户端联动**：`equity-curve/query` 与 `trade-records/query` 携带上次 `search` 返回的 `data_version`；若服务端版本已前移，接口直接返回 **HTTP 409**，前端据此重新触发 `search` 刷新整页上下文。

## 事实表路径、读模型快路径与分桶降采样

### 查询路径分工

- **当前生产页面默认路径**：`fetch_signal_segment_search`、`fetch_signal_segment_equity` 与 `fetch_signal_segment_trades` 默认优先走**事实表路径**（`market_data_signal_segments` + `market_data_bars`），以确保盯市逻辑、资金上限过滤（`capital_limits`）与精确口径完全一致；当排序与筛选满足条件下推约束时，列表查询直接在 SQL 中完成 `COUNT(*) + ORDER BY LIMIT/OFFSET`，高胜率/高频门槛则先做窄列预过滤再回表。
- **读模型与 PostgreSQL 聚合快路径**：
  - `fetch_signal_segment_search_read_model` 仅在 PostgreSQL 且未使用 `capital_limits`、排序字段属于白名单时启用，否则自动回退事实表路径。
  - 曲线读模型路径调用 PostgreSQL 函数 `aggregate_signal_segment_pnl(p_segment_ids, p_bucket_kind)`，并严格校验 `COUNT(DISTINCT segment_id) == len(unique_ids)`；只要存在任意信号段覆盖缺失，立即整次查询回退到 K 线重建路径，绝不输出半残曲线。

### 时间分桶与降采样规则

| 路径 | 分桶策略 |
| --- | --- |
| **事实表曲线降采样（`auto`）** | 跨度 `<= 3 年`（1095 天）按 **1 天**；`3–5 年`（1096–1826 天）按 **3 天**；`5–10 年`（1827–3650 天）按 **7 天**；`> 10 年` 按 **30 天**（支持显式指定 `daily` / `3d` / `weekly` / `monthly`）。分桶保留期末累计金额，累加买卖与开平仓精确笔数，单桶展示明细样本上限为 8 条。 |
| **读模型聚合分桶（`auto`）** | 命中信号段数 `> 2000` 走 `weekly`；否则跨度 `> 10 年` 走 `monthly`，`> 5 年` 走 `weekly`，其余走 `daily`。 |

收益曲线的 10,000 本币研究本金、盯市规则与最低资金需求分母定义详见 [信号预览收益口径](04-指标与信号.md#信号预览收益口径signals)。

## 维护、重建与回填工具

日常信号派生成功后会自动按序列调用 `rebuild_signal_read_models_for_series` 重建读模型并提交 `ready` 版本；删除事实信号段会通过外键自动级联清理所有读模型行。

执行全库迁移或手工修复时，可使用以下工具（均支持按序列独立提交、断点重跑；请先在隔离库用有限序列验证）：

```powershell
# 1. 确保数据库迁移到最新版本
python -m alembic upgrade head

# 2. 按序列重建 Signals 读模型（可重复传 --series-id，或用 --limit 限制数量）
python tools/backfill_signal_read_models.py --series-id 12
python tools/backfill_signal_read_models.py --limit 50

# 3. 回填 PostgreSQL 周/月滚动聚合（使用 pg_advisory_xact_lock 防并发冲突，--force 强制重跑）
python tools/backfill_signal_pnl_rollups.py --series-id 12
```

- 在日常 CLI 任务 YAML 中，也可设置 `execution.force_read_model_rebuild: true` 强制刷新目标池的读模型。
- 单序列读模型重建性能剖析可使用 `python tools/perf_rebuild_read_models.py --series-id <ID>`。相关历史验证记录见 [页面性能基线与复测](性能基线与复测.md)。
