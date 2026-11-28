from __future__ import annotations

'纯行情信号计算、参数归一化与输出组装；不访问数据库。'

from typing import Literal
import numpy as np
import pandas as pd
from strategy_studio.core.research_prices import adjusted_ohlcv_frame
from strategy_studio.core.dataframes import iter_dataframe_tuples
from strategy_studio.domains.signals.definitions import SIGNAL_DEFINITIONS, SignalDefinition

SignalState = Literal["bullish", "bearish", "neutral"]

_EMA_CROSS_SIGNAL_KEYS = {
    "ema_cross_20_100",
    "ema_cross_20_100_trend_filtered",
    "ema_cross_20_100_oscillation_filtered",
    "ema_cross_20_100_filtered",
    "ema_cross_20_100_fast_rising_filtered",
}

def get_signal_definition(signal_key: str) -> SignalDefinition:
    normalized = signal_key.strip().lower()
    try:
        return SIGNAL_DEFINITIONS[normalized]
    except KeyError as exc:
        raise ValueError(f"不支持的行情信号：{signal_key}") from exc

def normalize_signal_parameters(signal_key: str, parameters: dict[str, object] | None = None) -> dict[str, object]:
    definition = get_signal_definition(signal_key)
    if parameters and "price_field" in parameters:
        raise ValueError("研究信号统一使用 AdjClose，不再接受 price_field 参数。")
    merged = {**definition.default_parameters, **dict(parameters or {})}
    if definition.key in _EMA_CROSS_SIGNAL_KEYS:
        fast_span = int(merged.get("fast_span", 20))
        slow_span = int(merged.get("slow_span", 100))
        if fast_span <= 0 or slow_span <= 0:
            raise ValueError("EMA 周期必须是正整数。")
        if fast_span >= slow_span:
            raise ValueError("EMA 交叉信号要求 fast_span 小于 slow_span。")
        if definition.key == "ema_cross_20_100":
            return {"fast_span": fast_span, "slow_span": slow_span}
        normalized = {
            "fast_span": fast_span,
            "slow_span": slow_span,
        }
        if definition.key in {"ema_cross_20_100_trend_filtered", "ema_cross_20_100_filtered"}:
            slow_slope_lookback = _as_int(merged.get("slow_slope_lookback"), 20)
            min_slow_slope_return = _as_float(merged.get("min_slow_slope_return"), 0.02)
            if min_slow_slope_return < 0:
                raise ValueError("EMA 增强信号要求 min_slow_slope_return 不能小于 0。")
            normalized["slow_slope_lookback"] = slow_slope_lookback
            normalized["min_slow_slope_return"] = round(min_slow_slope_return, 8)
        if definition.key in {"ema_cross_20_100_oscillation_filtered", "ema_cross_20_100_filtered"}:
            normalized["min_bearish_bars_before_cross"] = _as_int(merged.get("min_bearish_bars_before_cross"), 15)
        return normalized
    if definition.key == "merla_trend_sma_6_13":
        fast_window = _as_int(merged.get("fast_window"), 6)
        slow_window = _as_int(merged.get("slow_window"), 13)
        if fast_window >= slow_window:
            raise ValueError("Merla SMA 信号要求 fast_window 小于 slow_window。")
        return {"fast_window": fast_window, "slow_window": slow_window}
    if definition.key == "macd_cross_12_26_9":
        fast = _as_int(merged.get("fast"), 12)
        slow = _as_int(merged.get("slow"), 26)
        signal = _as_int(merged.get("signal"), 9)
        if fast >= slow:
            raise ValueError("MACD 信号要求 fast 小于 slow。")
        return {"fast": fast, "slow": slow, "signal": signal}
    if definition.key == "rsi_reversal_14":
        oversold = _as_float(merged.get("oversold"), 30.0)
        overbought = _as_float(merged.get("overbought"), 70.0)
        if not 0 <= oversold < overbought <= 100:
            raise ValueError("RSI 阈值必须满足 0 <= oversold < overbought <= 100。")
        return {"window": _as_int(merged.get("window"), 14), "oversold": oversold, "overbought": overbought}
    if definition.key == "bollinger_reversion_20_2":
        return {"window": _as_int(merged.get("window"), 20), "std": _as_float(merged.get("std"), 2.0)}
    if definition.key == "donchian_breakout_20":
        return {"window": _as_int(merged.get("window"), 20)}
    if definition.key == "volume_breakout_20":
        return {"window": _as_int(merged.get("window"), 20), "volume_ratio": _as_float(merged.get("volume_ratio"), 1.5)}
    if definition.key == "composite_daily_signal":
        buy_score = _as_int(merged.get("buy_score"), 4, minimum=None)
        sell_score = _as_int(merged.get("sell_score"), -4, minimum=None)
        volume_ratio = _as_float(merged.get("volume_ratio"), 1.5)
        adx_window = _as_int(merged.get("adx_window"), 14)
        trend_adx_threshold = _as_float(merged.get("trend_adx_threshold"), 20.0)
        if sell_score >= buy_score:
            raise ValueError("综合信号要求 sell_score 小于 buy_score。")
        return {
            "buy_score": buy_score,
            "sell_score": sell_score,
            "volume_ratio": volume_ratio,
            "adx_window": adx_window,
            "trend_adx_threshold": trend_adx_threshold,
        }
    return dict(sorted(merged.items()))

def _as_int(value: object, fallback: int, *, minimum: int | None = 1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = fallback
    if minimum is None:
        return number
    return max(minimum, number)

def _as_float(value: object, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if np.isnan(number) or np.isinf(number):
        return fallback
    return number

def _uses_default_signal_parameters(signal_key: str, parameters: dict[str, object]) -> bool:
    return parameters == normalize_signal_parameters(signal_key)

def _trim_frame(frame: pd.DataFrame, *, limit: int, start: str | None = None, end: str | None = None) -> pd.DataFrame:
    if frame.empty:
        return frame
    trimmed = frame.copy()
    trimmed["Date"] = pd.to_datetime(trimmed["Date"])
    if start:
        trimmed = trimmed[trimmed["Date"] >= pd.Timestamp(start)]
    if end:
        trimmed = trimmed[trimmed["Date"] <= pd.Timestamp(end)]
    return trimmed.tail(limit)

def _state_payload(
    state: SignalState,
    bar_time: str | None,
    values: dict[str, float | None],
    *,
    label: str | None = None,
) -> dict[str, object]:
    labels = {
        "bullish": "偏多状态：EMA20 在 EMA100 上方",
        "bearish": "偏空状态：EMA20 在 EMA100 下方",
        "neutral": "暂无有效状态：EMA 样本不足或两线接近",
    }
    return {
        "state": state,
        "label": label or labels[state],
        "bar_time": bar_time,
        "values": values,
    }

def _prepare_signal_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """标准化日 K 数据，所有信号在同一口径下计算。"""

    if frame.empty:
        return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"])
    working = adjusted_ohlcv_frame(frame)
    working["Date"] = pd.to_datetime(working["Date"])
    working = working.sort_values("Date").reset_index(drop=True)
    for column in ("Open", "High", "Low", "Close", "Volume"):
        working[column] = pd.to_numeric(working[column], errors="coerce")
    return working

def _last_valid_state(
    visible: pd.DataFrame,
    *,
    value_fields: tuple[str, ...],
    state_field: str,
    labels: dict[SignalState, str],
) -> dict[str, object]:
    required = list(value_fields) + [state_field]
    latest_valid = visible.dropna(subset=required).tail(1)
    if latest_valid.empty:
        return _state_payload("neutral", None, {field: None for field in value_fields}, label=labels["neutral"])
    row = latest_valid.iloc[0]
    state: SignalState = str(row[state_field])  # type: ignore[assignment]
    return _state_payload(
        state,
        row["Date"].isoformat(sep=" "),
        {field: _jsonable_number(row[field]) for field in value_fields},
        label=labels[state],
    )

def _finalize_signal_payload(
    definition: SignalDefinition,
    parameters: dict[str, object],
    working: pd.DataFrame,
    *,
    field_names: tuple[str, ...],
    field_labels: dict[str, str],
    state_field: str,
    state_labels: dict[SignalState, str],
    events: list[dict[str, object]],
    segments: list[dict[str, object]] | None = None,
    limit: int,
    start: str | None,
    end: str | None,
) -> dict[str, object]:
    visible = _trim_frame(working, limit=limit, start=start, end=end)
    visible_times = {item.isoformat(sep=" ") for item in visible["Date"]}
    visible_events = [event for event in events if str(event["bar_time"]) in visible_times]
    visible_segments = _filter_segments_by_window(segments or [], start=start, end=end, visible=visible)
    return {
        "signal_key": definition.key,
        "display_name": definition.display_name,
        "parameters": parameters,
        "latest_state": _last_valid_state(
            visible,
            value_fields=field_names,
            state_field=state_field,
            labels=state_labels,
        ),
        "series": [
            {
                "name": field_labels.get(field, field.upper()),
                "field": field,
                "points": _series_points(visible, field),
            }
            for field in field_names
        ],
        "events": visible_events,
        "segments": visible_segments,
        "warnings": [],
    }

def _filter_segments_by_window(
    segments: list[dict[str, object]],
    *,
    start: str | None,
    end: str | None,
    visible: pd.DataFrame,
) -> list[dict[str, object]]:
    if not segments:
        return []
    window_start = pd.Timestamp(start) if start else (pd.Timestamp(visible["Date"].min()) if not visible.empty else None)
    window_end = pd.Timestamp(end) if end else (pd.Timestamp(visible["Date"].max()) if not visible.empty else None)
    filtered: list[dict[str, object]] = []
    for segment in segments:
        segment_start = pd.Timestamp(str(segment.get("start_time") or ""))
        raw_end = str(segment.get("end_time") or "").strip()
        segment_end = pd.Timestamp(raw_end) if raw_end else None
        if window_start is not None and segment_end is not None and segment_end < window_start:
            continue
        if window_end is not None and segment_start > window_end:
            continue
        filtered.append(segment)
    return filtered

def _sma_cn(series: pd.Series, window: int) -> pd.Series:
    """Merla 递推 SMA：SMA[i]=((N-1)*SMA[i-1]+Close[i])/N。"""
    values = pd.to_numeric(series, errors="coerce")
    alpha = 1.0 / float(window)
    result = values.ewm(alpha=alpha, adjust=False, min_periods=1).mean()
    mask = values.isna()
    if mask.any():
        result = result.mask(mask, result.ffill())
    return result

def _state_to_signal(value: object) -> int | None:
    state = str(value or "").strip().lower()
    if state == "bullish":
        return 1
    if state == "bearish":
        return 0
    return None

def _segment_return(signal: int, start_price: float | None, current_price: float | None) -> float | None:
    """返回标的自身涨跌率；``signal`` 保留用于兼容现有调用签名。"""

    if start_price is None or current_price is None or start_price <= 0:
        return None
    return current_price / start_price - 1.0

def _directional_price_return(signal: int, start_price: float | None, current_price: float | None) -> float | None:
    """按持仓方向返回收益率，做空时价格下跌为正收益。"""

    price_return = _segment_return(signal, start_price, current_price)
    if price_return is None:
        return None
    return price_return if signal == 1 else -price_return

def _segment_intraday_price_series(
    working: pd.DataFrame,
    *,
    price_field: str,
    close_series: pd.Series,
) -> tuple[pd.Series, pd.Series]:
    """把 High/Low 转换到入场价相同口径，避免复权价与原始价混算。

    Merla 默认用 ``AdjClose`` 触发与记录入场。此时原始 High/Low 必须按
    ``AdjClose / Close`` 同比例复权；否则拆股等公司行动会被误判成巨额浮盈。
    """

    raw_close = pd.to_numeric(working["Close"], errors="coerce")
    raw_high = pd.to_numeric(working["High"], errors="coerce").fillna(raw_close)
    raw_low = pd.to_numeric(working["Low"], errors="coerce").fillna(raw_close)
    if price_field != "AdjClose":
        return raw_high, raw_low
    adjustment_factor = close_series.div(raw_close.where(raw_close > 0)).replace([np.inf, -np.inf], np.nan).fillna(1.0)
    return raw_high.mul(adjustment_factor), raw_low.mul(adjustment_factor)

def _build_binary_signal_segments(
    working: pd.DataFrame,
    *,
    state_field: str = "state",
    value_fields: tuple[str, ...],
    price_field: str = "AdjClose",
    include_short_segments: bool = False,
) -> list[dict[str, object]]:
    """把逐 K 线状态压缩成闭环区间，收益率按价格实际涨跌记录。

    同时追踪区间最大浮盈(max_gain)和最大回撤(max_drawdown)：
    - signal=1(做多)：max_gain 用 High 探测，max_drawdown 用 Low 探测
    - signal=0(做空)：max_gain 用 Low 探测，max_drawdown 用 High 探测

    默认只生成做多闭环：买入状态开启，卖出 / 非买入状态结束。
    ``include_short_segments=True`` 时才生成做空/避险方向闭环。
    """

    if working.empty:
        return []
    resolved_price_field = price_field if price_field in working.columns else "Close"
    price_series = pd.to_numeric(working[resolved_price_field], errors="coerce")
    high_series, low_series = _segment_intraday_price_series(
        working, price_field=resolved_price_field, close_series=price_series,
    )

    states = working[state_field].values.astype(str)
    signal_arr = np.full(len(states), -1, dtype=np.int8)
    signal_arr[states == "bullish"] = 1
    signal_arr[states == "bearish"] = 0
    if not include_short_segments:
        signal_arr[signal_arr != 1] = -1

    padded = np.empty(len(signal_arr) + 1, dtype=signal_arr.dtype)
    padded[0] = -1
    padded[1:] = signal_arr
    changed = np.diff(padded) != 0
    transitions = np.where(changed)[0]

    starts: list[int] = []
    ends: list[int] = []
    break_bars: list[int] = []
    for i in range(len(transitions)):
        t = int(transitions[i])
        sig_after = int(signal_arr[t])
        if sig_after < 0:
            continue
        starts.append(t)
        next_t = int(transitions[i + 1]) if i + 1 < len(transitions) else -1
        if next_t >= 0:
            ends.append(next_t - 1)
            break_bars.append(next_t)
        else:
            ends.append(len(signal_arr) - 1)
            break_bars.append(-1)

    prices = price_series.to_numpy(dtype=np.float64)
    highs = high_series.to_numpy(dtype=np.float64)
    lows = low_series.to_numpy(dtype=np.float64)
    dates = working["Date"].values
    n = len(prices)

    segments: list[dict[str, object]] = []
    for seg_i in range(len(starts)):
        s = starts[seg_i]
        e = ends[seg_i]
        b = break_bars[seg_i]
        sig = int(signal_arr[s])
        end_idx = min(b, n - 1) if b >= 0 else e
        start_price = float(prices[s])
        end_price = float(prices[end_idx])
        since_ret = end_price / start_price - 1.0 if start_price > 0 else 0.0

        if s + 1 <= end_idx and start_price > 0:
            seg_highs = highs[s + 1:end_idx + 1]
            seg_lows = lows[s + 1:end_idx + 1]
            if sig == 1:
                favorable = seg_highs / start_price - 1.0
                adverse = seg_lows / start_price - 1.0
            else:
                favorable = -(seg_lows / start_price - 1.0)
                adverse = -(seg_highs / start_price - 1.0)
            gain_idx = int(np.argmax(favorable))
            dd_idx = int(np.argmin(adverse))
            max_gain_val = float(favorable[gain_idx])
            max_dd_val = float(adverse[dd_idx])
            max_gain_time = _normalize_date(dates[s + 1 + gain_idx])
            max_dd_time = _normalize_date(dates[s + 1 + dd_idx])
        else:
            max_gain_val = 0.0
            max_dd_val = 0.0
            max_gain_time = _normalize_date(dates[s])
            max_dd_time = max_gain_time

        row = working.iloc[s]
        values = {field: _jsonable_number(row[field]) for field in value_fields if field in row}
        start_time = _normalize_date(row["Date"])
        end_time = _normalize_date(dates[b]) if b >= 0 else None
        signal_status = 1 if b < 0 else 0

        segments.append({
            "start_time": start_time,
            "end_time": end_time,
            "signal": sig,
            "start_price": start_price,
            "end_price": end_price,
            "since_ret": since_ret,
            "max_gain": max_gain_val,
            "max_time": max_gain_time,
            "max_drawdown": max_dd_val,
            "max_drawdown_time": max_dd_time,
            "signal_status": signal_status,
            "values": values,
        })
    return segments

def _normalize_date(value) -> str | None:
    """把 pd.Timestamp 或日期字符串统一为 ISO 格式字符串。"""
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat(sep=" ")
    return str(value)

def _crossed_up(current: object, previous: object, threshold: float) -> bool:
    return pd.notna(current) and pd.notna(previous) and float(current) >= threshold and float(previous) < threshold

def _crossed_down(current: object, previous: object, threshold: float) -> bool:
    return pd.notna(current) and pd.notna(previous) and float(current) <= threshold and float(previous) > threshold

def _prepare_ema_signal_frame(
    frame: pd.DataFrame,
    *,
    fast_span: int,
    slow_span: int,
) -> tuple[pd.DataFrame, str, str]:
    working = _prepare_signal_frame(frame)
    close = pd.to_numeric(working["Close"], errors="coerce")
    fast_field = f"ema{fast_span}"
    slow_field = f"ema{slow_span}"
    if fast_field in working.columns:
        working[fast_field] = pd.to_numeric(working[fast_field], errors="coerce")
    else:
        working[fast_field] = close.ewm(span=fast_span, adjust=False, min_periods=fast_span).mean()
    if slow_field in working.columns:
        working[slow_field] = pd.to_numeric(working[slow_field], errors="coerce")
    else:
        working[slow_field] = close.ewm(span=slow_span, adjust=False, min_periods=slow_span).mean()
    return working, fast_field, slow_field

def calculate_ema_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算 EMA20/EMA100 状态和交叉事件。"""

    normalized_parameters = normalize_signal_parameters("ema_cross_20_100", parameters)
    fast_span = int(normalized_parameters["fast_span"])
    slow_span = int(normalized_parameters["slow_span"])
    definition = get_signal_definition("ema_cross_20_100")

    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working, fast_field, slow_field = _prepare_ema_signal_frame(
        frame,
        fast_span=fast_span,
        slow_span=slow_span,
    )
    working["state"] = np.select(
        [working[fast_field] > working[slow_field], working[fast_field] < working[slow_field]],
        ["bullish", "bearish"],
        default="neutral",
    )

    events: list[dict[str, object]] = []
    fast = working[fast_field]
    slow = working[slow_field]
    golden_mask = (fast > slow) & (fast.shift(1) <= slow.shift(1))
    death_mask = (fast < slow) & (fast.shift(1) >= slow.shift(1))
    for idx in working.index[golden_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "golden_cross",
            "label": "买入 / 金叉",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {fast_field: _jsonable_number(row[fast_field]), slow_field: _jsonable_number(row[slow_field])},
        })
    for idx in working.index[death_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "death_cross",
            "label": "卖出 / 死叉",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {fast_field: _jsonable_number(row[fast_field]), slow_field: _jsonable_number(row[slow_field])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=(fast_field, slow_field),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=(fast_field, slow_field),
        field_labels={fast_field: f"EMA{fast_span}", slow_field: f"EMA{slow_span}"},
        state_field="state",
        state_labels={
            "bullish": f"偏多状态：EMA{fast_span} 在 EMA{slow_span} 上方",
            "bearish": f"偏空状态：EMA{fast_span} 在 EMA{slow_span} 下方",
            "neutral": "暂无有效状态：EMA 样本不足或两线接近",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_filtered_ema_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算带趋势/震荡过滤的 EMA20/EMA100 金叉死叉。"""

    return _calculate_filtered_ema_cross_variant(
        "ema_cross_20_100_filtered",
        frame,
        parameters=parameters,
        limit=limit,
        start=start,
        end=end,
        include_short_segments=include_short_segments,
        buy_event_type="filtered_golden_cross",
        buy_event_label="买入 / 过滤后金叉",
        bullish_label_template="偏多状态：过滤后 EMA{fast_span}/EMA{slow_span} 金叉持仓中",
        bearish_label_template="偏空状态：EMA{fast_span} 未满足过滤后开仓条件或已死叉",
        neutral_label="暂无有效状态：EMA 样本不足或过滤条件无法判断",
    )

def calculate_trend_filtered_ema_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算只带趋势过滤的 EMA20/EMA100 金叉死叉。"""

    return _calculate_filtered_ema_cross_variant(
        "ema_cross_20_100_trend_filtered",
        frame,
        parameters=parameters,
        limit=limit,
        start=start,
        end=end,
        include_short_segments=include_short_segments,
        buy_event_type="trend_filtered_golden_cross",
        buy_event_label="买入 / 趋势过滤后金叉",
        bullish_label_template="偏多状态：趋势过滤后 EMA{fast_span}/EMA{slow_span} 金叉持仓中",
        bearish_label_template="偏空状态：EMA{fast_span} 未满足趋势过滤开仓条件或已死叉",
        neutral_label="暂无有效状态：EMA 样本不足或趋势过滤条件无法判断",
    )

def calculate_oscillation_filtered_ema_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算只带震荡过滤的 EMA20/EMA100 金叉死叉。"""

    return _calculate_filtered_ema_cross_variant(
        "ema_cross_20_100_oscillation_filtered",
        frame,
        parameters=parameters,
        limit=limit,
        start=start,
        end=end,
        include_short_segments=include_short_segments,
        buy_event_type="oscillation_filtered_golden_cross",
        buy_event_label="买入 / 震荡过滤后金叉",
        bullish_label_template="偏多状态：震荡过滤后 EMA{fast_span}/EMA{slow_span} 金叉持仓中",
        bearish_label_template="偏空状态：EMA{fast_span} 未满足震荡过滤开仓条件或已死叉",
        neutral_label="暂无有效状态：EMA 样本不足或震荡过滤条件无法判断",
    )

def calculate_fast_rising_ema_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算金叉后只保留 EMA20 持续上行区间的 EMA 信号。"""

    return _calculate_filtered_ema_cross_variant(
        "ema_cross_20_100_fast_rising_filtered",
        frame,
        parameters=parameters,
        limit=limit,
        start=start,
        end=end,
        include_short_segments=include_short_segments,
        buy_event_type="fast_rising_golden_cross",
        buy_event_label="买入 / EMA20 持续上涨过滤后金叉",
        bullish_label_template="偏多状态：EMA{fast_span} 持续上涨信号段",
        bearish_label_template="偏空状态：EMA{fast_span} 已转为下行或尚未形成过滤后金叉",
        neutral_label="暂无有效状态：EMA 样本不足或无法判断快线方向",
        exit_on_fast_turn_down=True,
        exit_event_type="fast_ema_turn_down",
        exit_event_label="卖出 / EMA20 转为下行",
    )

def _calculate_filtered_ema_cross_variant(
    signal_key: str,
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
    buy_event_type: str,
    buy_event_label: str,
    bullish_label_template: str,
    bearish_label_template: str,
    neutral_label: str,
    exit_on_fast_turn_down: bool = False,
    exit_event_type: str = "death_cross",
    exit_event_label: str = "卖出 / 死叉",
) -> dict[str, object]:
    """计算带一个或多个额外过滤条件的 EMA20/EMA100 金叉死叉。"""

    normalized_parameters = normalize_signal_parameters(signal_key, parameters)
    fast_span = int(normalized_parameters["fast_span"])
    slow_span = int(normalized_parameters["slow_span"])
    definition = get_signal_definition(signal_key)

    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working, fast_field, slow_field = _prepare_ema_signal_frame(
        frame,
        fast_span=fast_span,
        slow_span=slow_span,
    )
    fast = working[fast_field]
    slow = working[slow_field]
    event_price = pd.to_numeric(working["AdjClose"], errors="coerce")
    golden_mask = (fast > slow) & (fast.shift(1) <= slow.shift(1))
    death_mask = (fast < slow) & (fast.shift(1) >= slow.shift(1))
    fast_turn_down_mask = fast.diff().lt(0)
    exit_mask = death_mask
    if exit_on_fast_turn_down:
        # 新变种的业务口径是“金叉后 EMA20 一旦转为下行就结束”，
        # 因此不等待 EMA100 死叉，也不把转弱前的回落事件重复输出。
        exit_mask = fast_turn_down_mask

    trend_ok = pd.Series(True, index=working.index, dtype=bool)
    if "slow_slope_lookback" in normalized_parameters and "min_slow_slope_return" in normalized_parameters:
        slow_slope_lookback = int(normalized_parameters["slow_slope_lookback"])
        min_slow_slope_return = float(normalized_parameters["min_slow_slope_return"])
        slow_return = slow.div(slow.shift(slow_slope_lookback)).sub(1.0)
        trend_ok = slow_return >= min_slow_slope_return
    oscillation_ok = pd.Series(True, index=working.index, dtype=bool)
    if "min_bearish_bars_before_cross" in normalized_parameters:
        min_bearish_bars_before_cross = int(normalized_parameters["min_bearish_bars_before_cross"])
        bearish_run = (fast < slow).astype(int)
        bearish_groups = (bearish_run == 0).cumsum()
        bearish_streak = bearish_run.groupby(bearish_groups).cumsum()
        prior_bearish_bars = bearish_streak.shift(1).fillna(0)
        oscillation_ok = prior_bearish_bars >= min_bearish_bars_before_cross
    valid_golden_mask = golden_mask & trend_ok & oscillation_ok
    if exit_on_fast_turn_down:
        valid_golden_mask &= ~fast_turn_down_mask

    # 若有 numba，把逐 bar 状态机交给 JIT 内核加速；无 numba 时回退到纯 Python。
    # JIT 内核消耗 1-3s 首次编译（cache=True 后仅首次），但主计算 warm 后有
    # 10-30× 状态机加速，且 @njit(nogil=True) 能释放 GIL 让 ThreadPool 真并发。
    from strategy_studio.domains.signals._jit_kernels import _HAS_NUMBA, _filtered_ema_state_jit

    if _HAS_NUMBA:
        state_col = _filtered_ema_state_jit(
            fast.to_numpy(dtype=np.float64, na_value=np.nan),
            slow.to_numpy(dtype=np.float64, na_value=np.nan),
            valid_golden_mask.to_numpy(dtype=bool),
            exit_mask.to_numpy(dtype=bool),
        )
        working["state"] = np.select(
            [state_col == 1, state_col == 0],
            ["bullish", "bearish"],
            default="neutral",
        )
    else:
        state_series = pd.Series("neutral", index=working.index, dtype=object)
        position_open = False
        for row_index in working.index:
            if valid_golden_mask.loc[row_index]:
                position_open = True
            elif exit_mask.loc[row_index]:
                position_open = False
            if position_open:
                state_series.loc[row_index] = "bullish"
            elif pd.notna(fast.loc[row_index]) and pd.notna(slow.loc[row_index]):
                state_series.loc[row_index] = "bearish"
        working["state"] = state_series

    events: list[dict[str, object]] = []
    for idx in working.index[valid_golden_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": buy_event_type,
            "label": buy_event_label,
            "price": _jsonable_number(event_price.loc[idx]),
            "values": {
                fast_field: _jsonable_number(row[fast_field]),
                slow_field: _jsonable_number(row[slow_field]),
            },
        })
    if exit_on_fast_turn_down:
        # 只标记真正结束已开启信号段的那根 K 线；金叉前 EMA20 的下行不构成卖出事件。
        was_bullish = working["state"].shift(1).eq("bullish")
        exit_event_mask = fast_turn_down_mask & was_bullish
        for idx in working.index[exit_event_mask]:
            row = working.loc[idx]
            events.append({
                "bar_time": row["Date"].isoformat(sep=" "),
                "event_type": exit_event_type,
                "label": exit_event_label,
                "price": _jsonable_number(event_price.loc[idx]),
                "values": {
                    fast_field: _jsonable_number(row[fast_field]),
                    slow_field: _jsonable_number(row[slow_field]),
                },
            })
    else:
        for idx in working.index[death_mask]:
            row = working.loc[idx]
            events.append({
                "bar_time": row["Date"].isoformat(sep=" "),
                "event_type": exit_event_type,
                "label": exit_event_label,
                "price": _jsonable_number(event_price.loc[idx]),
                "values": {
                    fast_field: _jsonable_number(row[fast_field]),
                    slow_field: _jsonable_number(row[slow_field]),
                },
            })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=(fast_field, slow_field),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=(fast_field, slow_field),
        field_labels={fast_field: f"EMA{fast_span}", slow_field: f"EMA{slow_span}"},
        state_field="state",
        state_labels={
            "bullish": bullish_label_template.format(fast_span=fast_span, slow_span=slow_span),
            "bearish": bearish_label_template.format(fast_span=fast_span, slow_span=slow_span),
            "neutral": neutral_label,
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_merla_trend_sma_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算 Merla SMA6/SMA13 1/0 趋势状态与闭环区间。"""

    normalized_parameters = normalize_signal_parameters("merla_trend_sma_6_13", parameters)
    fast_window = int(normalized_parameters["fast_window"])
    slow_window = int(normalized_parameters["slow_window"])
    price_field = "AdjClose"
    fast_field = f"sma{fast_window}"
    slow_field = f"sma{slow_window}"
    definition = get_signal_definition("merla_trend_sma_6_13")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    price = pd.to_numeric(working[price_field], errors="coerce")
    working[fast_field] = _sma_cn(price, fast_window)
    working[slow_field] = _sma_cn(price, slow_window)
    working["state"] = np.select(
        [working[fast_field] > working[slow_field], working[fast_field] <= working[slow_field]],
        ["bullish", "bearish"],
        default="neutral",
    )

    events: list[dict[str, object]] = []
    fast = working[fast_field]
    slow = working[slow_field]
    merla_signal = (fast > slow).astype(int)
    merla_diff = merla_signal.diff()
    buy_mask = merla_diff == 1
    sell_mask = merla_diff == -1
    for idx in working.index[buy_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "merla_trend_up",
            "label": "买入 / Merla 趋势转多",
            "price": _jsonable_number(row[price_field]),
            "values": {fast_field: _jsonable_number(row[fast_field]), slow_field: _jsonable_number(row[slow_field])},
        })
    for idx in working.index[sell_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "merla_trend_down",
            "label": "卖出 / Merla 趋势转空",
            "price": _jsonable_number(row[price_field]),
            "values": {fast_field: _jsonable_number(row[fast_field]), slow_field: _jsonable_number(row[slow_field])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=(fast_field, slow_field),
        price_field=price_field,
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=(fast_field, slow_field),
        field_labels={fast_field: f"SMA{fast_window}", slow_field: f"SMA{slow_window}"},
        state_field="state",
        state_labels={
            "bullish": f"偏多状态：SMA{fast_window} 在 SMA{slow_window} 上方",
            "bearish": f"偏空状态：SMA{fast_window} 在 SMA{slow_window} 下方",
            "neutral": "暂无有效状态：Merla SMA 样本不足",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_macd_cross_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算 MACD 金叉死叉事件。"""

    normalized_parameters = normalize_signal_parameters("macd_cross_12_26_9", parameters)
    fast = int(normalized_parameters["fast"])
    slow = int(normalized_parameters["slow"])
    signal = int(normalized_parameters["signal"])
    definition = get_signal_definition("macd_cross_12_26_9")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    close = pd.to_numeric(working["Close"], errors="coerce")
    if "dif" in working.columns and "dea" in working.columns:
        working["dif"] = pd.to_numeric(working["dif"], errors="coerce")
        working["dea"] = pd.to_numeric(working["dea"], errors="coerce")
        working["hist"] = pd.to_numeric(working.get("hist", working["dif"] - working["dea"]), errors="coerce")
    else:
        fast_ema = close.ewm(span=fast, adjust=False, min_periods=fast).mean()
        slow_ema = close.ewm(span=slow, adjust=False, min_periods=slow).mean()
        working["dif"] = fast_ema - slow_ema
        working["dea"] = working["dif"].ewm(span=signal, adjust=False, min_periods=signal).mean()
        working["hist"] = working["dif"] - working["dea"]
    working["state"] = np.select([working["dif"] > working["dea"], working["dif"] < working["dea"]], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    dif = working["dif"]
    dea = working["dea"]
    golden_mask = (dif > dea) & (dif.shift(1) <= dea.shift(1))
    death_mask = (dif < dea) & (dif.shift(1) >= dea.shift(1))
    for idx in working.index[golden_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "macd_golden_cross",
            "label": "买入 / MACD 金叉",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"dif": _jsonable_number(row["dif"]), "dea": _jsonable_number(row["dea"]), "hist": _jsonable_number(row["hist"])},
        })
    for idx in working.index[death_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "macd_death_cross",
            "label": "卖出 / MACD 死叉",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"dif": _jsonable_number(row["dif"]), "dea": _jsonable_number(row["dea"]), "hist": _jsonable_number(row["hist"])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=("dif", "dea", "hist"),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=("dif", "dea", "hist"),
        field_labels={"dif": "DIF", "dea": "DEA", "hist": "HIST"},
        state_field="state",
        state_labels={
            "bullish": "偏多状态：DIF 在 DEA 上方",
            "bearish": "偏空状态：DIF 在 DEA 下方",
            "neutral": "暂无有效状态：MACD 样本不足或两线接近",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_rsi_reversal_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算 RSI 超买超卖修复事件。"""

    normalized_parameters = normalize_signal_parameters("rsi_reversal_14", parameters)
    window = int(normalized_parameters["window"])
    oversold = float(normalized_parameters["oversold"])
    overbought = float(normalized_parameters["overbought"])
    definition = get_signal_definition("rsi_reversal_14")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    if "rsi" in working.columns:
        working["rsi"] = pd.to_numeric(working["rsi"], errors="coerce")
    else:
        delta = pd.to_numeric(working["Close"], errors="coerce").diff()
        gain = delta.clip(lower=0).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
        rs = gain / loss.replace(0, np.nan)
        working["rsi"] = (100 - (100 / (1 + rs))).fillna(100).where(gain.notna())
    working["state"] = np.select([working["rsi"] >= 50, working["rsi"] < 50], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    rsi = working["rsi"]
    rebound_mask = (rsi >= oversold) & (rsi.shift(1) < oversold)
    fall_mask = (rsi <= overbought) & (rsi.shift(1) > overbought)
    for idx in working.index[rebound_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "rsi_oversold_rebound",
            "label": "买入 / RSI 超卖修复",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"rsi": _jsonable_number(row["rsi"])},
        })
    for idx in working.index[fall_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "rsi_overbought_fall",
            "label": "卖出 / RSI 超买回落",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"rsi": _jsonable_number(row["rsi"])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=("rsi",),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=("rsi",),
        field_labels={"rsi": "RSI"},
        state_field="state",
        state_labels={
            "bullish": "偏多状态：RSI 位于 50 上方",
            "bearish": "偏空状态：RSI 位于 50 下方",
            "neutral": "暂无有效状态：RSI 样本不足",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_bollinger_reversion_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算布林带回归事件。"""

    normalized_parameters = normalize_signal_parameters("bollinger_reversion_20_2", parameters)
    window = int(normalized_parameters["window"])
    std_multiplier = float(normalized_parameters["std"])
    definition = get_signal_definition("bollinger_reversion_20_2")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    close = pd.to_numeric(working["Close"], errors="coerce")
    if {"middle", "upper", "lower"}.issubset(working.columns):
        middle = pd.to_numeric(working["middle"], errors="coerce")
        upper = pd.to_numeric(working["upper"], errors="coerce")
        lower = pd.to_numeric(working["lower"], errors="coerce")
    else:
        middle = close.rolling(window=window, min_periods=window).mean()
        std = close.rolling(window=window, min_periods=window).std(ddof=0)
        upper = middle + std * std_multiplier
        lower = middle - std * std_multiplier
    working["middle"] = middle
    working["upper"] = upper
    working["lower"] = lower
    working["state"] = np.select([close >= middle, close < middle], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    close = working["Close"]
    lower = working["lower"]
    upper = working["upper"]
    rebound_mask = (close >= lower) & (close.shift(1) < lower.shift(1))
    fall_mask = (close <= upper) & (close.shift(1) > upper.shift(1))
    for idx in working.index[rebound_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "bollinger_lower_rebound",
            "label": "买入 / 布林下轨回归",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"middle": _jsonable_number(row["middle"]), "upper": _jsonable_number(row["upper"]), "lower": _jsonable_number(row["lower"])},
        })
    for idx in working.index[fall_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "bollinger_upper_fall",
            "label": "卖出 / 布林上轨回落",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"middle": _jsonable_number(row["middle"]), "upper": _jsonable_number(row["upper"]), "lower": _jsonable_number(row["lower"])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=("middle", "upper", "lower"),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=("middle", "upper", "lower"),
        field_labels={"middle": "BOLL MID", "upper": "BOLL UP", "lower": "BOLL LOW"},
        state_field="state",
        state_labels={
            "bullish": "偏多状态：收盘价位于布林中轨上方",
            "bearish": "偏空状态：收盘价位于布林中轨下方",
            "neutral": "暂无有效状态：布林样本不足",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_donchian_breakout_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算 Donchian 通道突破事件。"""

    normalized_parameters = normalize_signal_parameters("donchian_breakout_20", parameters)
    window = int(normalized_parameters["window"])
    definition = get_signal_definition("donchian_breakout_20")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    if "upper" in working.columns and "middle" in working.columns:
        working["upper"] = pd.to_numeric(working["upper"], errors="coerce")
        working["lower"] = pd.to_numeric(working["lower"], errors="coerce")
        working["middle"] = pd.to_numeric(working["middle"], errors="coerce")
        close = pd.to_numeric(working["Close"], errors="coerce")
    else:
        high = pd.to_numeric(working["High"], errors="coerce")
        low = pd.to_numeric(working["Low"], errors="coerce")
        close = pd.to_numeric(working["Close"], errors="coerce")
        working["upper"] = high.rolling(window=window, min_periods=window).max().shift(1)
        working["lower"] = low.rolling(window=window, min_periods=window).min().shift(1)
        working["middle"] = (working["upper"] + working["lower"]) / 2
    working["state"] = np.select([close > working["middle"], close < working["middle"]], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    close = working["Close"]
    upper = working["upper"]
    lower = working["lower"]
    breakout_mask = (close > upper) & (close.shift(1) <= upper.shift(1))
    breakdown_mask = (close < lower) & (close.shift(1) >= lower.shift(1))
    for idx in working.index[breakout_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "donchian_breakout_buy",
            "label": "买入 / 通道突破",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"upper": _jsonable_number(row["upper"]), "lower": _jsonable_number(row["lower"]), "middle": _jsonable_number(row["middle"])},
        })
    for idx in working.index[breakdown_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "donchian_breakdown_sell",
            "label": "卖出 / 跌破通道",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"upper": _jsonable_number(row["upper"]), "lower": _jsonable_number(row["lower"]), "middle": _jsonable_number(row["middle"])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=("upper", "lower", "middle"),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=("upper", "lower", "middle"),
        field_labels={"upper": "DONCHIAN UP", "lower": "DONCHIAN LOW", "middle": "DONCHIAN MID"},
        state_field="state",
        state_labels={
            "bullish": "偏多状态：收盘价位于通道中轨上方",
            "bearish": "偏空状态：收盘价位于通道中轨下方",
            "neutral": "暂无有效状态：Donchian 样本不足",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_volume_breakout_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算放量突破和跌回均线事件。"""

    normalized_parameters = normalize_signal_parameters("volume_breakout_20", parameters)
    window = int(normalized_parameters["window"])
    volume_ratio_threshold = float(normalized_parameters["volume_ratio"])
    definition = get_signal_definition("volume_breakout_20")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    close = pd.to_numeric(working["Close"], errors="coerce")
    volume = pd.to_numeric(working["Volume"], errors="coerce")
    if "breakout_high" not in working.columns:
        working["breakout_high"] = close.rolling(window=window, min_periods=window).max().shift(1)
    else:
        working["breakout_high"] = pd.to_numeric(working["breakout_high"], errors="coerce")
    if "close_ma" not in working.columns:
        working["close_ma"] = close.rolling(window=window, min_periods=window).mean()
    else:
        working["close_ma"] = pd.to_numeric(working["close_ma"], errors="coerce")
    if "volume_ratio" not in working.columns:
        volume_ma = volume.rolling(window=window, min_periods=window).mean()
        working["volume_ratio"] = volume / volume_ma.replace(0, np.nan)
    else:
        working["volume_ratio"] = pd.to_numeric(working["volume_ratio"], errors="coerce")
    working["state"] = np.select([close > working["close_ma"], close < working["close_ma"]], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    close = working["Close"]
    bh = working["breakout_high"]
    vr = working["volume_ratio"]
    cma = working["close_ma"]
    breakout_mask = (close > bh) & (close.shift(1) <= bh.shift(1)) & (vr >= volume_ratio_threshold) & bh.notna() & vr.notna()
    breakdown_mask = (close < cma) & (close.shift(1) >= cma.shift(1)) & cma.notna()
    for idx in working.index[breakout_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "volume_breakout_buy",
            "label": "买入 / 放量突破",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"breakout_high": _jsonable_number(row["breakout_high"]), "volume_ratio": _jsonable_number(row["volume_ratio"]), "close_ma": _jsonable_number(row["close_ma"])},
        })
    for idx in working.index[breakdown_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "volume_breakdown_sell",
            "label": "卖出 / 跌回均线",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {"breakout_high": _jsonable_number(row["breakout_high"]), "volume_ratio": _jsonable_number(row["volume_ratio"]), "close_ma": _jsonable_number(row["close_ma"])},
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=("breakout_high", "volume_ratio"),
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=("breakout_high", "volume_ratio"),
        field_labels={"breakout_high": "BREAKOUT HIGH", "volume_ratio": "VOL RATIO"},
        state_field="state",
        state_labels={
            "bullish": "偏多状态：收盘价位于短期均线上方",
            "bearish": "偏空状态：收盘价位于短期均线下方",
            "neutral": "暂无有效状态：放量突破样本不足",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_composite_daily_signal(
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """计算综合日线信号。

    评分只聚合方向一致的、常见且可解释的日线条件，避免把所有指标简单堆叠成
    过度敏感的开关：趋势项给核心权重，动能、回归和成交量作为确认或反向扣分。
    """

    normalized_parameters = normalize_signal_parameters("composite_daily_signal", parameters)
    buy_score = int(normalized_parameters["buy_score"])
    sell_score = int(normalized_parameters["sell_score"])
    volume_ratio_threshold = float(normalized_parameters["volume_ratio"])
    adx_window = int(normalized_parameters["adx_window"])
    trend_adx_threshold = float(normalized_parameters["trend_adx_threshold"])
    definition = get_signal_definition("composite_daily_signal")
    if frame.empty:
        return _empty_signal_payload(definition, normalized_parameters)

    working = _prepare_signal_frame(frame)
    close = pd.to_numeric(working["Close"], errors="coerce")
    previous_close = close.shift(1)

    _has_pre = "ema20" in working.columns and "ema100" in working.columns
    if _has_pre:
        ema20 = pd.to_numeric(working["ema20"], errors="coerce")
        ema100 = pd.to_numeric(working["ema100"], errors="coerce")
    else:
        ema20 = close.ewm(span=20, adjust=False, min_periods=20).mean()
        ema100 = close.ewm(span=100, adjust=False, min_periods=100).mean()
    if "dif" in working.columns and "dea" in working.columns:
        dif = pd.to_numeric(working["dif"], errors="coerce")
        dea = pd.to_numeric(working["dea"], errors="coerce")
        hist = pd.to_numeric(working.get("hist", dif - dea), errors="coerce")
    else:
        fast_ema_raw = close.ewm(span=12, adjust=False, min_periods=12).mean()
        slow_ema_raw = close.ewm(span=26, adjust=False, min_periods=26).mean()
        dif = fast_ema_raw - slow_ema_raw
        dea = dif.ewm(span=9, adjust=False, min_periods=9).mean()
        hist = dif - dea

    if "rsi" in working.columns:
        rsi = pd.to_numeric(working["rsi"], errors="coerce")
    else:
        delta_c = close.diff()
        _gain = delta_c.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
        _loss = (-delta_c.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
        rsi = (100 - (100 / (1 + _gain / _loss.replace(0, np.nan)))).fillna(100).where(_gain.notna())

    if "middle" in working.columns and "upper" in working.columns:
        boll_middle = pd.to_numeric(working["middle"], errors="coerce")
        boll_upper = pd.to_numeric(working["upper"], errors="coerce")
        boll_lower = pd.to_numeric(working["lower"], errors="coerce")
    else:
        boll_middle = close.rolling(window=20, min_periods=20).mean()
        boll_std = close.rolling(window=20, min_periods=20).std(ddof=0)
        boll_upper = boll_middle + boll_std * 2.0
        boll_lower = boll_middle - boll_std * 2.0

    if "upper" in working.columns and "middle" in working.columns:
        donchian_upper = pd.to_numeric(working["upper"], errors="coerce")
        donchian_lower = pd.to_numeric(working["lower"], errors="coerce")
    else:
        high = pd.to_numeric(working["High"], errors="coerce")
        low = pd.to_numeric(working["Low"], errors="coerce")
        donchian_upper = high.rolling(window=20, min_periods=20).max().shift(1)
        donchian_lower = low.rolling(window=20, min_periods=20).min().shift(1)
    if "volume_ratio" in working.columns:
        volume_ratio = pd.to_numeric(working["volume_ratio"], errors="coerce")
    else:
        volume = pd.to_numeric(working["Volume"], errors="coerce")
        volume_ma = volume.rolling(window=20, min_periods=20).mean()
        volume_ratio = volume / volume_ma.replace(0, np.nan)

    if "adx" in working.columns and "plus_di" in working.columns:
        adx = pd.to_numeric(working["adx"], errors="coerce")
        plus_di = pd.to_numeric(working["plus_di"], errors="coerce")
        minus_di = pd.to_numeric(working["minus_di"], errors="coerce")
    else:
        high = pd.to_numeric(working["High"], errors="coerce")
        low = pd.to_numeric(working["Low"], errors="coerce")
        true_range = pd.concat([high - low, (high - previous_close).abs(), (low - previous_close).abs()], axis=1).max(axis=1)
        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=working.index)
        minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=working.index)
        atr = true_range.ewm(alpha=1 / adx_window, adjust=False, min_periods=adx_window).mean()
        plus_di = 100 * plus_dm.ewm(alpha=1 / adx_window, adjust=False, min_periods=adx_window).mean() / atr.replace(0, np.nan)
        minus_di = 100 * minus_dm.ewm(alpha=1 / adx_window, adjust=False, min_periods=adx_window).mean() / atr.replace(0, np.nan)
        dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
        adx = dx.ewm(alpha=1 / adx_window, adjust=False, min_periods=adx_window).mean()

    trend_strength = adx >= trend_adx_threshold
    raw_breakout_score = np.select([close > donchian_upper, close < donchian_lower], [1, -1], default=0)
    lower_rebound = (close >= boll_lower) & (previous_close < boll_lower.shift(1)) & (rsi > rsi.shift(1))
    upper_fall = (close <= boll_upper) & (previous_close > boll_upper.shift(1)) & (rsi < rsi.shift(1))

    working["trend_score"] = np.select(
        [(ema20 > ema100) & (close > ema100), (ema20 < ema100) & (close < ema100)],
        [2, -2],
        default=0,
    )
    working["momentum_score"] = np.select(
        [(dif > dea) & (hist > 0), (dif < dea) & (hist < 0)],
        [1, -1],
        default=0,
    )
    working["rsi_score"] = np.select(
        [
            (working["trend_score"] > 0) & rsi.between(40, 70, inclusive="both"),
            (working["trend_score"] < 0) & rsi.between(30, 60, inclusive="both"),
            rsi > 80,
            rsi < 20,
        ],
        [1, -1, -1, 1],
        default=0,
    )
    working["mean_reversion_score"] = np.select([lower_rebound, upper_fall], [1, -1], default=0)
    working["breakout_score"] = np.where(trend_strength, raw_breakout_score, 0)
    working["volume_score"] = np.select(
        [
            (working["breakout_score"] > 0) & (volume_ratio >= volume_ratio_threshold),
            (working["breakout_score"] < 0) & (volume_ratio >= volume_ratio_threshold),
        ],
        [1, -1],
        default=0,
    )
    working["adx"] = adx
    working["score"] = (
        working["trend_score"]
        + working["momentum_score"]
        + working["rsi_score"]
        + working["mean_reversion_score"]
        + working["breakout_score"]
        + working["volume_score"]
    )
    working["state"] = np.select([working["score"] >= buy_score, working["score"] <= sell_score], ["bullish", "bearish"], default="neutral")

    events: list[dict[str, object]] = []
    score = working["score"]
    buy_mask = (score >= float(buy_score)) & (score.shift(1) < float(buy_score))
    sell_mask = (score <= float(sell_score)) & (score.shift(1) > float(sell_score))
    for idx in working.index[buy_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "composite_buy",
            "label": "买入 / 综合信号",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {
                "score": _jsonable_number(row["score"]),
                "trend_score": _jsonable_number(row["trend_score"]),
                "momentum_score": _jsonable_number(row["momentum_score"]),
                "rsi_score": _jsonable_number(row["rsi_score"]),
                "mean_reversion_score": _jsonable_number(row["mean_reversion_score"]),
                "breakout_score": _jsonable_number(row["breakout_score"]),
                "volume_score": _jsonable_number(row["volume_score"]),
                "adx": _jsonable_number(row["adx"]),
            },
        })
    for idx in working.index[sell_mask]:
        row = working.loc[idx]
        events.append({
            "bar_time": row["Date"].isoformat(sep=" "),
            "event_type": "composite_sell",
            "label": "卖出 / 综合信号",
            "price": _jsonable_number(row["AdjClose"]),
            "values": {
                "score": _jsonable_number(row["score"]),
                "trend_score": _jsonable_number(row["trend_score"]),
                "momentum_score": _jsonable_number(row["momentum_score"]),
                "rsi_score": _jsonable_number(row["rsi_score"]),
                "mean_reversion_score": _jsonable_number(row["mean_reversion_score"]),
                "breakout_score": _jsonable_number(row["breakout_score"]),
                "volume_score": _jsonable_number(row["volume_score"]),
                "adx": _jsonable_number(row["adx"]),
            },
        })
    events.sort(key=lambda e: str(e["bar_time"]))

    segments = _build_binary_signal_segments(
        working,
        value_fields=definition.output_series,
        price_field="AdjClose",
        include_short_segments=include_short_segments,
    )
    return _finalize_signal_payload(
        definition,
        normalized_parameters,
        working,
        field_names=definition.output_series,
        field_labels={
            "score": "综合评分",
            "trend_score": "趋势分",
            "momentum_score": "动能分",
            "rsi_score": "RSI 分",
            "mean_reversion_score": "回归分",
            "breakout_score": "突破分",
            "volume_score": "量能分",
            "adx": "ADX",
        },
        state_field="state",
        state_labels={
            "bullish": f"偏多状态：综合评分达到买入阈值 {buy_score}",
            "bearish": f"偏空状态：综合评分达到卖出阈值 {sell_score}",
            "neutral": "中性状态：综合评分未触发买卖阈值",
        },
        events=events,
        segments=segments,
        limit=limit,
        start=start,
        end=end,
    )

def calculate_signal_payload(
    signal_key: str,
    frame: pd.DataFrame,
    *,
    parameters: dict[str, object] | None = None,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
    include_short_segments: bool = False,
) -> dict[str, object]:
    """按 signal_key 分发计算，供全量重算和单元测试复用。"""

    definition = get_signal_definition(signal_key)
    calculators = {
        "merla_trend_sma_6_13": calculate_merla_trend_sma_signal,
        "ema_cross_20_100": calculate_ema_cross_signal,
        "ema_cross_20_100_trend_filtered": calculate_trend_filtered_ema_cross_signal,
        "ema_cross_20_100_oscillation_filtered": calculate_oscillation_filtered_ema_cross_signal,
        "ema_cross_20_100_filtered": calculate_filtered_ema_cross_signal,
        "ema_cross_20_100_fast_rising_filtered": calculate_fast_rising_ema_cross_signal,
        "macd_cross_12_26_9": calculate_macd_cross_signal,
        "rsi_reversal_14": calculate_rsi_reversal_signal,
        "bollinger_reversion_20_2": calculate_bollinger_reversion_signal,
        "donchian_breakout_20": calculate_donchian_breakout_signal,
        "volume_breakout_20": calculate_volume_breakout_signal,
        "composite_daily_signal": calculate_composite_daily_signal,
    }
    try:
        calculator = calculators[definition.key]
    except KeyError as exc:
        raise ValueError(f"信号尚未实现：{signal_key}") from exc
    return calculator(
        frame,
        parameters=parameters,
        limit=limit,
        start=start,
        end=end,
        include_short_segments=include_short_segments,
    )

def _empty_signal_payload(definition: SignalDefinition, parameters: dict[str, object]) -> dict[str, object]:
    field_names = _field_names_for_definition(definition, parameters)
    return {
        "signal_key": definition.key,
        "display_name": definition.display_name,
        "parameters": parameters,
        "latest_state": _state_payload("neutral", None, {field: None for field in field_names}),
        "series": [
            {"name": _field_label_for_definition(definition, field, parameters), "field": field, "points": []}
            for field in field_names
        ],
        "events": [],
        "segments": [],
        "warnings": ["没有可用于信号计算的 K 线。"],
    }

def _field_names_for_definition(definition: SignalDefinition, parameters: dict[str, object]) -> list[str]:
    if definition.key in _EMA_CROSS_SIGNAL_KEYS:
        fast_span = int(parameters.get("fast_span", 20))
        slow_span = int(parameters.get("slow_span", 100))
        return [f"ema{fast_span}", f"ema{slow_span}"]
    if definition.key == "merla_trend_sma_6_13":
        fast_window = int(parameters.get("fast_window", 6))
        slow_window = int(parameters.get("slow_window", 13))
        return [f"sma{fast_window}", f"sma{slow_window}"]
    return list(definition.output_series)

def _field_label_for_definition(definition: SignalDefinition, field: str, parameters: dict[str, object]) -> str:
    if definition.key in _EMA_CROSS_SIGNAL_KEYS:
        fast_span = int(parameters.get("fast_span", 20))
        slow_span = int(parameters.get("slow_span", 100))
        labels = {f"ema{fast_span}": f"EMA{fast_span}", f"ema{slow_span}": f"EMA{slow_span}"}
        return labels.get(field, field.upper())
    if definition.key == "merla_trend_sma_6_13":
        fast_window = int(parameters.get("fast_window", 6))
        slow_window = int(parameters.get("slow_window", 13))
        labels = {f"sma{fast_window}": f"SMA{fast_window}", f"sma{slow_window}": f"SMA{slow_window}"}
        return labels.get(field, field.upper())
    labels = {
        "dif": "DIF",
        "dea": "DEA",
        "hist": "HIST",
        "rsi": "RSI",
        "middle": "MID",
        "upper": "UP",
        "lower": "LOW",
        "breakout_high": "BREAKOUT HIGH",
        "volume_ratio": "VOL RATIO",
        "score": "综合评分",
        "trend_score": "趋势分",
        "momentum_score": "动能分",
        "rsi_score": "RSI 分",
        "mean_reversion_score": "回归分",
        "breakout_score": "突破分",
        "volume_score": "量能分",
        "adx": "ADX",
    }
    return labels.get(field, field.upper())

def _series_points(frame: pd.DataFrame, field: str) -> list[dict[str, object]]:
    return [
        {
            "bar_time": bar_time.isoformat(sep=" "),
            "value": _jsonable_number(value),
        }
        for bar_time, value in iter_dataframe_tuples(frame, ("Date", field))
    ]

def _jsonable_number(value: object) -> float | None:
    if pd.isna(value):
        return None
    return float(value)
