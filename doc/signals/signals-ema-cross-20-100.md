# EMA20/EMA100 金叉死叉（`ema_cross_20_100`）

`ema_cross_20_100` 是项目最基础的双指数移动平均线日线趋势信号，也是单合约样例、合约池滚动回测及 CLI 性能基线的默认信号。全部指标基于日线复权收盘价（`AdjClose`）计算，输出 `ema20` 与 `ema100`。

## 参数与计算定义

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_span` | `20` | 快速 EMA 周期（`ewm(span=20, adjust=False, min_periods=20)`） |
| `slow_span` | `100` | 慢速 EMA 周期（`ewm(span=100, adjust=False, min_periods=100)`） |

预热期内（前 `slow_span - 1` 根 K 线）慢线为空，状态保持 `neutral`。

## 状态与事件判定

| 项目 | 判定条件 |
| --- | --- |
| 偏多状态（`bullish`） | `ema20 > ema100` |
| 偏空状态（`bearish`） | `ema20 < ema100` |
| 中性状态（`neutral`） | 预热不足或 `ema20 == ema100` |
| 默认入场事件 `golden_cross` | 上一根 `ema20 <= ema100` 且本根 `ema20 > ema100` |
| 默认出场事件 `death_cross` | 上一根 `ema20 >= ema100` 且本根 `ema20 < ema100` |

## 使用建议与关联

- 若标的处于长期横盘导致快慢线频繁往复交叉，可对照其 4 种过滤变体（趋势过滤、震荡过滤、趋势与震荡联合过滤、快线持续上涨过滤）。
- [信号目录](README.md) · [单合约回测样例](../../config/cli-single-instrument-signal-backtest.example.yaml) · [回测口径](../03-策略、回测与报告.md)
