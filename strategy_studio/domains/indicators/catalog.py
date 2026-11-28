from __future__ import annotations

"""技术指标注册表。

注册表只描述指标的稳定元数据和默认参数；计算逻辑放在 calculator 中，避免前端、
接口和回测报告各自维护一份指标名称和展示层级。
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal


IndicatorLayer = Literal["price_overlay", "sub_chart", "table_only"]


@dataclass(frozen=True)
class IndicatorDefinition:
    key: str
    display_name: str
    category: str
    layer: IndicatorLayer
    default_parameters: dict[str, object]
    output_fields: tuple[str, ...]
    warmup_bars: int
    description: str
    formula_version: str = "v1"

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "display_name": self.display_name,
            "category": self.category,
            "layer": self.layer,
            "default_parameters": dict(self.default_parameters),
            "output_fields": list(self.output_fields),
            "warmup_bars": self.warmup_bars,
            "description": self.description,
            "formula_version": self.formula_version,
        }


_INDICATORS: dict[str, IndicatorDefinition] = {
    "sma": IndicatorDefinition("sma", "SMA", "trend", "price_overlay", {"window": 20}, ("sma",), 20, "简单移动平均线。"),
    "ema": IndicatorDefinition("ema", "EMA", "trend", "price_overlay", {"span": 20}, ("ema",), 40, "指数移动平均线。"),
    "wma": IndicatorDefinition("wma", "WMA", "trend", "price_overlay", {"window": 20}, ("wma",), 20, "线性加权移动平均线。"),
    "macd": IndicatorDefinition(
        "macd",
        "MACD",
        "trend",
        "sub_chart",
        {"fast": 12, "slow": 26, "signal": 9},
        ("dif", "dea", "hist"),
        35,
        "快慢 EMA 差、信号线和柱状图。",
    ),
    "adx": IndicatorDefinition("adx", "ADX", "trend", "sub_chart", {"window": 14}, ("adx", "plus_di", "minus_di"), 28, "趋势强度指标。"),
    "rsi": IndicatorDefinition("rsi", "RSI", "momentum", "sub_chart", {"window": 14}, ("rsi",), 14, "相对强弱指标。"),
    "stochastic": IndicatorDefinition(
        "stochastic",
        "KDJ / Stochastic",
        "momentum",
        "sub_chart",
        {"window": 9, "smooth_k": 3, "smooth_d": 3},
        ("k", "d", "j"),
        15,
        "随机震荡指标，输出 K、D、J。",
    ),
    "cci": IndicatorDefinition("cci", "CCI", "momentum", "sub_chart", {"window": 20}, ("cci",), 20, "顺势指标。"),
    "roc": IndicatorDefinition("roc", "ROC", "momentum", "sub_chart", {"window": 12}, ("roc",), 12, "价格变化率。"),
    "williams_r": IndicatorDefinition("williams_r", "Williams %R", "momentum", "sub_chart", {"window": 14}, ("williams_r",), 14, "威廉指标。"),
    "bollinger": IndicatorDefinition(
        "bollinger",
        "Bollinger Bands",
        "volatility",
        "price_overlay",
        {"window": 20, "std": 2.0},
        ("middle", "upper", "lower", "bandwidth"),
        20,
        "布林带中轨、上轨、下轨和带宽。",
    ),
    "atr": IndicatorDefinition("atr", "ATR", "volatility", "sub_chart", {"window": 14}, ("atr",), 14, "平均真实波幅。"),
    "natr": IndicatorDefinition("natr", "NATR", "volatility", "sub_chart", {"window": 14}, ("natr",), 14, "按收盘价归一化的 ATR。"),
    "donchian": IndicatorDefinition(
        "donchian",
        "Donchian Channel",
        "volatility",
        "price_overlay",
        {"window": 20},
        ("upper", "lower", "middle"),
        20,
        "唐奇安通道。",
    ),
    "keltner": IndicatorDefinition(
        "keltner",
        "Keltner Channel",
        "volatility",
        "price_overlay",
        {"ema_span": 20, "atr_window": 10, "multiplier": 2.0},
        ("middle", "upper", "lower"),
        30,
        "EMA 中线与 ATR 通道。",
    ),
    "obv": IndicatorDefinition("obv", "OBV", "volume", "sub_chart", {}, ("obv",), 1, "能量潮指标。"),
    "mfi": IndicatorDefinition("mfi", "MFI", "volume", "sub_chart", {"window": 14}, ("mfi",), 14, "资金流量指标。"),
    "vwap": IndicatorDefinition("vwap", "VWAP", "volume", "price_overlay", {}, ("vwap",), 1, "成交量加权平均价。"),
    "volume_ma": IndicatorDefinition("volume_ma", "Volume MA", "volume", "sub_chart", {"window": 20}, ("volume_ma",), 20, "成交量移动平均。"),
    "volume_spike": IndicatorDefinition(
        "volume_spike",
        "Volume Spike",
        "volume",
        "sub_chart",
        {"window": 20},
        ("volume_ratio",),
        20,
        "当前成交量相对成交量均线的倍数。",
    ),
    "rolling_return": IndicatorDefinition(
        "rolling_return",
        "Rolling Return",
        "risk",
        "table_only",
        {"window": 20},
        ("return_pct",),
        20,
        "滚动收益率。",
    ),
    "rolling_volatility": IndicatorDefinition(
        "rolling_volatility",
        "Rolling Volatility",
        "risk",
        "table_only",
        {"window": 20, "annualization": 252},
        ("volatility_pct",),
        20,
        "滚动年化波动率。",
    ),
    "rolling_max_drawdown": IndicatorDefinition(
        "rolling_max_drawdown",
        "Rolling Max Drawdown",
        "risk",
        "table_only",
        {"window": 60},
        ("max_drawdown_pct",),
        60,
        "滚动窗口最大回撤。",
    ),
}

DEFAULT_INDICATOR_KEYS: tuple[str, ...] = (
    "sma",
    "ema",
    "wma",
    "macd",
    "rsi",
    "stochastic",
    "williams_r",
    "bollinger",
    "atr",
    "natr",
    "donchian",
    "keltner",
    "adx",
    "cci",
    "roc",
    "obv",
    "mfi",
    "vwap",
    "volume_ma",
    "volume_spike",
    "rolling_return",
    "rolling_volatility",
    "rolling_max_drawdown",
)

_PERSISTED_PARAMETER_VARIANTS: dict[str, tuple[dict[str, object], ...]] = {
    "ema": (
        {"span": 20},
        {"span": 100},
    ),
    "sma": (
        {"window": 20},
        {"window": 6},
        {"window": 13},
    ),
}


def list_indicator_definitions() -> list[IndicatorDefinition]:
    return list(_INDICATORS.values())


def get_indicator_definition(indicator_key: str) -> IndicatorDefinition:
    normalized = indicator_key.strip().lower()
    try:
        return _INDICATORS[normalized]
    except KeyError as exc:
        raise ValueError(f"不支持的技术指标：{indicator_key}") from exc


def list_persisted_indicator_parameters(indicator_key: str) -> tuple[dict[str, object], ...]:
    """返回指标宽表需要持久化的参数变体。"""

    definition = get_indicator_definition(indicator_key)
    raw_variants = _PERSISTED_PARAMETER_VARIANTS.get(definition.key)
    if raw_variants is None:
        return (normalize_indicator_parameters(definition.key, definition.default_parameters),)
    return tuple(normalize_indicator_parameters(definition.key, variant) for variant in raw_variants)


def normalize_indicator_parameters(indicator_key: str, parameters: dict[str, object] | None = None) -> dict[str, object]:
    definition = get_indicator_definition(indicator_key)
    merged = {**definition.default_parameters, **dict(parameters or {})}
    normalized: dict[str, object] = {}
    for key, value in merged.items():
        if isinstance(value, float):
            normalized[key] = round(value, 8)
        elif isinstance(value, str):
            normalized[key] = value.strip()
        else:
            normalized[key] = value
    return dict(sorted(normalized.items()))


def parameter_hash(parameters: dict[str, object]) -> str:
    """生成短哈希，作为同一指标不同参数版本的稳定标识。"""

    payload = json.dumps(parameters, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]
