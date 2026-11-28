from __future__ import annotations

"""基于 pandas 的技术指标计算器。"""

import math
from collections.abc import Callable

import numpy as np
import pandas as pd
from strategy_studio.core.research_prices import adjusted_ohlcv_frame
from strategy_studio.domains.indicators.rolling import weighted_mean

from strategy_studio.domains.indicators.catalog import get_indicator_definition, normalize_indicator_parameters


def _as_number(value: object, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if math.isnan(number) or math.isinf(number):
        return fallback
    return number


def _as_int(value: object, fallback: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return fallback


def _prepare_price_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """归一化行情列名和时间索引。

    同步层传入的是 Date/Open/High/Low/Close/Volume，回测层经常使用 Date index。
    计算器统一转换为小写列和 DatetimeIndex，便于后续指标公式复用。
    """

    if frame.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    normalized = frame.copy()
    column_map = {column: str(column).strip().lower() for column in normalized.columns}
    normalized.rename(columns=column_map, inplace=True)
    if "date" in normalized.columns:
        normalized["date"] = pd.to_datetime(normalized["date"])
        normalized.set_index("date", inplace=True)
    elif not isinstance(normalized.index, pd.DatetimeIndex):
        normalized.index = pd.to_datetime(normalized.index)
    required = ("open", "high", "low", "close", "volume")
    missing = [column for column in required if column not in normalized.columns]
    if missing:
        raise ValueError(f"计算技术指标缺少行情列：{', '.join(missing)}")
    normalized = normalized.sort_index()
    for column in required:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    # 指标预计算与信号补算共享复权及有效性校验规则。
    if "adjclose" in normalized.columns:
        price_columns = {"open": "Open", "high": "High", "low": "Low", "close": "Close", "adjclose": "AdjClose"}
        normalized.rename(columns=price_columns, inplace=True)
        normalized = adjusted_ohlcv_frame(normalized)
        normalized.rename(columns={value: key for key, value in price_columns.items()}, inplace=True)
    return normalized[list(required)]


def _true_range(data: pd.DataFrame) -> pd.Series:
    previous_close = data["close"].shift(1)
    ranges = pd.concat(
        [
            data["high"] - data["low"],
            (data["high"] - previous_close).abs(),
            (data["low"] - previous_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def _sma(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    return pd.DataFrame({"sma": data["close"].rolling(window=window, min_periods=window).mean()})


def _ema(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    span = _as_int(params.get("span"), 20)
    return pd.DataFrame({"ema": data["close"].ewm(span=span, adjust=False, min_periods=span).mean()})


def _wma(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    return pd.DataFrame({"wma": weighted_mean(data["close"].to_numpy(dtype=float), window)}, index=data.index)


def _macd(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    fast = _as_int(params.get("fast"), 12)
    slow = _as_int(params.get("slow"), 26)
    signal = _as_int(params.get("signal"), 9)
    fast_ema = data["close"].ewm(span=fast, adjust=False, min_periods=fast).mean()
    slow_ema = data["close"].ewm(span=slow, adjust=False, min_periods=slow).mean()
    dif = fast_ema - slow_ema
    dea = dif.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"dif": dif, "dea": dea, "hist": dif - dea})


def _rsi(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 14)
    delta = data["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return pd.DataFrame({"rsi": rsi.fillna(100).where(gain.notna())})


def _stochastic(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 9)
    smooth_k = _as_int(params.get("smooth_k"), 3)
    smooth_d = _as_int(params.get("smooth_d"), 3)
    lowest_low = data["low"].rolling(window=window, min_periods=window).min()
    highest_high = data["high"].rolling(window=window, min_periods=window).max()
    raw_k = (data["close"] - lowest_low) / (highest_high - lowest_low).replace(0, np.nan) * 100
    k = raw_k.rolling(window=smooth_k, min_periods=smooth_k).mean()
    d = k.rolling(window=smooth_d, min_periods=smooth_d).mean()
    return pd.DataFrame({"k": k, "d": d, "j": 3 * k - 2 * d})


def _bollinger(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    std_multiplier = _as_number(params.get("std"), 2.0)
    middle = data["close"].rolling(window=window, min_periods=window).mean()
    std = data["close"].rolling(window=window, min_periods=window).std(ddof=0)
    upper = middle + std * std_multiplier
    lower = middle - std * std_multiplier
    return pd.DataFrame({"middle": middle, "upper": upper, "lower": lower, "bandwidth": (upper - lower) / middle.replace(0, np.nan)})


def _atr(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 14)
    return pd.DataFrame({"atr": _true_range(data).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()})


def _natr(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    atr = _atr(data, params)["atr"]
    return pd.DataFrame({"natr": atr / data["close"].replace(0, np.nan) * 100})


def _adx(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 14)
    up_move = data["high"].diff()
    down_move = -data["low"].diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=data.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=data.index)
    atr = _true_range(data).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / window, adjust=False, min_periods=window).mean() / atr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1 / window, adjust=False, min_periods=window).mean() / atr.replace(0, np.nan)
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
    adx = dx.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    return pd.DataFrame({"adx": adx, "plus_di": plus_di, "minus_di": minus_di})


def _cci(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    typical = (data["high"] + data["low"] + data["close"]) / 3
    ma = typical.rolling(window=window, min_periods=window).mean()
    mean_dev = (typical - ma).abs().rolling(window=window, min_periods=window).mean()
    return pd.DataFrame({"cci": (typical - ma) / (0.015 * mean_dev.replace(0, np.nan))})


def _roc(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 12)
    return pd.DataFrame({"roc": data["close"].pct_change(periods=window) * 100})


def _williams_r(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 14)
    highest_high = data["high"].rolling(window=window, min_periods=window).max()
    lowest_low = data["low"].rolling(window=window, min_periods=window).min()
    return pd.DataFrame({"williams_r": -100 * (highest_high - data["close"]) / (highest_high - lowest_low).replace(0, np.nan)})


def _obv(data: pd.DataFrame, _params: dict[str, object]) -> pd.DataFrame:
    direction = np.sign(data["close"].diff()).fillna(0)
    return pd.DataFrame({"obv": (direction * data["volume"].fillna(0)).cumsum()})


def _mfi(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 14)
    typical = (data["high"] + data["low"] + data["close"]) / 3
    raw_money_flow = typical * data["volume"]
    direction = typical.diff()
    positive_flow = raw_money_flow.where(direction > 0, 0.0).rolling(window=window, min_periods=window).sum()
    negative_flow = raw_money_flow.where(direction < 0, 0.0).rolling(window=window, min_periods=window).sum().abs()
    ratio = positive_flow / negative_flow.replace(0, np.nan)
    mfi = 100 - (100 / (1 + ratio))
    return pd.DataFrame({"mfi": mfi})


def _vwap(data: pd.DataFrame, _params: dict[str, object]) -> pd.DataFrame:
    typical = (data["high"] + data["low"] + data["close"]) / 3
    cumulative_volume = data["volume"].replace(0, np.nan).cumsum()
    return pd.DataFrame({"vwap": (typical * data["volume"]).cumsum() / cumulative_volume})


def _volume_ma(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    return pd.DataFrame({"volume_ma": data["volume"].rolling(window=window, min_periods=window).mean()})


def _volume_spike(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    volume_ma = _volume_ma(data, params)["volume_ma"]
    return pd.DataFrame({"volume_ratio": data["volume"] / volume_ma.replace(0, np.nan)})


def _donchian(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    upper = data["high"].rolling(window=window, min_periods=window).max()
    lower = data["low"].rolling(window=window, min_periods=window).min()
    return pd.DataFrame({"upper": upper, "lower": lower, "middle": (upper + lower) / 2})


def _keltner(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    ema_span = _as_int(params.get("ema_span"), 20)
    atr_window = _as_int(params.get("atr_window"), 10)
    multiplier = _as_number(params.get("multiplier"), 2.0)
    middle = data["close"].ewm(span=ema_span, adjust=False, min_periods=ema_span).mean()
    atr = _atr(data, {"window": atr_window})["atr"]
    return pd.DataFrame({"middle": middle, "upper": middle + multiplier * atr, "lower": middle - multiplier * atr})


def _rolling_return(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    return pd.DataFrame({"return_pct": data["close"].pct_change(periods=window) * 100})


def _rolling_volatility(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 20)
    annualization = _as_number(params.get("annualization"), 252.0)
    returns = data["close"].pct_change()
    return pd.DataFrame({"volatility_pct": returns.rolling(window=window, min_periods=window).std(ddof=0) * math.sqrt(annualization) * 100})


def _rolling_max_drawdown(data: pd.DataFrame, params: dict[str, object]) -> pd.DataFrame:
    window = _as_int(params.get("window"), 60)
    rolling_high = data["close"].rolling(window=window, min_periods=window).max()
    drawdown = data["close"] / rolling_high.replace(0, np.nan) - 1
    return pd.DataFrame({"max_drawdown_pct": drawdown.rolling(window=window, min_periods=window).min() * 100})


_CALCULATORS: dict[str, Callable[[pd.DataFrame, dict[str, object]], pd.DataFrame]] = {
    "sma": _sma,
    "ema": _ema,
    "wma": _wma,
    "macd": _macd,
    "adx": _adx,
    "rsi": _rsi,
    "stochastic": _stochastic,
    "cci": _cci,
    "roc": _roc,
    "williams_r": _williams_r,
    "bollinger": _bollinger,
    "atr": _atr,
    "natr": _natr,
    "donchian": _donchian,
    "keltner": _keltner,
    "obv": _obv,
    "mfi": _mfi,
    "vwap": _vwap,
    "volume_ma": _volume_ma,
    "volume_spike": _volume_spike,
    "rolling_return": _rolling_return,
    "rolling_volatility": _rolling_volatility,
    "rolling_max_drawdown": _rolling_max_drawdown,
}


def calculate_indicator_frame(
    price_frame: pd.DataFrame,
    indicator_key: str,
    parameters: dict[str, object] | None = None,
    *,
    _prepared_frame: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """计算单个指标，返回与 K 线时间索引对齐的 DataFrame。"""

    definition = get_indicator_definition(indicator_key)
    normalized_parameters = normalize_indicator_parameters(definition.key, parameters)
    data = _prepared_frame if _prepared_frame is not None else _prepare_price_frame(price_frame)
    if data.empty:
        return pd.DataFrame(columns=list(definition.output_fields))
    result = _CALCULATORS[definition.key](data, normalized_parameters)
    return result.replace([np.inf, -np.inf], np.nan)
