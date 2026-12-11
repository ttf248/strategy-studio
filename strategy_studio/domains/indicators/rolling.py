"""线性时间加权均线；保持完整窗口预热与缺失值语义。"""
import numpy as np
from numba import njit


@njit(cache=True, nogil=True)
def weighted_mean(values: np.ndarray, window: int) -> np.ndarray:
    result = np.full(len(values), np.nan)
    total = 0.0
    weighted = 0.0
    valid = 0
    divisor = window * (window + 1) / 2
    for i in range(len(values)):
        value = values[i] if np.isfinite(values[i]) else 0.0
        if i < window:
            total += value
            weighted += (i + 1) * value
        else:
            previous = values[i - window] if np.isfinite(values[i - window]) else 0.0
            weighted += window * value - total
            total += value - previous
            valid -= int(np.isfinite(values[i - window]))
        valid += int(np.isfinite(values[i]))
        if i >= window - 1 and valid == window:
            result[i] = weighted / divisor
    return result
