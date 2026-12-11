# EMA20/EMA100 快线持续上涨过滤（`ema_cross_20_100_fast_rising_filtered`）

`ema_cross_20_100_fast_rising_filtered` 在 [EMA20/EMA100 基础信号](signals-ema-cross-20-100.md) 之上改用**快线动量拐头即退出**的出场机制，用于对比「快线动能走弱时提前锁盈/止损」与「等待慢速死叉退出」之间的收益回撤差异。

## 参数与默认配置

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_span` | `20` | 快速 EMA 周期 |
| `slow_span` | `100` | 慢速 EMA 周期 |

## 入场、持仓与出场判定

- **入场条件（`fast_rising_golden_cross`）**：
  - 发生金叉（上一根 `ema20 <= ema100` 且本根 `ema20 > ema100`），**并且**金叉当日快线未下跌（`ema20[t] >= ema20[t - 1]`，即 `fast.diff() >= 0`）。
- **持仓维持**：入场进入 `bullish` 状态后，只要快线持续上涨或走平（`ema20[t] >= ema20[t - 1]`），即继续保持信号段。
- **出场条件（`fast_ema_turn_down`）**：入场后首次出现快线严格低于前一根（`ema20[t] < ema20[t - 1]`，即 `fast.diff() < 0`），当根 K 线立即触发 `fast_ema_turn_down` 并结束当前做多信号段（后续重新入场需等待下一次新的有效金叉）。

> 该信号已默认纳入日常任务模板 [cli-market-signal-pipeline.example.yaml](../../config/cli-market-signal-pipeline.example.yaml)，回测同样按收盘确认、下一根 K 线开盘撮合执行。

[信号目录](README.md) · [回测口径](../03-策略、回测与报告.md)
