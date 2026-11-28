# K 线定投滚动胜率研究

在 `/market-data/kline`（日线模式）右侧研究面板切换到「定投胜率」，可以基于标的完整的本地历史日线，在**任意历史起点**上统一运行普通定投、支付宝均线、支付宝涨跌幅与蛋卷智能定投 4 种算法，评估不同持有期限下的历史盈利概率、收益分布与最差路径风险。引擎版本当前为 `dca-rolling-v9`，实现见 [strategy_studio/domains/dca/rolling.py](../strategy_studio/domains/dca/rolling.py)。

## 滚动窗口与胜负口径

- **样本起点**：本地历史中每个满足 `add_months(起点日, 13) <= 最后交易日` 的交易日均作为一个候选起点；每个起点独立建立空仓账户，并按起点前已知行情设定基准参数（避免未来信息泄露）。
- **持有期限（月）**：最短持有期限为 `MIN_MONTHS = 13` 个自然月，逐月递进至历史覆盖的最长整月。到期日若遇休市，向后取第一个真实交易日（`bisect_left`）；尚未覆盖到期日的起点不纳入该期限样本。
- **盈亏判定**：
  - 到期资产 = 期末持仓市值 + 剩余账户现金（含分红与结转预算），盈亏 = 到期资产 − 实际累计投入。
  - 盈亏金额按分（`ROUND_HALF_UP`）舍入后：**严格大于 `0`** 计为盈利（`win_count`）；等于 `0` 单列持平（`flat_count`）；小于 `0` 计为亏损（`loss_count`）。
  - 不可评估起点（如均线预热不足、区间无注资或无成交）不计入有效分母，单独汇总至 `unavailable_count` 及 `unavailable_reasons`。
  - **有效到期胜率**：`win_rate_pct = round(win_count / sample_count × 100, 4)`。
- **分布与配对对比**：每个持有期限返回有效样本数、盈利比例、收益率中位数、`P10 / P90` 分位数、最好与最差到期窗口（支持一键重放最差窗口），同时提供「共同有效起点」上的算法配对差异及持仓过程回撤、连亏与未回本风险指标。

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

- **起点分组与耗时预估**：引擎先通过 `group_rolling_starts()` 合并共享相同 `account_key` 执行计划的相邻起点；`POST /api/market-data/dca-rolling-context` 运行 3 组试算估算总耗时，预估耗时 `<= 1000ms`（`AUTO_BUDGET_MS`）时返回 `auto_allowed: true`（前端自动开始），否则等待用户确认。
- **多进程并发与流式返回**：`POST /api/market-data/dca-rolling` 按快照指纹执行，大计算量（工作量 `>= 600,000`）自动启用 `spawn` 模式 `ProcessPoolExecutor`（最多 `MAX_WORKERS = 4` 进程，每批 4 组），并通过全局 `BoundedSemaphore(1)` 与 8 槽 LRU 缓存控制单机资源占用。响应采用 `application/x-ndjson`（`Cache-Control: no-store, no-transform`、`X-Accel-Buffering: no`）持续推送 `progress`、`result` 或 `error` 事件。
- **断开即取消**：用户切换标的、修改参数或关闭页面断开连接时，服务端通过 `_CancellableEvents` 立即终止子进程池释放 CPU。

## 验证入口

```powershell
# 运行滚动胜率引擎与接口单测
python -m pytest tests/服务层单测/test_dca_rolling.py tests/服务层单测/test_dca_rolling_execution.py tests/Web接口契约/test_api_dca_rolling.py -q

# 运行滚动胜率基准耗时采集
python tools/measure_dca_rolling.py --bars 300 400 800 --workers 4
```

定投账户执行规则详见 [K 线历史定投与持仓模拟](K线智能定投收益对比.md)，多标的整池滚动胜率任务见 [股票池定投对比](股票池定投对比.md)。
