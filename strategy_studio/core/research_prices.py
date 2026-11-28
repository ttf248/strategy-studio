from __future__ import annotations

"""研究价格与固定本金口径；复权单位不表示真实持股数量。"""

import numpy as np
import pandas as pd


RESEARCH_PRINCIPAL = 10_000.0
RESEARCH_PRICE_BASIS = "AdjClose（分红及拆股复权收盘价）"
RESEARCH_CALCULATION_VERSION = "adjusted-fixed-principal-next-open-v1"


def adjusted_ohlcv_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """返回同口径 OHLC；可重复调用，不修改原始行情。

    无 AdjClose 的数据按 Close 处理；提供 AdjClose 时不允许无效复权价
    静默混入原始价。日期和额外指标列保持不变。
    """
    working = frame.copy()
    if working.empty:
        return working
    close = pd.to_numeric(working["Close"], errors="coerce")
    adjusted = pd.to_numeric(working.get("AdjClose", close), errors="coerce")
    if (~np.isfinite(adjusted) | (adjusted <= 0) | ~np.isfinite(close) | (close <= 0)).any():
        raise ValueError("研究行情需要有效且大于零的 Close / AdjClose。")
    factor = adjusted / close
    for column in ("Open", "High", "Low"):
        if column in working:
            working[column] = pd.to_numeric(working[column], errors="coerce") * factor
    working["Close"] = adjusted
    working["AdjClose"] = adjusted
    return working
