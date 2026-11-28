# 信号归因数据接口

[采集脚本](../scripts/collect_signal_analysis_data.py) 默认访问 `http://127.0.0.1:8000`，支持 `--base-url`。脚本禁用代理访问本机服务。服务启动、配置和健康检查见 [部署指南](../../../../doc/02-部署·运维·开发.md)。

| 接口 | 用途 |
| --- | --- |
| `GET /health` | 检查服务 |
| `POST /api/signals/segments/search` | 获取全历史和所选范围的摘要、分页段明细 |
| `GET /api/market-data/chart-summary` | 按 symbol 读取合约及行情覆盖 |
| `GET /api/market-data/research-catalog` | 读取信号定义及事件 |
| `GET /api/market-data/bars` | 按 symbol、周期与区间读取标的和基准价格路径 |

## 搜索与分页

全历史基线以 `start_year=1970` 到当前年份查询。单年使用一致的起止年份。K 线可视范围使用 `start_date` 和 `end_date`，格式为 YYYY-MM-DD。有精确日期范围时优先采用日期。筛选按段的 `start_time` 纳入，跨年度段归开仓年份。

```json
{
  "symbol": "1810.HK",
  "signal_keys": ["ema_cross_20_100"],
  "start_date": "2024-01-01",
  "end_date": "2024-12-31",
  "page": 1,
  "page_size": 100,
  "sort_by": "start_time",
  "sort_order": "asc"
}
```

每页最多 100 条。逐页校验 `query_key`、`data_version` 和总数，发生变化后重新采集。需要基线摘要时可用一条结果的页面，归因范围必须取完所有页。

## 价格、收益和字段

| 字段 | 含义 |
| --- | --- |
| `segment_id`、`signal_key`、`direction` | 段标识、定义和方向 |
| `start_time`、`end_time`、`latest_date` | 起点、闭环终点、进行中段的盯市日 |
| `direction_return`、`since_ret` | 方向收益与标的原始涨跌，均按小数存储 |
| `benchmark_return` | 后端返回的同期基准持有收益 |
| `directional_benchmark_return`、`excess_vs_csi300` | 采集脚本按方向换算后的基准和收益差 |
| `analysis_metrics` | 当前范围聚合，用于与原始段和全历史摘要对照 |

优先使用后端的基准结果。采集脚本还读取完整路径用于叙述走势，缺失时可用同期区间内首尾可用价格补充，并保留价格差异警告。基准默认 `510300.SS`。报告中说明覆盖差异，缺失指标保留为空。公司财报、行业与宏观事实使用外部可验证资料。 [归因框架](analysis-framework.md)
