# Merla SMA6/SMA13 趋势（`merla_trend_sma_6_13`）

`merla_trend_sma_6_13` 是一款基于中文技术指标递归平滑均值（`SMA_CN`）的短周期日线趋势跟踪信号，使用复权收盘价（`AdjClose`）计算，输出 `sma6` 与 `sma13` 两条曲线。

## 参数与默认配置

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `fast_window` | `6` | 短期递推窗口 `N` |
| `slow_window` | `13` | 长期递推窗口 `N` |

## 数学公式

采用与通达信/中文公式 `SMA(X, N, 1)` 一致的递推定义，等价于 `pandas.Series.ewm(alpha=1/N, adjust=False, min_periods=1).mean()`：

```text
SMA[0] = AdjClose[0]
SMA[t] = ((N - 1) × SMA[t - 1] + AdjClose[t]) / N
```

> 本信号使用递推权重平滑（平滑系数 `1/N`），与等权简单移动平均（`rolling(N).mean()`）数值不同；在外部图表软件中核对时请选用相同递推算法。

## 状态与事件判定

| 项目 | 判定条件 |
| --- | --- |
| 偏多状态（`bullish`） | `sma6 > sma13` |
| 偏空状态（`bearish`） | `sma6 <= sma13`（两者均有效时） |
| 中性状态（`neutral`） | 均线缺失时 |
| 默认入场事件 `merla_trend_up` | `(sma6 > sma13)` 由 `0` 跃迁为 `1` |
| 默认出场事件 `merla_trend_down` | `(sma6 > sma13)` 由 `1` 跃迁为 `0` |

## 使用参考

- 网页 `/market-data/kline` 与 `/signals` 按连续状态区间展示闭环及进行中信号段；CLI 回测消费 `merla_trend_up` / `merla_trend_down` 事件并于下一根 K 线开盘撮合。
- 源码实现：[strategy_studio/domains/signals/calculation.py](../../strategy_studio/domains/signals/calculation.py) · [返回信号目录](README.md) · [回测口径](../03-策略、回测与报告.md)
