# K 线定投滚动回测研究

在 `/market-data/kline`（日线模式）右侧研究面板切换到「滚动回测」，可以基于标的完整的本地历史日线，在**任意历史起点**上统一运行普通定投、支付宝均线、支付宝涨跌幅与蛋卷智能定投 4 种算法（支持可选带入已有持仓），评估不同定投期限下**「历史上多久能回本」**、**「定投到期能赚多少」**以及**历史波动率与风险调整收益分位数**。引擎版本当前为 `dca-rolling-v11`，实现见 [strategy_studio/domains/dca/rolling.py](../strategy_studio/domains/dca/rolling.py)。

## 滚动窗口与胜负口径

- **样本起点**：本地历史中每个满足 `add_months(起点日, 3) <= 最后交易日` 的交易日均作为一个候选起点；每个起点独立建立空仓账户（或按期初持仓输入在对应起点收盘价还原持仓），并按起点前已知行情设定基准参数（避免未来信息泄露）。
- **持有期限（月）**：最短持有期限为 `MIN_MONTHS = 3` 个自然月（支持 3 / 6 / 12 / 24 / 36 / 60 个月等任意月度期限），逐月递进至历史覆盖的最长整月。到期日若遇休市，向后取第一个真实交易日（`bisect_left`）；尚未覆盖到期日的起点不纳入该期限样本。
- **盈亏判定**：
  - 到期资产 = 期末持仓市值 + 剩余账户现金（含分红与结转预算），盈亏 = 到期资产 − 合并总成本（未带入期初持仓时即累计定投投入）。
  - 盈亏金额按分（`ROUND_HALF_UP`）舍入后：**严格大于 `0`** 计为盈利（`win_count`）；等于 `0` 单列持平（`flat_count`）；小于 `0` 计为亏损（`loss_count`）。
  - 不可评估起点（如均线预热不足、区间无注资或无成交）不计入有效分母，单独汇总至 `unavailable_count` 及 `unavailable_reasons`。
  - **有效到期胜率**：`win_rate_pct = round(win_count / sample_count × 100, 4)`。
- **核心分布输出**：
  - **到期收益分布**：输出有效样本数、盈利比例、中位定投本金、`worst / P10 / P25 / P50 / P75 / P90 / best` 收益率与盈亏金额分布（`profit_distribution`），以及最好与最差到期窗口（支持一键跳转 K 线历史区间复盘）。
  - **历史回本周期（`recovery`）**：统计曾亏损或期初水下窗口的回本成功率、已回本/未回本数量、回本自然日分位数（`min / P25 / P50 / P75 / P90 / max`）；带入已有持仓时额外输出相对「旧仓不动」的中位提前回本天数与中位超额盈亏。
  - **波动与风险调整收益分位数（`volatility`）**：输出 `annualized_volatility_pct`、`downside_volatility_pct`、`sharpe_ratio`、`sortino_ratio`、`calmar_ratio` 与 `ulcer_index` 的 `mean / P50 / P90`。

> 不同持有期限的可成熟起点范围不同，且相邻起点的持有区间存在重叠，解读时应结合有效样本数、起点时间跨度与过程回撤。

## 历史盈利期限门槛

引擎通过 `strategy_thresholds()` 自动评估各算法的三项历史盈利里程碑，必须先满足**合格样本门槛（`threshold_eligible`）**：

- 有效起点数 `sample_count >= 30`（`MIN_THRESHOLD_SAMPLES = 30`）
- 起点时间跨度 `entry_span_days >= 365` 天（`MIN_ENTRY_SPAN_DAYS = 365`）
- **零不可评估起点**（`sample_count == eligible_count`）

| 指标字段 | 界面含义 | 判定规则 |
| --- | --- | --- |
| `first_90_months` | 首次达到 90% 胜率期限 | 首个满足 `threshold_eligible` 且 `win_rate_pct >= 90` 的持有月数 |
| `first_all_win_months` | 历史首个全盈利期限 | 首个满足 `threshold_eligible` 且 `win_rate_pct == 100` 的持有月数 |
| `sustained_all_win_months` | 历史持续全盈利起始期限 | 最早满足 `threshold_eligible` 的月数，且该期限及**之后全部已成熟月度期限**均满足零不可评估且 `win_rate_pct == 100`（末尾小样本不会单独建立门槛，但会参与持续性检验） |

若历史样本中未满足条件，界面明确展示「未观察到」。所有期限结论仅描述已观察的历史样本，不构成未来收益保证。

## 计算加速、流式接口与防竞态

- **起点分组、抽样与持久化缓存**：支持 `start_step = "daily"`（逐交易日精确）或 `"weekly"`（每 ISO 周首交易日快速抽样）；引擎通过 `group_rolling_starts()` 合并等价账户计划，`POST /api/market-data/dca-rolling-context` 试算估时；结果同时缓存至进程 LRU 与本地 `data/cache/dca_rolling/{fingerprint}.json.gz` 持久化目录（最多保留 128 份），服务重启后自动复用。
- **可视化图表与导出**：前端提供到期胜率曲线、到期收益率分位数扇形图（`P10/P25/P50/P75/P90`）、6 档回本耗时分布柱状图（`recovery.bins`）、一键跳转 K 线历史区间复盘及 CSV / Markdown 导出。
- **多进程并发与流式返回**：`POST /api/market-data/dca-rolling` 按快照指纹执行，大计算量（工作量 `>= 600,000`）自动启用 `spawn` 模式 `ProcessPoolExecutor`（最多 `MAX_WORKERS = 4` 进程，每批 4 组），并通过全局 `BoundedSemaphore(1)` 与 8 槽 LRU 缓存控制单机资源占用。响应采用 `application/x-ndjson`（`Cache-Control: no-store, no-transform`、`X-Accel-Buffering: no`）持续推送 `progress`、`result` 或 `error` 事件。
- **断开即取消**：用户切换标的、修改参数或关闭页面断开连接时，服务端通过 `_CancellableEvents` 立即终止子进程池释放 CPU。

## 验证入口

```powershell
# 运行滚动胜率引擎与接口单测
python -m pytest tests/服务层单测/test_dca_rolling.py tests/服务层单测/test_dca_rolling_execution.py tests/Web接口契约/test_api_dca_rolling.py -q

# 运行滚动胜率基准耗时采集
python tools/measure_dca_rolling.py --bars 300 400 800 --workers 4
```

定投账户执行规则与波动指标口径详见 [K 线历史定投与回本分析](K线智能定投收益对比.md)，多标的整池滚动回测任务见 [股票池定投对比](股票池定投对比.md)。
