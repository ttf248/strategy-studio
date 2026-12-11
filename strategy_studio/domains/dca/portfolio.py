"""多标的权重组合定投与定期/偏离度再平衡历史回测引擎。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import isfinite, sqrt
from typing import Literal, Sequence

from strategy_studio.domains.dca.cashflows import calculate_xirr
from strategy_studio.domains.dca.engine import CorporateActions, DcaSettings, PriceRows, build_schedule
from strategy_studio.domains.dca.risk import DcaRiskTracker, SQRT_252

RebalanceMode = Literal["none", "quarterly", "semiannual", "annual", "drift"]
_ZERO = Decimal(0)


@dataclass(frozen=True)
class PortfolioAssetInput:
    symbol: str
    weight: float
    prices: PriceRows
    corporate_actions: CorporateActions = ()
    currency: str = ""
    name: str = ""


@dataclass(frozen=True)
class PortfolioDcaSettings:
    start_date: date
    end_date: date
    base_amount: float = 1000.0
    frequency: Literal["weekly", "monthly"] = "monthly"
    weekdays: tuple[int, ...] = (3,)
    month_day: int = 1
    rebalance_mode: RebalanceMode = "quarterly"
    rebalance_drift_pct: float = 5.0
    reinvest_dividends: bool = True
    fee_rate_bps: float = 0.0
    slippage_bps: float = 0.0
    risk_free_rate_pct: float = 0.0

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError("组合回测开始日期不能晚于结束日期。")
        if not isfinite(self.base_amount) or not 1 <= self.base_amount <= 1_000_000_000:
            raise ValueError("每期组合总投入金额须在 1 至 1000000000 之间。")
        if self.rebalance_mode not in ("none", "quarterly", "semiannual", "annual", "drift"):
            raise ValueError("不支持的再平衡模式。")
        if not isfinite(self.rebalance_drift_pct) or not 0.5 <= self.rebalance_drift_pct <= 50:
            raise ValueError("偏离度再平衡阈值须在 0.5% 至 50% 之间。")
        if not isfinite(self.fee_rate_bps) or not 0 <= self.fee_rate_bps <= 1000:
            raise ValueError("费率须在 0 至 1000 bp 之间。")
        if not isfinite(self.slippage_bps) or not 0 <= self.slippage_bps <= 1000:
            raise ValueError("滑点须在 0 至 1000 bp 之间。")
        if not isfinite(self.risk_free_rate_pct) or not 0 <= self.risk_free_rate_pct <= 20:
            raise ValueError("无风险利率须在 0% 至 20% 之间。")


def _period_key(day: date, mode: RebalanceMode) -> tuple[int, int] | None:
    if mode == "quarterly":
        return (day.year, (day.month - 1) // 3)
    if mode == "semiannual":
        return (day.year, (day.month - 1) // 6)
    if mode == "annual":
        return (day.year, 0)
    return None


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs)
    dy = sum((y - my) ** 2 for y in ys)
    if dx <= 1e-18 or dy <= 1e-18:
        return None
    return round(max(-1.0, min(1.0, num / sqrt(dx * dy))), 4)


def run_portfolio_dca(
    assets: Sequence[PortfolioAssetInput],
    settings: PortfolioDcaSettings,
) -> dict[str, object]:
    """运行多标的权重组合历史定投回测，输出组合净值、再平衡事件、相关性矩阵与分散化收益。"""
    if len(assets) < 2 or len(assets) > 10:
        raise ValueError("组合定投需选择 2 至 10 只标的。")
    symbols = [a.symbol.strip().upper() for a in assets]
    if len(set(symbols)) != len(symbols):
        raise ValueError("组合内不能包含重复标的。")
    if any(not isfinite(a.weight) or a.weight <= 0 for a in assets):
        raise ValueError("各标的目标权重须大于 0。")
    total_w = sum(a.weight for a in assets)
    weights = [a.weight / total_w for a in assets]

    # 清洗每个标的的价格字典并确定共同可估值起点（跨市场节假日以前序收盘价结转估值）。
    price_maps: list[dict[date, float]] = []
    action_lists: list[list[tuple[date, str, float]]] = []
    first_dates: list[date] = []
    last_dates: list[date] = []
    all_dates_set: set[date] = set()
    for asset in assets:
        pmap: dict[date, float] = {}
        for day, val in asset.prices:
            if day <= settings.end_date and val is not None and isfinite(float(val)) and float(val) > 0:
                pmap[day] = float(val)
        in_range = sorted(d for d in pmap if d >= settings.start_date)
        if len(in_range) < 2:
            raise ValueError(f"{asset.symbol} 在所选区间内有效日线不足，无法参与组合回测。")
        first_dates.append(in_range[0])
        last_dates.append(in_range[-1])
        all_dates_set.update(in_range)
        price_maps.append(pmap)
        acts = sorted(
            [(d, kind, float(v)) for d, kind, v in asset.corporate_actions if settings.start_date <= d <= settings.end_date and float(v) > 0],
            key=lambda row: (row[0], row[1] != "split"),
        )
        action_lists.append(acts)

    common_start = max(first_dates)
    common_end = min(last_dates)
    if common_start >= common_end:
        raise ValueError("所选标的历史行情重叠区间不足，请调整起止日期或标的组合。")
    timeline = sorted(d for d in all_dates_set if common_start <= d <= common_end)
    if len(timeline) < 2:
        raise ValueError("组合重叠交易日不足。")

    # 对齐每日价格（节假日沿用上一已知收盘价）
    aligned_prices: list[list[float]] = []
    for pmap in price_maps:
        series: list[float] = []
        last_px = pmap[common_start] if common_start in pmap else pmap[max(d for d in pmap if d <= common_start)]
        for day in timeline:
            if day in pmap:
                last_px = pmap[day]
            series.append(last_px)
        aligned_prices.append(series)

    sched_settings = DcaSettings(
        start_date=common_start,
        end_date=common_end,
        frequency=settings.frequency,
        weekdays=settings.weekdays,
        month_day=settings.month_day,
    )
    schedule = set(build_schedule(timeline, sched_settings))
    if not schedule:
        raise ValueError("重叠区间内没有计划定投买入日。")

    fee_rate = settings.fee_rate_bps / 10000.0
    slippage_rate = settings.slippage_bps / 10000.0
    n_assets = len(assets)
    units = [0.0] * n_assets
    standalone_units = [0.0] * n_assets
    standalone_cash = [0.0] * n_assets
    standalone_invested = [0.0] * n_assets
    standalone_prev = [0.0] * n_assets
    standalone_nav = [1.0] * n_assets
    standalone_peak_nav = [1.0] * n_assets
    standalone_max_dd = [0.0] * n_assets
    asset_risk_trackers = [DcaRiskTracker(risk_free_rate_pct=settings.risk_free_rate_pct, keep_tail=False) for _ in range(n_assets)]
    asset_daily_returns: list[list[float]] = [[] for _ in range(n_assets)]
    action_cursors = [0] * n_assets
    asset_invested = [0.0] * n_assets
    cash = 0.0
    total_invested = 0.0
    total_fees = 0.0
    total_dividends = 0.0
    nav = peak_nav = 1.0
    max_drawdown = 0.0
    previous_total = 0.0
    contributions: list[tuple[date, float]] = []
    rebalance_events: list[dict[str, object]] = []
    equity_curve: list[dict[str, object]] = []
    portfolio_risk = DcaRiskTracker(risk_free_rate_pct=settings.risk_free_rate_pct, keep_tail=True)
    last_rebalance_period: tuple[int, int] | None = None
    buy_count = 0

    for idx, day in enumerate(timeline):
        # 1. 公司行动（拆股与分红）
        for i in range(n_assets):
            px = aligned_prices[i][idx]
            acts = action_lists[i]
            while action_cursors[i] < len(acts) and acts[action_cursors[i]][0] <= day:
                _, kind, val = acts[action_cursors[i]]
                if kind == "split":
                    units[i] *= val
                    standalone_units[i] *= val
                else:
                    inc = units[i] * val
                    total_dividends += inc
                    if settings.reinvest_dividends and px > 0:
                        units[i] += inc / px
                    else:
                        cash += inc
                    s_inc = standalone_units[i] * val
                    if settings.reinvest_dividends and px > 0:
                        standalone_units[i] += s_inc / px
                    else:
                        standalone_cash[i] += s_inc
                action_cursors[i] += 1

        # 记录单资产日收益率（用于相关性矩阵与分散化收益）
        if idx > 0:
            for i in range(n_assets):
                prev_px = aligned_prices[i][idx - 1]
                cur_px = aligned_prices[i][idx]
                if prev_px > 0:
                    asset_daily_returns[i].append(cur_px / prev_px - 1.0)

        before_deposit_total = sum(units[i] * aligned_prices[i][idx] for i in range(n_assets)) + cash
        if previous_total > 0:
            nav *= before_deposit_total / previous_total

        # 2. 计划定投日按目标权重分配注资
        deposit_today = 0.0
        if day in schedule:
            deposit_today = settings.base_amount
            total_invested += deposit_today
            contributions.append((day, deposit_today))
            buy_count += 1
            for i in range(n_assets):
                alloc = deposit_today * weights[i]
                fee_i = alloc * fee_rate
                net_alloc = max(0.0, alloc - fee_i)
                buy_px = aligned_prices[i][idx] * (1.0 + slippage_rate)
                qty = net_alloc / buy_px if buy_px > 0 else 0.0
                units[i] += qty
                asset_invested[i] += alloc
                total_fees += fee_i

                # 同期独立定投该单一资产（用于归因对照）
                s_before = standalone_units[i] * aligned_prices[i][idx] + standalone_cash[i]
                if standalone_prev[i] > 0:
                    standalone_nav[i] *= s_before / standalone_prev[i]
                standalone_units[i] += qty
                standalone_invested[i] += alloc
                s_after = standalone_units[i] * aligned_prices[i][idx] + standalone_cash[i]
                if s_before + alloc > 0:
                    standalone_nav[i] *= s_after / (s_before + alloc)
                standalone_prev[i] = s_after
        else:
            for i in range(n_assets):
                s_now = standalone_units[i] * aligned_prices[i][idx] + standalone_cash[i]
                if standalone_prev[i] > 0:
                    standalone_nav[i] *= s_now / standalone_prev[i]
                standalone_prev[i] = s_now

        for i in range(n_assets):
            if standalone_invested[i] > 0:
                standalone_peak_nav[i] = max(standalone_peak_nav[i], standalone_nav[i])
                standalone_max_dd[i] = max(standalone_max_dd[i], (1.0 - standalone_nav[i] / standalone_peak_nav[i]) * 100.0)
                asset_risk_trackers[i].observe(day, invested=Decimal(str(standalone_invested[i])), nav=Decimal(str(standalone_nav[i])))

        after_buy_total = sum(units[i] * aligned_prices[i][idx] for i in range(n_assets)) + cash
        pre_trade_val = before_deposit_total + deposit_today
        if pre_trade_val > 0:
            nav *= after_buy_total / pre_trade_val

        # 3. 定期 / 偏离度再平衡
        mv_list = [units[i] * aligned_prices[i][idx] for i in range(n_assets)]
        mv_total = sum(mv_list)
        if mv_total > 0 and buy_count >= 1 and settings.rebalance_mode != "none":
            cur_weights = [mv / mv_total for mv in mv_list]
            max_drift_pct = max(abs(cw - tw) * 100.0 for cw, tw in zip(cur_weights, weights))
            should_rebalance = False
            if settings.rebalance_mode == "drift":
                should_rebalance = max_drift_pct >= settings.rebalance_drift_pct
            else:
                p_key = _period_key(day, settings.rebalance_mode)
                if last_rebalance_period is None:
                    last_rebalance_period = p_key
                elif p_key != last_rebalance_period:
                    should_rebalance = True
                    last_rebalance_period = p_key

            if should_rebalance and max_drift_pct >= 0.05:
                pre_rebal_total = mv_total + cash
                turnover = 0.0
                rebal_fee = 0.0
                for i in range(n_assets):
                    target_mv = mv_total * weights[i]
                    diff = target_mv - mv_list[i]
                    turnover += abs(diff) / 2.0
                    trade_fee = abs(diff) * fee_rate
                    rebal_fee += trade_fee
                    px = aligned_prices[i][idx]
                    if diff > 0:
                        exec_px = px * (1.0 + slippage_rate)
                        units[i] += max(0.0, diff - trade_fee) / exec_px if exec_px > 0 else 0.0
                    elif diff < 0:
                        exec_px = px * (1.0 - slippage_rate)
                        sell_val = -diff
                        units[i] = max(0.0, units[i] - (sell_val + trade_fee) / exec_px) if exec_px > 0 else units[i]
                total_fees += rebal_fee
                mv_list = [units[i] * aligned_prices[i][idx] for i in range(n_assets)]
                mv_total = sum(mv_list)
                after_rebal_total = mv_total + cash
                if pre_rebal_total > 0:
                    nav *= after_rebal_total / pre_rebal_total
                new_weights = [mv / mv_total for mv in mv_list] if mv_total > 0 else weights
                rebalance_events.append({
                    "date": day.isoformat(),
                    "turnover": round(turnover, 2),
                    "fee": round(rebal_fee, 2),
                    "max_drift_pct_before": round(max_drift_pct, 2),
                    "weights_before": {symbols[i]: round(cur_weights[i] * 100.0, 2) for i in range(n_assets)},
                    "weights_after": {symbols[i]: round(new_weights[i] * 100.0, 2) for i in range(n_assets)},
                })

        total_assets = mv_total + cash
        peak_nav = max(peak_nav, nav)
        drawdown_pct = (nav / peak_nav - 1.0) * 100.0 if peak_nav > 0 else 0.0
        max_drawdown = max(max_drawdown, -drawdown_pct)
        if total_invested > 0:
            portfolio_risk.observe(day, invested=Decimal(str(total_invested)), nav=Decimal(str(nav)))
        previous_total = total_assets

        cur_weights_pct = {symbols[i]: round((mv_list[i] / mv_total * 100.0) if mv_total > 0 else 0.0, 2) for i in range(n_assets)}
        equity_curve.append({
            "date": day.isoformat(),
            "invested_amount": round(total_invested, 2),
            "total_assets": round(total_assets, 2),
            "profit": round(total_assets - total_invested, 2),
            "return_pct": round((total_assets / total_invested - 1.0) * 100.0, 4) if total_invested > 0 else None,
            "drawdown_pct": round(drawdown_pct, 4) if total_invested > 0 else None,
            "unit_nav": round(nav, 6) if total_invested > 0 else None,
            "weights": cur_weights_pct,
        })

    final_mv = [units[i] * aligned_prices[i][-1] for i in range(n_assets)]
    final_mv_total = sum(final_mv)
    final_value = final_mv_total + cash
    profit = final_value - total_invested
    return_pct = (profit / total_invested * 100.0) if total_invested > 0 else None
    xirr_pct, xirr_reason = calculate_xirr(contributions, timeline[-1], final_value)
    risk_metrics = portfolio_risk.snapshot(include_tail=True)

    # 相关性矩阵与分散化效果
    corr_matrix: list[list[float | None]] = []
    for i in range(n_assets):
        row_corr: list[float | None] = []
        for j in range(n_assets):
            row_corr.append(1.0 if i == j else _pearson(asset_daily_returns[i], asset_daily_returns[j]))
        corr_matrix.append(row_corr)

    asset_breakdown = []
    weighted_vol_sum = 0.0
    vol_weight_total = 0.0
    for i, asset in enumerate(assets):
        a_risk = asset_risk_trackers[i].snapshot(include_tail=False)
        a_vol = a_risk["annualized_volatility_pct"] if a_risk else None
        if a_vol is not None:
            weighted_vol_sum += weights[i] * a_vol
            vol_weight_total += weights[i]
        s_final = standalone_units[i] * aligned_prices[i][-1] + standalone_cash[i]
        s_ret = ((s_final / standalone_invested[i] - 1.0) * 100.0) if standalone_invested[i] > 0 else None
        asset_breakdown.append({
            "symbol": symbols[i],
            "name": asset.name or symbols[i],
            "currency": asset.currency,
            "target_weight_pct": round(weights[i] * 100.0, 2),
            "final_weight_pct": round((final_mv[i] / final_mv_total * 100.0) if final_mv_total > 0 else 0.0, 2),
            "invested_amount": round(asset_invested[i], 2),
            "final_value": round(final_mv[i], 2),
            "standalone_return_pct": round(s_ret, 4) if s_ret is not None else None,
            "standalone_max_drawdown_pct": round(standalone_max_dd[i], 4),
            "annualized_volatility_pct": a_vol,
        })

    weighted_avg_vol = (weighted_vol_sum / vol_weight_total) if vol_weight_total > 0 else None
    port_vol = risk_metrics["annualized_volatility_pct"] if risk_metrics else None
    diversification_ratio = (round(weighted_avg_vol / port_vol, 4) if weighted_avg_vol and port_vol and port_vol > 1e-9 else None)
    vol_reduction = (round(weighted_avg_vol - port_vol, 4) if weighted_avg_vol is not None and port_vol is not None else None)

    return {
        "data_start_date": common_start.isoformat(),
        "valuation_date": common_end.isoformat(),
        "trading_days": len(timeline),
        "buy_count": buy_count,
        "rebalance_count": len(rebalance_events),
        "invested_amount": round(total_invested, 2),
        "final_value": round(final_value, 2),
        "profit": round(profit, 2),
        "return_pct": round(return_pct, 4) if return_pct is not None else None,
        "xirr_pct": xirr_pct,
        "xirr_reason": xirr_reason,
        "fees": round(total_fees, 2),
        "dividend_income": round(total_dividends, 2),
        "max_drawdown_pct": round(max_drawdown, 4),
        "risk_metrics": risk_metrics,
        "diversification": {
            "weighted_avg_volatility_pct": round(weighted_avg_vol, 4) if weighted_avg_vol is not None else None,
            "portfolio_volatility_pct": port_vol,
            "volatility_reduction_pct": vol_reduction,
            "diversification_ratio": diversification_ratio,
        },
        "correlation": {"symbols": symbols, "matrix": corr_matrix},
        "assets": asset_breakdown,
        "rebalance_events": rebalance_events,
        "equity_curve": equity_curve,
    }
