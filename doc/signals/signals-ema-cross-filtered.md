# EMA20/EMA100 趋势与震荡过滤（`ema_cross_20_100_filtered`）

`ema_cross_20_100_filtered` 将 [趋势过滤](signals-ema-cross-trend-filtered.md) 与 [震荡过滤](signals-ema-cross-oscillation-filtered.md) 合并为双重入场门槛，在保持 [基础 EMA 交叉](signals-ema-cross-20-100.md) 退出逻辑不变的前提下，同时过滤弱势下跌反弹与均线黏合震荡。

## 参数与默认配置

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_span` | `20` | 快速 EMA 周期 |
| `slow_span` | `100` | 慢速 EMA 周期 |
| `slow_slope_lookback` | `20` | 慢线涨幅回看根数 |
| `min_slow_slope_return` | `0.02` | 慢线回看区间最小涨幅（日常流水线模板覆写为 `0.001`） |
| `min_bearish_bars_before_cross` | `15` | 金叉前连续偏空（`ema20 < ema100`）的最少根数 |

## 触发条件与事件

金叉当日必须**同时**满足以下两项条件，才接受为有效入场：

1. **慢线趋势达标**：`ema100[t] / ema100[t - slow_slope_lookback] - 1 >= min_slow_slope_return`。
2. **前序偏空充分**：截至上一根 K 线，连续严格偏空（`ema20 < ema100`）根数 `>= min_bearish_bars_before_cross`。

- **默认入场事件**：`filtered_golden_cross`（开启 `bullish` 状态与做多信号段）。
- **默认出场事件**：`death_cross`（快线由 `>= 慢线` 转为 `< 慢线`，闭合信号段）。

## YAML 配置示例

```yaml
market_data_runtime:
  derivative:
    signal_keys:
      - ema_cross_20_100_filtered
    signal_parameters:
      ema_cross_20_100_filtered:
        slow_slope_lookback: 20
        min_slow_slope_return: 0.001
        min_bearish_bars_before_cross: 15
```

> 回测该信号时，任务 YAML 的 `signal_parameters` 须与派生阶段保持一致，以确保命中相同的 `parameter_hash`。

[信号目录](README.md) · [回测口径](../03-策略、回测与报告.md)
