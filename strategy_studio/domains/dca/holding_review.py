"""把当前持仓和近期定投节奏放入相同的历史行情窗口。"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from math import log1p

import numpy as np
from numpy.typing import NDArray

from strategy_studio.domains.dca.cashflows import calculate_xirr

STRATEGIES = ("current", "monthly", "split")


@dataclass(frozen=True)
class ReviewHolding:
    symbol: str
    value: float
    cost: float
    monthly_orders: Mapping[int, float]


@dataclass(frozen=True)
class ReviewHistory:
    holding: ReviewHolding
    closes: Sequence[tuple[date, float]]


@dataclass(frozen=True)
class ReviewWindow:
    end: date
    opening_cost: float
    opening_value: float
    deposits: NDArray[np.float64]
    values: NDArray[np.float64]


def shift_month(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _schedule(history: ReviewHistory, months: Sequence[date], start: date, end: date):
    holding = history.holding
    days = [day for day, _ in history.closes]
    deposit = np.zeros((end - start).days + 1)
    orders = np.zeros((len(STRATEGIES), len(deposit)))
    budget = sum(holding.monthly_orders.values())
    for month in months:
        following = shift_month(month, 1)
        start_trade = bisect_left(days, month)
        end_trade = bisect_left(days, following)
        if start_trade == end_trade:
            return None
        deposit[(month - start).days] = budget
        plans = (holding.monthly_orders, {1: budget}, dict.fromkeys((1, 8, 15, 22), budget / 4))
        for row, plan in enumerate(plans):
            for day, amount in plan.items():
                target = month + timedelta(days=day - 1)
                index = min(bisect_left(days, target, lo=start_trade), end_trade - 1)
                orders[row, (days[index] - start).days] += amount
    return deposit, orders


def _daily_prices(history: ReviewHistory, start: date, end: date):
    """非交易日沿用最近收盘。缺少月初参考价或行情中断时跳过整个窗口。"""
    days = [day for day, _ in history.closes]
    first = bisect_left(days, start) - 1
    last = bisect_left(days, end)
    if first < 0 or last >= len(days):
        return None
    closing_dates = days[first:last + 1]
    if any((right - left).days > 14 for left, right in zip(closing_dates, closing_dates[1:])):
        return None
    offsets = np.fromiter(((day - start).days for day in closing_dates), dtype=int)
    prices = np.asarray([price for _, price in history.closes[first:last + 1]])
    values = prices[np.searchsorted(offsets, np.arange((end - start).days + 1), side="right") - 1]
    # 起始持仓以首个模拟月开始前可见的收盘价建仓。
    return prices[0], values


def _simulate_window(
    histories: Sequence[ReviewHistory], start: date, horizon: int, fee_bps: int,
) -> ReviewWindow | None:
    months = [shift_month(start, offset) for offset in range(horizon)]
    end = shift_month(start, horizon)
    net = 1 - fee_bps / 10_000
    total = np.zeros((len(STRATEGIES), (end - start).days + 1))
    deposits = np.zeros(total.shape[1])
    for history in histories:
        price_data = _daily_prices(history, start, end)
        schedule = _schedule(history, months, start, end)
        if price_data is None or schedule is None:
            return None
        opening_price, prices = price_data
        fresh_cash, orders = schedule
        cash = np.cumsum(fresh_cash - orders, axis=1)
        units = history.holding.value / opening_price + np.cumsum(orders * net / prices, axis=1)
        total += units * prices + cash
        deposits += fresh_cash
    return ReviewWindow(
        end=end,
        opening_cost=sum(history.holding.cost for history in histories),
        opening_value=sum(history.holding.value for history in histories),
        deposits=deposits,
        values=total,
    )


def _window_metrics(window: ReviewWindow, start: date):
    indices = np.flatnonzero(window.deposits)
    cash_flows = [(start, window.opening_cost), *((start + timedelta(days=int(i)), float(window.deposits[i])) for i in indices)]
    days = np.arange(len(window.deposits))
    principal = window.opening_cost + np.cumsum(window.deposits)
    growth = np.exp(days * (log1p(0.05) / 365))
    hurdle = growth * (window.opening_cost + np.cumsum(window.deposits / growth))
    metrics = []
    for path in window.values:
        recovered = np.flatnonzero(path >= principal - 0.005)
        reached_target = np.flatnonzero((days >= 365) & (path >= hurdle - 0.005))
        before_flow = path - window.deposits
        previous = np.r_[window.opening_value, path[:-1]]
        twr = np.r_[1.0, np.cumprod(before_flow / previous)]
        drawdown = 1 - twr / np.maximum.accumulate(twr)
        xirr, _ = calculate_xirr(cash_flows, window.end, float(path[-1]))
        metrics.append((
            0 if window.opening_value >= window.opening_cost else int(recovered[0]) if recovered.size else None,
            int(reached_target[0]) if reached_target.size else None,
            bool(path[-1] >= hurdle[-1] - 0.005),
            xirr,
            float(drawdown.max()) * 100,
        ))
    return metrics


def _milestone(values: Sequence[int | None]) -> dict[str, float | int | None]:
    reached = sorted(value for value in values if value is not None)
    middle = (len(values) - 1) // 2
    return {
        "rate_pct": round(100 * len(reached) / len(values), 2),
        "p50_days": reached[middle] if len(reached) > middle else None,
    }


def compare_holding_review(histories: Sequence[ReviewHistory], horizon: int, fee_bps: int) -> dict[str, object]:
    if not histories or any(not history.closes for history in histories):
        return {"sample_count": 0, "window_starts": [], "strategies": [], "rankings": {}}
    start = shift_month(max(history.closes[0][0] for history in histories), 1)
    end = min(history.closes[-1][0] for history in histories)
    outcomes = []
    window_starts = []
    while shift_month(start, horizon) <= end:
        window = _simulate_window(histories, start, horizon, fee_bps)
        if window is not None:
            outcomes.append(_window_metrics(window, start))
            window_starts.append(start)
        start = shift_month(start, 1)
    rows = []
    for key, values in zip(STRATEGIES, zip(*outcomes)):
        recovery, target, target_end, rates, drawdowns = zip(*values)
        annualized = [rate for rate in rates if rate is not None]
        rows.append({
            "strategy": key,
            "recovery": _milestone(recovery),
            "target": _milestone(target),
            "target_end_rate_pct": round(100 * sum(target_end) / len(values), 2),
            "xirr_p50_pct": round(float(np.median(annualized)), 2) if annualized else None,
            "drawdown_p50_pct": round(float(np.median(drawdowns)), 2),
        })
    return {"sample_count": len(outcomes), "window_starts": window_starts, "strategies": rows, "rankings": _rankings(rows)}


def _crossovers(differences: Sequence[float], start: date):
    """在分币精度下识别领先方切换，持平日延续此前的领先方。"""
    previous = 0
    alternate_first_lead = None
    crossovers = []
    for offset, difference in enumerate(differences):
        if difference == 0:
            continue
        leader = 1 if difference > 0 else -1
        day = start + timedelta(days=offset)
        if leader == 1 and alternate_first_lead is None:
            alternate_first_lead = day
        if previous and leader != previous:
            crossovers.append({
                "date": day,
                "leader": "alternative" if leader == 1 else "current",
            })
        previous = leader
    return crossovers, alternate_first_lead


def holding_review_curve(histories: Sequence[ReviewHistory], start: date, horizon: int,
                         fee_bps: int, alternative: str) -> dict[str, object]:
    """重放一个与摘要同口径的完整窗口，返回两种节奏的收益轨迹。"""
    if start.day != 1:
        raise ValueError("请选择历史窗口列表中的月初日期。")
    if alternative not in STRATEGIES[1:]:
        raise ValueError("请选择有效的对照节奏。")
    window = _simulate_window(histories, start, horizon, fee_bps) if histories else None
    if window is None:
        raise ValueError("所选窗口缺少完整行情覆盖。")
    principal = window.opening_cost + np.cumsum(window.deposits)
    current, alternate = window.values[[0, STRATEGIES.index(alternative)]]
    differences = [round(float(delta), 2) for delta in alternate - current]
    crossovers, alternate_first_lead = _crossovers(differences, start)
    points = [
        {
            "date": start + timedelta(days=index),
            "current_pct": round(float((old / capital - 1) * 100), 4),
            "alternative_pct": round(float((new / capital - 1) * 100), 4),
            "current_profit": round(float(old - capital), 2),
            "alternative_profit": round(float(new - capital), 2),
            "gap_pct": round(float((new - old) / capital * 100), 4),
            "gap_amount": differences[index],
        }
        for index, (old, new, capital) in enumerate(zip(current, alternate, principal))
    ]
    return {
        "start_date": start, "end_date": window.end, "points": points,
        "crossovers": crossovers, "alternative_first_lead": alternate_first_lead,
    }


def _rankings(rows):
    if not rows:
        return {}

    def target_rank(row):
        rate = row["xirr_p50_pct"]
        return (row["target_end_rate_pct"], rate if rate is not None else float("-inf"),
                -row["drawdown_p50_pct"])

    def recovery_rank(row):
        recovery = row["recovery"]
        days = recovery["p50_days"]
        return (recovery["rate_pct"], -days if days is not None else float("-inf"), *target_rank(row))

    results = {}
    for objective, key in (("target", target_rank), ("recovery", recovery_rank)):
        best = max(map(key, rows))
        results[objective] = {
            "leaders": [row["strategy"] for row in rows if key(row) == best],
            "alternative": max((row for row in rows if row["strategy"] != "current"), key=key)["strategy"],
        }
    return results
