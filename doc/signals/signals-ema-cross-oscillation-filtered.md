# EMA20/EMA100 震荡过滤（`ema_cross_20_100_oscillation_filtered`）

`ema_cross_20_100_oscillation_filtered` 在 [EMA20/EMA100 基础信号](signals-ema-cross-20-100.md) 之上增加**金叉前连续偏空根数门槛**，旨在过滤快慢线在黏合震荡区内短时间反复穿越产生的噪音信号。

## 参数与默认配置

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_span` | `20` | 快速 EMA 周期 |
| `slow_span` | `100` | 慢速 EMA 周期 |
| `min_bearish_bars_before_cross` | `15` | 金叉前连续严格偏空（`ema20 < ema100`）的最少 K 线根数 |

## 过滤规则与状态机

- **连续偏空计数**：统计截至金叉前一根 K 线为止，连续满足 `ema20 < ema100` 的根数（若出现 `ema20 == ema100` 或 `ema20 > ema100`，连续计数归零）。
- **入场与出场事件**：
  - 仅当金叉发生且此前连续偏空根数 `>= min_bearish_bars_before_cross` 时，触发入场事件 `oscillation_filtered_golden_cross`，状态切入 `bullish`。
  - 处于 `bullish` 状态后遇到死叉（快线由 `>= 慢线` 转为 `< 慢线`），触发出场事件 `death_cross`，状态切回 `bearish` 并闭合信号段。

## 参数覆盖示例

```yaml
market_data_runtime:
  derivative:
    signal_parameters:
      ema_cross_20_100_oscillation_filtered:
        min_bearish_bars_before_cross: 15
```

该变体不要求慢线已明显抬头，适合与 [趋势过滤变体](signals-ema-cross-trend-filtered.md) 对照观察早期反转样本。

[信号目录](README.md) · [联合过滤变体](signals-ema-cross-filtered.md) · [回测口径](../03-策略、回测与报告.md)
