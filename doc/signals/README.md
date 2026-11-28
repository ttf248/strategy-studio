# 日线信号目录

本目录列出 Strategy Studio 后端注册的全部 **12 种日线信号**。所有信号均限定在 `1d` 周期执行，统一采用 `adjusted_ohlcv_frame()` 的复权价格（`AdjClose` 口径）计算；参数定义与计算实现以 [definitions.py](../../strategy_studio/domains/signals/definitions.py) 和 [calculation.py](../../strategy_studio/domains/signals/calculation.py) 为准。运行期可通过 `GET /api/market-data/research-catalog` 或 `GET /api/market-data/signals/catalog` 动态查询完整目录。

## 全部 12 种注册信号一览

| 信号 Key | 中文名 | 类别 | 默认参数 | 输出序列 | 默认入场 / 出场事件 |
| --- | --- | --- | --- | --- | --- |
| [merla_trend_sma_6_13](signals-merla-trend-sma-6-13.md) | Merla SMA6/SMA13 趋势 | `trend` | `fast_window=6, slow_window=13` | `sma6, sma13` | `merla_trend_up` / `merla_trend_down` |
| [ema_cross_20_100](signals-ema-cross-20-100.md) | EMA20/EMA100 金叉死叉 | `trend` | `fast_span=20, slow_span=100` | `ema20, ema100` | `golden_cross` / `death_cross` |
| [ema_cross_20_100_trend_filtered](signals-ema-cross-trend-filtered.md) | EMA20/EMA100 趋势过滤 | `trend` | `fast_span=20, slow_span=100, slow_slope_lookback=20, min_slow_slope_return=0.02` | `ema20, ema100` | `trend_filtered_golden_cross` / `death_cross` |
| [ema_cross_20_100_oscillation_filtered](signals-ema-cross-oscillation-filtered.md) | EMA20/EMA100 震荡过滤 | `trend` | `fast_span=20, slow_span=100, min_bearish_bars_before_cross=15` | `ema20, ema100` | `oscillation_filtered_golden_cross` / `death_cross` |
| [ema_cross_20_100_filtered](signals-ema-cross-filtered.md) | EMA20/EMA100 趋势/震荡过滤 | `trend` | `fast_span=20, slow_span=100, slow_slope_lookback=20, min_slow_slope_return=0.02, min_bearish_bars_before_cross=15` | `ema20, ema100` | `filtered_golden_cross` / `death_cross` |
| [ema_cross_20_100_fast_rising_filtered](signals-ema-cross-fast-rising-filtered.md) | EMA20/EMA100 快线持续上涨过滤 | `trend` | `fast_span=20, slow_span=100` | `ema20, ema100` | `fast_rising_golden_cross` / `fast_ema_turn_down` |
| `macd_cross_12_26_9` | MACD 金叉死叉 | `momentum` | `fast=12, slow=26, signal=9` | `dif, dea, hist` | `macd_golden_cross` / `macd_death_cross` |
| `rsi_reversal_14` | RSI 超买超卖修复 | `momentum` | `window=14, oversold=30, overbought=70` | `rsi` | `rsi_oversold_rebound` / `rsi_overbought_fall` |
| `bollinger_reversion_20_2` | 布林带回归 | `volatility` | `window=20, std=2.0` | `middle, upper, lower` | `bollinger_lower_rebound` / `bollinger_upper_fall` |
| `donchian_breakout_20` | Donchian 通道突破 | `trend` | `window=20` | `upper, lower, middle` | `donchian_breakout_buy` / `donchian_breakdown_sell` |
| `volume_breakout_20` | 放量突破 | `volume` | `window=20, volume_ratio=1.5` | `breakout_high, volume_ratio` | `volume_breakout_buy` / `volume_breakdown_sell` |
| `composite_daily_signal` | 综合日线信号 | `composite` | `buy_score=4, sell_score=-4, volume_ratio=1.5, adx_window=14, trend_adx_threshold=20` | `score` 及 6 项分因子 + `adx` | `composite_buy` / `composite_sell` |

## 其他 6 种日线信号规则摘要

- **`macd_cross_12_26_9`**：`dif > dea` 为偏多、`<` 为偏空；`dif` 上穿/下穿 `dea` 分别触发金叉/死叉事件。
- **`rsi_reversal_14`**：基于 Wilder RSI，`rsi >= 50` 偏多、`< 50` 偏空；从低于 `oversold`（30）回升至 `>= 30` 触发 `rsi_oversold_rebound`，从高于 `overbought`（70）回落至 `<= 70` 触发 `rsi_overbought_fall`。
- **`bollinger_reversion_20_2`**：`SMA(20) ± 2 × std(ddof=0)`，收盘 `>= middle` 偏多、`< middle` 偏空；收盘重新站回下轨上方触发买入修复，回落至上轨下方触发卖出修复。
- **`donchian_breakout_20`**：采用滞后 1 根的前 N 日最高/最低通道（避免当根偷看）；收盘高于中轨偏多、低于偏空；上破前高触发 `donchian_breakout_buy`，跌破前低触发 `donchian_breakdown_sell`。
- **`volume_breakout_20`**：前 20 日收盘高点突破且量比 `volume / SMA(volume, 20) >= 1.5` 触发 `volume_breakout_buy`；跌破 20 日收盘均线触发 `volume_breakdown_sell`。
- **`composite_daily_signal`**：由 6 项子评分求和构成：趋势（`±2`，`ema20/ema100` 与价格位置）、动量（`±1`，MACD）、RSI 顺势/极端区（`±1`）、布林回归（`±1`）、ADX 过滤下的 Donchian 突破（`±1`，需 `adx >= 20`）与放量确认（`±1`，需突破有效且 `volume_ratio >= 1.5`）。总分 `>= 4` 偏多、`<= -4` 偏空，穿越阈值触发 `composite_buy` / `composite_sell`。

## 参数覆盖与回测注意事项

- 在 CLI 任务 YAML 中，可通过 `market_data_runtime.derivative.signal_parameters.<signal_key>` 覆盖默认参数，并在任务 `signal_keys` 中启用对应信号。
- 同一 `signal_key` 下不同参数组合由 16 位 `parameter_hash` 区分；运行 `signal_backtest` 或 `symbol_pool_signal_backtest` 时，任务中的 `signal_parameters` 须与派生阶段完全一致。
- 信号状态点、离散事件、闭环/进行中信号段与回测次根开盘成交是彼此独立的数据层次，完整说明见 [指标与信号](../04-指标与信号.md) 与 [策略、回测与报告](../03-策略、回测与报告.md)。
