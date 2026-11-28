"""按实际注资日期求解定投资金加权年化；不依赖行情读取或委托模拟。"""
from datetime import date
from math import exp, expm1, fsum, isfinite
from typing import Sequence


def calculate_xirr(contributions: Sequence[tuple[date, float]], end_date: date, final_value: float) -> tuple[float | None, str | None]:
    """在 log(1+r) 空间求解单向投入现金流的唯一根，保留 365 天及期末现金口径。"""
    if not contributions or all(day == end_date for day, _ in contributions):
        return None, "现金流没有时间跨度，无法计算年化。"
    if not isfinite(final_value) or final_value <= 0:
        return None, "期末市值无效，无法计算年化。"
    periods = [((end_date - day).days / 365, amount) for day, amount in contributions]
    min_years = min(years for years, _ in periods)
    max_years = max(years for years, _ in periods)

    def residual(log_rate: float) -> float:
        # 指数是年数的线性函数，只需区间端点；缩放方式与逐笔取最大值等价。
        scale = max(0.0, log_rate * min_years, log_rate * max_years)
        return fsum(amount * exp(log_rate * years - scale) for years, amount in periods) - final_value * exp(-scale)

    lo, hi = -32.0, 32.0
    if residual(lo) > 0 or residual(hi) < 0:
        return None, "无法在可靠数值范围内求得年化。"
    for _ in range(160):
        mid = (lo + hi) / 2
        # IEEE 754 的相邻浮点数之间已无可表示的中点；继续二分不会改变结果。
        if mid == lo or mid == hi:
            break
        if residual(mid) > 0:
            hi = mid
        else:
            lo = mid
    rate = expm1((lo + hi) / 2) * 100
    return (0.0 if abs(rate) < 1e-10 else rate), None
