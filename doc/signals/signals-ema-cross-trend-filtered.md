# EMA20/EMA100 趋势过滤（`ema_cross_20_100_trend_filtered`）

`ema_cross_20_100_trend_filtered` 在 [EMA20/EMA100 基础信号](signals-ema-cross-20-100.md) 之上增加**慢线斜率上涨门槛**，用于过滤大趋势仍在下行或走平阶段出现的假金叉。

## 参数与默认配置

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_span` | `20` | 快速 EMA 周期 |
| `slow_span` | `100` | 慢速 EMA 周期 |
| `slow_slope_lookback` | `20` | 慢线涨幅回看根数 |
| `min_slow_slope_return` | `0.02` | 慢线回看区间最小涨幅阈值（默认 `2%`） |

## 过滤规则与状态机

- **基础交叉条件**：快线由 `<= 慢线` 转为 `> 慢线`（金叉）；快线由 `>= 慢线` 转为 `< 慢线`（死叉）。
- **趋势过滤条件**：发生金叉当日，慢线相对 `slow_slope_lookback` 根前的涨幅必须满足：
  ```text
  ema100[t] / ema100[t - slow_slope_lookback] - 1 >= min_slow_slope_return
  ```
  历史根数不足无法回看时视为不满足。
- **状态机与事件**：
  - 满足趋势过滤的金叉触发入场事件 `trend_filtered_golden_cross`，状态切入 `bullish` 并开启做多信号段。
  - 持仓状态遇到普通死叉触发出场事件 `death_cross`，状态退出为 `bearish` 并闭合信号段。
  - 未通过趋势过滤的金叉不开启信号段，便于与基础版或震荡过滤版对照验证。

## 参数覆盖示例

```yaml
market_data_runtime:
  derivative:
    signal_parameters:
      ema_cross_20_100_trend_filtered:
        slow_slope_lookback: 20
        min_slow_slope_return: 0.02
```

[信号目录](README.md) · [联合过滤变体](signals-ema-cross-filtered.md) · [回测口径](../03-策略、回测与报告.md)
