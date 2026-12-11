"""定额金额、理想金额与定额股数：足额投入、预算或数量结转、整股成交与现金流。"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from calendar import monthrange
from concurrent.futures import CancelledError
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_CEILING
from functools import lru_cache
from math import isfinite
import re
from typing import Literal, Mapping, Sequence

from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule
from strategy_studio.domains.dca.cashflows import calculate_xirr
from strategy_studio.domains.dca.metrics import AccountMetrics
from strategy_studio.domains.dca.exit import DcaExitTracker
from strategy_studio.domains.dca.performance import DcaPerformanceTracker
from strategy_studio.domains.dca.risk import DcaRiskTracker


REFERENCE_SYMBOL = "510300.SS"
DanjuanMode = Literal["buy_less", "fixed_minimum"]
DcaStrategy = Literal["alipay", "alipay_change", "danjuan", "fixed"]
DCA_STRATEGIES: tuple[DcaStrategy, ...] = ("fixed", "alipay", "alipay_change", "danjuan")
PriceRows = Sequence[tuple[date, float | None]]
CorporateActions = Sequence[tuple[date, str, float]]
_ZERO = Decimal(0)
_CENT = Decimal("0.01")
_CHANGE_THRESHOLDS = tuple(map(Decimal, ("0.025", "0.05", "0.075", "0.10", "0.15", "0.20", "0.25")))
_CHANGE_UP_RATES = tuple(map(Decimal, ("1", "0.9", "0.8", "0.7", "0.6", "0.55", "0.525", "0.5")))
_CHANGE_DOWN_RATES = tuple(map(Decimal, ("1", "1.2", "1.4", "1.6", "1.8", "1.9", "1.95", "2")))


@dataclass(frozen=True)
class DcaOpeningPosition:
    valuation_date: date
    units: Decimal
    cost: Decimal
    price: Decimal

    def __post_init__(self) -> None:
        for name in ("units", "cost", "price"):
            value = getattr(self, name)
            if not value.is_finite() or value <= 0:
                raise ValueError("期初持仓数量、成本、股价须为正数。")


@dataclass(frozen=True)
class DcaOpeningInput:
    """历史回测可选期初持仓：支持「持有金额 + 涨跌幅%」或「总成本 + 持股数」二选一。"""

    holding_amount: Decimal | None = None
    holding_return_pct: Decimal | None = None
    cost: Decimal | None = None
    units: Decimal | None = None

    def __post_init__(self) -> None:
        has_amount_mode = self.holding_amount is not None or self.holding_return_pct is not None
        has_cost_mode = self.cost is not None or self.units is not None
        if has_amount_mode and has_cost_mode:
            raise ValueError("期初持仓只能二选一：按持有金额与涨跌幅，或按总成本与持股数。")
        if not has_amount_mode and not has_cost_mode:
            raise ValueError("期初持仓参数不完整。")
        if has_amount_mode:
            if self.holding_amount is None or self.holding_return_pct is None:
                raise ValueError("按持有金额模式必须同时提供当前持有金额与涨跌幅。")
            if not self.holding_amount.is_finite() or not 0 < self.holding_amount <= Decimal("1e12"):
                raise ValueError("期初持有金额须为正数且不超过 1e12。")
            if not self.holding_return_pct.is_finite() or not Decimal("-100") < self.holding_return_pct <= Decimal("100000"):
                raise ValueError("期初持仓涨跌幅须大于 -100% 且不超过 100000%。")
        else:
            if self.cost is None or self.units is None:
                raise ValueError("按成本模式必须同时提供持仓总成本与持股数量。")
            if not self.cost.is_finite() or not 0 < self.cost <= Decimal("1e12"):
                raise ValueError("期初持仓总成本须为正数且不超过 1e12。")
            if not self.units.is_finite() or not 0 < self.units <= Decimal("1e12"):
                raise ValueError("期初持股数量须为正数且不超过 1e12。")


def resolve_opening_position(opening_input: DcaOpeningInput, anchor_date: date, anchor_price: Decimal) -> DcaOpeningPosition:
    """将期初持仓输入锚定到历史起点真实收盘价。"""
    if not anchor_price.is_finite() or anchor_price <= 0:
        raise ValueError("历史起点锚定价格无效，无法折算期初持仓。")
    if opening_input.holding_amount is not None and opening_input.holding_return_pct is not None:
        divisor = Decimal(1) + opening_input.holding_return_pct / Decimal(100)
        if divisor <= 0:
            raise ValueError("期初持仓涨跌幅须大于 -100%。")
        cost = (opening_input.holding_amount / divisor).quantize(_CENT, rounding=ROUND_HALF_UP)
        units = (opening_input.holding_amount / anchor_price).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if cost <= 0 or units <= 0:
            raise ValueError("折算后的期初成本或持股数量无效，请检查金额与涨跌幅。")
        return DcaOpeningPosition(anchor_date, units, cost, anchor_price)
    assert opening_input.cost is not None and opening_input.units is not None
    return DcaOpeningPosition(anchor_date, opening_input.units, opening_input.cost, anchor_price)


def _simulate_hold_only(
    opening: DcaOpeningPosition,
    target: Mapping[date, Decimal],
    visible_dates: Sequence[date],
    actions: Sequence[tuple[date, str, Decimal]],
    checkpoint_dates: frozenset[date] | None = None,
    *,
    reinvest_dividends: bool = False,
    risk_free_rate_pct: float = 0.0,
) -> tuple[dict[str, object], dict[date, dict[str, object]]]:
    """同区间仅持有旧仓不续投对照（完整计入拆股、分红与可选红利再投资）。"""
    units = opening.units
    cash = _ZERO
    dividend_income = _ZERO
    action_index = 0
    opening_value = opening.units * opening.price
    opening_profit = opening_value - opening.cost
    opening_return_pct = float(opening_profit / opening.cost * 100) if opening.cost > 0 else None
    initial_underwater = _money(opening_profit) < 0
    recovery_date: date | None = None if initial_underwater else opening.valuation_date
    max_total_loss_amount = max(_ZERO, -opening_profit)
    max_total_loss_pct = max(_ZERO, -opening_profit / opening.cost * 100) if opening.cost > 0 else _ZERO
    checkpoints: dict[date, dict[str, object]] = {}
    final_value = opening_value
    market_value = opening_value
    previous_value = opening_value
    nav = peak_nav = Decimal(1)
    max_drawdown = _ZERO
    risk = DcaRiskTracker(risk_free_rate_pct=risk_free_rate_pct, keep_tail=checkpoint_dates is None)
    for day in visible_dates:
        while action_index < len(actions) and actions[action_index][0] <= day:
            _, kind, value = actions[action_index]
            if kind == "split":
                units *= value
            else:
                income = _money(units * value)
                dividend_income += income
                if reinvest_dividends and income > 0 and target[day] > 0:
                    units += income / target[day]
                else:
                    cash += income
            action_index += 1
        market_value = units * target[day]
        final_value = market_value + cash
        if previous_value > 0:
            nav *= final_value / previous_value
        peak_nav = max(peak_nav, nav)
        dd = (Decimal(1) - nav / peak_nav) * Decimal(100) if peak_nav > 0 else _ZERO
        max_drawdown = max(max_drawdown, dd)
        risk.observe(day, invested=opening.cost, nav=nav)
        previous_value = final_value
        total_profit = final_value - opening.cost
        if total_profit < 0:
            max_total_loss_amount = max(max_total_loss_amount, -total_profit)
            if opening.cost > 0:
                max_total_loss_pct = max(max_total_loss_pct, -total_profit / opening.cost * 100)
        if recovery_date is None and _money(total_profit) >= 0:
            recovery_date = day
        if checkpoint_dates is not None and day in checkpoint_dates:
            checkpoints[day] = {
                "final_value": float(final_value),
                "total_profit": float(total_profit),
                "total_return_pct": float(total_profit / opening.cost * 100) if opening.cost > 0 else None,
                "recovered": recovery_date is not None,
                "recovery_date": recovery_date.isoformat() if recovery_date else None,
                "recovery_days": (recovery_date - opening.valuation_date).days if recovery_date else None,
            }
    total_profit = final_value - opening.cost
    total_return_pct = float(total_profit / opening.cost * 100) if opening.cost > 0 else None
    summary = {
        "opening_date": opening.valuation_date.isoformat(),
        "opening_price": float(opening.price),
        "opening_units": float(opening.units),
        "opening_cost": float(opening.cost),
        "opening_market_value": float(opening_value),
        "opening_profit": float(opening_profit),
        "opening_return_pct": opening_return_pct,
        "final_value": float(final_value),
        "market_value": float(market_value),
        "dividend_income": float(dividend_income),
        "profit": float(total_profit),
        "return_pct": total_return_pct,
        "total_profit": float(total_profit),
        "total_return_pct": total_return_pct,
        "max_drawdown_pct": float(max_drawdown),
        "initial_underwater": initial_underwater,
        "recovered": recovery_date is not None,
        "recovery_date": recovery_date.isoformat() if recovery_date else None,
        "recovery_days": (recovery_date - opening.valuation_date).days if recovery_date else None,
        "max_total_loss_amount": float(max_total_loss_amount),
        "max_total_loss_pct": float(max_total_loss_pct),
        "risk_metrics": risk.snapshot(include_tail=checkpoint_dates is None),
    }
    return summary, checkpoints


def _simulate_lump_sum(
    invest_amount: Decimal,
    invest_date: date,
    target: Mapping[date, Decimal],
    visible_dates: Sequence[date],
    actions: Sequence[tuple[date, str, Decimal]],
    settings: DcaSettings,
    order_rule: BuyOrderRule,
    trading_volumes: Mapping[date, int] | None,
) -> dict[str, object] | None:
    """等额本金首日一次性投入（Lump Sum）对照组。"""
    if invest_amount <= 0 or invest_date not in target:
        return None
    dates = [day for day in visible_dates if day >= invest_date]
    if not dates:
        return None
    price_0 = target[invest_date]
    if settings.investment_mode == "ideal_amount":
        units = invest_amount / price_0
        amount_0, fee_0 = invest_amount, _ZERO
    else:
        volume_0 = trading_volumes.get(invest_date) if trading_volumes is not None else None
        exec_0 = simulate_amount_buy(invest_amount, price_0, price_0, volume_0, order_rule, settings, trading_volumes is not None)
        units = exec_0["units"]
        amount_0, fee_0 = exec_0["amount"], exec_0["fee"]
    cash = invest_amount - amount_0 - fee_0
    dividend_total = _ZERO
    action_index = 0
    while action_index < len(actions) and actions[action_index][0] < invest_date:
        action_index += 1
    nav = peak_nav = Decimal(1)
    max_drawdown = _ZERO
    previous_value = units * price_0 + cash
    if invest_amount > 0:
        nav = previous_value / invest_amount
        peak_nav = nav
    risk = DcaRiskTracker(risk_free_rate_pct=settings.risk_free_rate_pct, keep_tail=True)
    market_value = units * price_0
    final_value = previous_value
    max_loss_pct = _ZERO
    for idx, day in enumerate(dates):
        if idx > 0:
            while action_index < len(actions) and actions[action_index][0] <= day:
                _, kind, value = actions[action_index]
                if kind == "split":
                    units *= value
                else:
                    income = _money(units * value)
                    dividend_total += income
                    if settings.reinvest_dividends and income > 0 and target[day] > 0:
                        units += income / target[day]
                    else:
                        cash += income
                action_index += 1
        market_value = units * target[day]
        final_value = market_value + cash
        if invest_amount > 0 and final_value < invest_amount:
            max_loss_pct = max(max_loss_pct, (invest_amount - final_value) / invest_amount * Decimal(100))
        if idx > 0 and previous_value > 0:
            nav *= final_value / previous_value
        peak_nav = max(peak_nav, nav)
        dd = (Decimal(1) - nav / peak_nav) * Decimal(100) if peak_nav > 0 else _ZERO
        max_drawdown = max(max_drawdown, dd)
        risk.observe(day, invested=invest_amount, nav=nav)
        previous_value = final_value
    profit = final_value - invest_amount
    return {
        "invest_date": invest_date.isoformat(),
        "invest_price": float(price_0),
        "invested_amount": float(invest_amount),
        "units": float(units),
        "market_value": float(market_value),
        "cash_balance": float(cash),
        "dividend_income": float(dividend_total),
        "fees": float(fee_0),
        "final_value": float(final_value),
        "profit": float(profit),
        "return_pct": float(profit / invest_amount * 100) if invest_amount > 0 else None,
        "max_drawdown_pct": float(max_drawdown),
        "max_loss_pct": float(max_loss_pct),
        "risk_metrics": risk.snapshot(include_tail=True),
    }


@dataclass(frozen=True)
class DcaSettings:
    start_date: date
    end_date: date
    base_quantity: int | None = None
    investment_mode: Literal["amount", "ideal_amount", "quantity"] = "amount"
    base_amount: int | None = None
    weekdays: tuple[int, ...] = (3, 5)
    ma_window: int = 250
    danjuan_mode: DanjuanMode = "buy_less"
    fee_rate_bps: float = 0
    minimum_fee: float = 0
    frequency: Literal["weekly", "monthly"] = "weekly"
    month_day: int = 1
    reference_symbol: str = REFERENCE_SYMBOL
    execution_mode: Literal["close", "bounded_close"] = "close"
    slippage_bps: float = 0
    price_limit_bps: float = 200
    volume_participation_pct: float = 100
    reinvest_dividends: bool = False
    risk_free_rate_pct: float = 0.0
    max_total_investment: int | None = None
    take_profit_mode: Literal["none", "target_return", "trailing_stop"] = "none"
    take_profit_pct: float = 20.0
    trailing_drawdown_pct: float = 8.0
    take_profit_sell_ratio_pct: float = 100.0

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError("定投开始日期不能晚于结束日期。")
        if self.investment_mode not in ("amount", "ideal_amount", "quantity"):
            raise ValueError("不支持的定投模式。")
        if self.base_amount is not None and (type(self.base_amount) is not int or not 1 <= self.base_amount <= 1_000_000_000):
            raise ValueError("每期基准金额必须为 1 至 1000000000 的整数。")
        if self.base_quantity is not None and (type(self.base_quantity) is not int or not 1 <= self.base_quantity <= 1_000_000_000):
            raise ValueError("每期基准股数必须为 1 至 1000000000 的整数。")
        if not self.weekdays or any(type(day) is not int or day not in range(1, 8) for day in self.weekdays):
            raise ValueError("至少选择一个买入日，星期取值为 1 至 7。")
        if self.ma_window not in (180, 250, 500):
            raise ValueError("均线周期仅支持 180、250、500 日。")
        if self.danjuan_mode not in ("buy_less", "fixed_minimum"):
            raise ValueError("不支持的蛋卷定投方案。")
        for name, value, maximum in (("综合费率", self.fee_rate_bps, 1000), ("每笔最低费用", self.minimum_fee, 1_000_000)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(f"{name}须为 0 至 {maximum} 的有限数值。")
        object.__setattr__(self, "weekdays", tuple(sorted(set(self.weekdays))))
        if self.frequency not in ("weekly", "monthly"):
            raise ValueError("不支持的买入周期。")
        for value in (self.month_day,):
            if type(value) is not int or not 1 <= value <= 31:
                raise ValueError("每月日期须为 1 至 31，短月按月末执行。")
        reference = self.reference_symbol.strip().upper()
        if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=-]{0,79}", reference):
            raise ValueError("均线参考代码无效。")
        object.__setattr__(self, "reference_symbol", reference)
        if self.execution_mode not in ("close", "bounded_close"):
            raise ValueError("不支持的成交模拟方式。")
        for name, value, maximum in (("滑点", self.slippage_bps, 1000), ("价格上限幅度", self.price_limit_bps, 10000),
                                      ("成交量参与率", self.volume_participation_pct, 100)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(f"{name}须为 0 至 {maximum} 的有限数值。")
        if self.volume_participation_pct == 0:
            raise ValueError("成交量参与率必须大于 0。")
        if isinstance(self.reinvest_dividends, bool) is False:
            raise ValueError("红利再投资开关须为布尔值。")
        if isinstance(self.risk_free_rate_pct, bool) or not isinstance(self.risk_free_rate_pct, (int, float)) or not isfinite(self.risk_free_rate_pct) or not 0 <= self.risk_free_rate_pct <= 20:
            raise ValueError("无风险利率须为 0 至 20 的有限数值（%）。")
        if self.max_total_investment is not None and (type(self.max_total_investment) is not int or not 1 <= self.max_total_investment <= 1_000_000_000):
            raise ValueError("累计定投本金上限须为 1 至 1000000000 的整数。")
        if self.take_profit_mode not in ("none", "target_return", "trailing_stop"):
            raise ValueError("不支持的止盈模式。")
        if isinstance(self.take_profit_pct, bool) or not isinstance(self.take_profit_pct, (int, float)) or not isfinite(self.take_profit_pct) or not 1 <= self.take_profit_pct <= 1000:
            raise ValueError("止盈触发收益率须为 1 至 1000 的有限数值（%）。")
        if isinstance(self.trailing_drawdown_pct, bool) or not isinstance(self.trailing_drawdown_pct, (int, float)) or not isfinite(self.trailing_drawdown_pct) or not 0.5 <= self.trailing_drawdown_pct <= 90:
            raise ValueError("移动止盈回撤阈值须为 0.5 至 90 的有限数值（%）。")
        if isinstance(self.take_profit_sell_ratio_pct, bool) or not isinstance(self.take_profit_sell_ratio_pct, (int, float)) or not isfinite(self.take_profit_sell_ratio_pct) or not 10 <= self.take_profit_sell_ratio_pct <= 100:
            raise ValueError("止盈卖出比例须为 10 至 100 的有限数值（%）。")
        if self.investment_mode == "ideal_amount":
            for name, value in {"fee_rate_bps": 0, "minimum_fee": 0, "slippage_bps": 0,
                                "execution_mode": "close", "price_limit_bps": 200, "volume_participation_pct": 100}.items():
                object.__setattr__(self, name, value)


def build_schedule(trading_dates: Sequence[date], settings: DcaSettings) -> list[date]:
    """休市顺延，同日合并；只扫描实际行情日期，不扩展整个自然日区间。"""
    result: list[date] = []
    boundary = settings.start_date
    frequency, weekdays, month_day = settings.frequency, settings.weekdays, settings.month_day
    for day in sorted(set(trading_dates)):
        if day < settings.start_date or day > settings.end_date:
            continue
        if frequency == "weekly":
            due = boundary + timedelta(days=min((weekday - boundary.isoweekday()) % 7 for weekday in weekdays))
        else:
            due = boundary.replace(day=min(month_day, monthrange(boundary.year, boundary.month)[1]))
            if due < boundary:
                next_month = boundary.replace(day=28) + timedelta(days=4)
                due = next_month.replace(day=min(month_day, monthrange(next_month.year, next_month.month)[1]))
        if day >= due:
            result.append(day)
        if day == settings.end_date:
            break
        boundary = day + timedelta(days=1)
    return result


def alipay_multiplier(previous_prices: Sequence[Decimal], window: int, reference_symbol: str = REFERENCE_SYMBOL) -> Decimal:
    if len(previous_prices) < window:
        raise ValueError(f"{reference_symbol} 买入日前不足 {window} 根复权日线，无法计算完整均线。")
    prices = previous_prices[-window:]
    mean = sum(prices) / Decimal(window)
    price = prices[-1]
    deviation = price / mean - 1
    if deviation >= 0:
        tier = sum(deviation >= threshold for threshold in map(Decimal, ("0.15", "0.50", "1")))
        return Decimal("0.9") - Decimal("0.1") * tier
    decline = -deviation
    tier = sum(decline >= threshold for threshold in map(Decimal, ("0.05", "0.10", "0.20", "0.30", "0.40")))
    recent = prices[-10:]
    amplitude = max(recent) / min(recent) - 1
    base = Decimal("0.6") if amplitude > Decimal("0.05") else Decimal("1.6")
    return base + Decimal("0.1") * tier


def danjuan_quantity(base: Decimal, count: int, price: Decimal, anchor: Decimal,
                     position: Decimal, pending: Decimal, mode: DanjuanMode,
                     opening_value: Decimal = Decimal(0)) -> Decimal:
    """固定起点价值目标；扣除零散计划，不能对同一目标重复安排。"""
    target = opening_value + base * anchor * (count + 1)
    raw = target / price - position - pending
    return min(5 * base, max(base if mode == "fixed_minimum" else _ZERO, raw))


def danjuan_amount(base: Decimal, count: int, market_value: Decimal, mode: DanjuanMode,
                   opening_value: Decimal = _ZERO) -> Decimal:
    if count == 0 and opening_value == 0:
        return base
    raw = opening_value + base * (count + 1) - market_value
    return min(5 * base, max(base if mode == "fixed_minimum" else Decimal(1), raw)).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def alipay_change_multiplier(deviation: Decimal) -> Decimal:
    """按支付宝详情页的成本涨跌幅档位模拟；阈值恰好命中时进入更远档。

    截图及端点约定见 doc/K线智能定投收益对比.md；不以当日涨跌幅代替成本收益率。
    """
    tier = bisect_right(_CHANGE_THRESHOLDS, abs(deviation))
    return (_CHANGE_UP_RATES if deviation >= 0 else _CHANGE_DOWN_RATES)[tier]


def _prices(rows: PriceRows, end: date, label: str = "复权收盘价") -> dict[date, Decimal]:
    result: dict[date, Decimal] = {}
    for day, value in rows:
        if day > end:
            continue
        try:
            price = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"{day} 缺少有效{label}。") from exc
        if not price.is_finite() or price <= 0:
            raise ValueError(f"{day} 缺少有效{label}。")
        if day in result:
            raise ValueError(f"{day} 存在重复日线。")
        result[day] = price
    return dict(sorted(result.items()))


def _unavailable(key: str, reason: str) -> dict[str, object]:
    return {"strategy": key, "status": "unavailable", "reason": reason,
            "invested_amount": None, "final_value": None, "profit": None,
            "return_pct": None, "xirr_pct": None, "xirr_reason": reason,
            "contribution_count": 0, "first_contribution_date": None, "last_contribution_date": None,
            "market_value": None, "cash_balance": None, "purchase_amount": None, "fees": None,
            "dividend_income": None, "buy_count": 0, "skip_count": 0,
            "position_pct": None, "unit_nav": None, "max_drawdown_pct": None,
            "planned_units": None, "filled_units": None, "pending_units": None, "unfilled_units": None,
            "base_contributions": None, "supplemental_contributions": None, "budget_cash": None,
            "execution_reasons": {}, "units": None, "excess_profit": None, "excess_return_pp": None,
            "net_contribution_vs_fixed": None, "account_metrics": None, "exit_analysis": None,
            "performance_summary": None, "risk_metrics": None, "recovery_summary": None,
            "take_profit_count": 0, "harvested_cash": 0.0, "realized_profit": 0.0}


def compare_dca(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings, *,
                order_rule: BuyOrderRule, corporate_actions: CorporateActions = (),
                trading_volumes: Mapping[date, int] | None = None, include_curves: bool = False,
                opening_input: DcaOpeningInput | None = None) -> dict[str, object]:
    """纯计算入口，按策略返回失败原因；不以截短区间隐藏预热不足。"""
    return _calculate_dca(target_rows, reference_rows, settings, DCA_STRATEGIES, order_rule=order_rule,
                          corporate_actions=corporate_actions, trading_volumes=trading_volumes,
                          detail_strategies=(), include_curves=include_curves, opening_input=opening_input)


def calculate_dca_details(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings,
                          strategy: DcaStrategy, *, order_rule: BuyOrderRule,
                          corporate_actions: CorporateActions = (), trading_volumes: Mapping[date, int] | None = None,
                          opening_input: DcaOpeningInput | None = None) -> dict[str, object]:
    """与汇总共用扣款及估值逻辑，只在请求明细时保留逐笔和逐日记录。"""
    if strategy not in DCA_STRATEGIES:
        raise ValueError("不支持的定投策略。")
    keys = (strategy,) if strategy == "fixed" else (strategy, "fixed")
    payload = _calculate_dca(target_rows, reference_rows, settings, keys, order_rule=order_rule,
                             corporate_actions=corporate_actions, trading_volumes=trading_volumes, detail_strategies=(strategy,),
                             opening_input=opening_input)
    result = payload.pop("strategies")[0]
    payload.update(result=result, transactions=result.pop("transactions", []), equity_curve=result.pop("equity_curve", []),
                   take_profit_events=result.pop("take_profit_events", []))
    payload["account_history"] = result.pop("account_history", {"monthly_contributions": [], "loss_periods": [], "exit_windows": []})
    return payload


def resolve_base_quantity(settings: DcaSettings, rule: BuyOrderRule) -> int:
    if settings.investment_mode != "quantity":
        return rule.minimum_quantity
    quantity = settings.base_quantity if settings.base_quantity is not None else rule.minimum_quantity
    if (quantity < rule.minimum_quantity or (quantity - rule.minimum_quantity) % rule.quantity_step
            or rule.maximum_quantity is not None and quantity > rule.maximum_quantity):
        raise ValueError(f"基准股数须至少 {rule.minimum_quantity} 股（份），按 {rule.quantity_step} 股递增，且不超过单笔上限。")
    return quantity


@dataclass(frozen=True)
class DcaExecutionPlan:
    settings: DcaSettings
    schedule: tuple[date, ...]
    actions: tuple[tuple[date, str, Decimal], ...]
    quantity_reference: dict[str, object]
    anchor: Decimal

    @property
    def account_key(self):
        return (self.settings.investment_mode, self.settings.base_amount, self.settings.base_quantity,
                self.settings.reinvest_dividends, self.settings.risk_free_rate_pct, self.settings.max_total_investment,
                self.settings.take_profit_mode, self.settings.take_profit_pct,
                self.settings.trailing_drawdown_pct, self.settings.take_profit_sell_ratio_pct,
                self.anchor, self.schedule, self.actions)


def _execution_plan(target, visible_dates, settings, order_rule, corporate_actions, schedule_builder, *,
                    target_dates=None, parsed_actions=None):
    settings = replace(settings, base_quantity=resolve_base_quantity(settings, order_rule))
    if parsed_actions is not None:
        actions = [row for row in parsed_actions if settings.start_date <= row[0] <= settings.end_date]
    else:
        actions = []
        for day, kind, raw_value in corporate_actions:
            if not settings.start_date <= day <= settings.end_date:
                continue
            value = Decimal(str(raw_value))
            if kind not in ("split", "dividend") or not value.is_finite() or value <= 0:
                raise ValueError(f"{day} 公司行动数据无效。")
            actions.append((day, kind, value))
        actions.sort(key=lambda row: (row[0], row[1] != "split"))
    schedule = schedule_builder(visible_dates, settings)
    first = schedule[0] if schedule else visible_dates[0]
    all_dates = target_dates if target_dates is not None else list(target)
    prev_idx = bisect_left(all_dates, first)
    has_preceding = prev_idx > 0
    price_date = all_dates[prev_idx - 1] if has_preceding else visible_dates[0]
    anchor = target[price_date]
    # 校准日不参与买入；四个算法使用相同日程，避免初始目标偷看当日价格。
    calibration_only = not has_preceding and (settings.investment_mode == "quantity" or settings.base_amount is None)
    if calibration_only:
        schedule = [day for day in schedule if day > price_date]
    amount, fee = _order_cost(settings.base_quantity, anchor, settings)
    minimum_amount, minimum_fee = _order_cost(order_rule.minimum_quantity, anchor, settings)
    suggested = max(1, int((minimum_amount + minimum_fee).to_integral_value(rounding=ROUND_CEILING)))
    if settings.investment_mode != "quantity":
        settings = replace(settings, base_amount=settings.base_amount or suggested)
    reference = {"price_date": price_date.isoformat(), "price": float(anchor),
                 "base_quantity": settings.base_quantity, "estimated_amount": float(amount),
                 "estimated_fee": float(fee), "suggested_amount": suggested, "calibration_only": calibration_only}
    return DcaExecutionPlan(settings, tuple(schedule), tuple(actions), reference, anchor)


class DcaCheckpointEvaluator:
    """一次研究共用行情、计划日和历史均线；账户仍由同一个引擎逐起点独立计算。

    缓存只在本次研究内有效，成交缓存有界。每日估值计算路径风险，
    仅在到期检查点输出摘要；交易决策始终取真实的上一交易日价格。
    """

    def __init__(self, target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings, *,
                 order_rule: BuyOrderRule, corporate_actions: CorporateActions = (),
                 trading_volumes: Mapping[date, int] | None = None, cancelled=None,
                 opening_input: DcaOpeningInput | None = None):
        self.settings, self.rule = settings, order_rule
        self.target_rows, self.reference_rows = target_rows, reference_rows
        self.actions, self.volumes = corporate_actions, trading_volumes
        self.cancelled = cancelled
        self.opening_input = opening_input
        self.target = _prices(target_rows, settings.end_date, "成交收盘价")
        self.dates = list(self.target)
        self.prices_dec = [self.target[day] for day in self.dates]
        self.prices_flt = [float(price) for price in self.prices_dec]
        self.ordinals = [day.toordinal() for day in self.dates]
        self.iso_dates = [day.isoformat() for day in self.dates]
        self.iso_map = dict(zip(self.dates, self.iso_dates))
        self.previous = {day: (self.dates[index - 1], self.prices_dec[index - 1]) if index else (None, None)
                         for index, day in enumerate(self.dates)}
        parsed_actions = []
        actions_valid = True
        for day, kind, raw_value in corporate_actions:
            try:
                value = Decimal(str(raw_value))
            except InvalidOperation:
                actions_valid = False
                break
            if kind not in ("split", "dividend") or not value.is_finite() or value <= 0:
                actions_valid = False
                break
            parsed_actions.append((day, kind, value))
        if actions_valid:
            parsed_actions.sort(key=lambda row: (row[0], row[1] != "split"))
            self.parsed_actions: tuple[tuple[date, str, Decimal], ...] | None = tuple(parsed_actions)
        else:
            self.parsed_actions = None
        self.schedules = build_schedule(self.dates, settings)
        self.references = {}
        self.multipliers = {}
        quote = lru_cache(maxsize=32768)(lambda close, previous, volume:
            _buy_quote(close, previous, volume, order_rule, settings, trading_volumes is not None))
        self.buy = lru_cache(maxsize=32768)(lambda quantity, close, previous, volume:
            _execute_buy(quantity, quote(close, previous, volume), order_rule, settings))
        self.buy_amount = lru_cache(maxsize=32768)(lambda budget, close, previous, volume:
            _execute_amount_buy(budget, quote(close, previous, volume), order_rule, settings))

    def schedule(self, visible_dates, settings):
        first = visible_dates[0]
        return build_schedule([first], settings) + self.schedules[bisect_right(self.schedules, first):]

    def reference(self, schedule):
        end = schedule[-1] if schedule else None
        if end not in self.references:
            try:
                values = _prices([row for row in self.reference_rows if end and row[0] < end], self.settings.end_date)
                self.references[end] = (list(values), list(values.values()), None)
            except ValueError as exc:
                self.references[end] = ([], [], str(exc))
        return self.references[end]

    def multiplier(self, day, reference_dates, reference_prices):
        if day not in self.multipliers:
            end = bisect_left(reference_dates, day)
            prior = reference_prices[max(0, end - self.settings.ma_window):end]
            try:
                self.multipliers[day] = alipay_multiplier(prior, self.settings.ma_window, self.settings.reference_symbol)
            except ValueError as exc:
                self.multipliers[day] = str(exc)
        value = self.multipliers[day]
        if isinstance(value, str):
            raise ValueError(value)
        return value

    def calculate(self, start_date: date, checkpoint_dates: frozenset[date]) -> dict[str, object]:
        return _calculate_dca(self.target_rows, self.reference_rows, replace(self.settings, start_date=start_date),
            DCA_STRATEGIES, order_rule=self.rule, corporate_actions=self.actions, trading_volumes=self.volumes,
            detail_strategies=(), include_curves=True, calculate_annualized=False,
            opening_input=self.opening_input, checkpoint_dates=checkpoint_dates, checkpoint_market=self)

    def execution_plan(self, start_date: date) -> DcaExecutionPlan:
        visible = self.dates[bisect_left(self.dates, start_date):]
        if not visible:
            raise ValueError("选中区间没有可用于定投的日线。")
        return _execution_plan(self.target, visible, replace(self.settings, start_date=start_date),
            self.rule, self.actions, self.schedule, target_dates=self.dates, parsed_actions=self.parsed_actions)


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _order_cost(quantity: int, price: Decimal, settings: DcaSettings) -> tuple[Decimal, Decimal]:
    if not quantity:
        return _ZERO, _ZERO
    turnover = _money(price * quantity)
    fee = (_money(max(Decimal(str(settings.minimum_fee)), turnover * Decimal(str(settings.fee_rate_bps)) / 10000))
           if settings.minimum_fee or settings.fee_rate_bps else _ZERO)
    return turnover, fee


def affordable_order(cash: Decimal, price: Decimal, rule: BuyOrderRule, settings: DcaSettings) -> tuple[int, Decimal, Decimal]:
    """在含费预算内二分整手数量；单笔上限留给成交阶段，保留未成交诊断。"""
    # 成交额按分结算；行情浮点尾差不应让恰好够一手的预算被提前排除。
    # 半分边界只用于放宽搜索上限，最终仍按实际成交额和费用校验。
    upper = int((cash + Decimal("0.005")) / price)
    if upper < rule.minimum_quantity:
        return 0, Decimal(0), Decimal(0)
    candidate = rule.minimum_quantity + (upper - rule.minimum_quantity) // rule.quantity_step * rule.quantity_step
    turnover, fee = _order_cost(candidate, price, settings)
    if turnover + fee <= cash:
        # 常见的零费率委托直接命中数量上界，保留按分结算校验以覆盖半分边界。
        return candidate, turnover, fee
    lo, hi, quantity = 0, (upper - rule.minimum_quantity) // rule.quantity_step, 0
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = rule.minimum_quantity + mid * rule.quantity_step
        turnover, fee = _order_cost(candidate, price, settings)
        if turnover + fee <= cash:
            quantity, lo = candidate, mid + 1
        else:
            hi = mid - 1
    turnover, fee = _order_cost(quantity, price, settings)
    return quantity, turnover, fee


def round_buy_quantity(quantity: Decimal, rule: BuyOrderRule) -> int:
    if quantity < rule.minimum_quantity:
        return 0
    return rule.minimum_quantity + int((quantity - rule.minimum_quantity) // rule.quantity_step) * rule.quantity_step


@dataclass(frozen=True)
class _BuyQuote:
    price: Decimal
    cap: Decimal | None
    permitted: int | None
    blocked: str | None


def _buy_quote(close, previous_price, volume, rule, settings, require_volume=False):
    price = close * (1 + Decimal(str(settings.slippage_bps)) / 10000)
    cap = previous_price * (1 + Decimal(str(settings.price_limit_bps)) / 10000) if previous_price else None
    blocked, permitted = None, None
    if settings.execution_mode == "bounded_close" and cap is None:
        blocked = "missing_reference"
    elif volume is not None and volume <= 0:
        blocked = "no_volume"
    elif volume is None and (require_volume or settings.execution_mode == "bounded_close"):
        blocked = "missing_volume"
    elif settings.execution_mode == "bounded_close" and price > cap:
        blocked = "price_limit"
    if volume is not None:
        permitted = round_buy_quantity(Decimal(volume) * Decimal(str(settings.volume_participation_pct)) / 100, rule)
    return _BuyQuote(price, cap, permitted, blocked)


_EXECUTION_REASONS = {
    "missing_reference": "缺少前一交易日价格，无法确定委托上限。",
    "no_volume": "当日无成交量，本期委托不成交，不自动追单。",
    "missing_volume": "缺少成交量，无法确认实际成交；请补齐行情。",
    "price_limit": "收盘价加滑点超过预定买入上限，本期不成交。",
    "quantity_remainder": "累计计划数量不足最小买入单位，零散数量结转。",
    "order_limit": "单笔数量上限限制，超出部分不自动追单。",
    "volume_limit": "成交量参与率限制，未成交部分不自动追单。",
}
_AMOUNT_EXECUTION_REASONS = {k: v.replace("不自动追单", "预算保留至下次计划") for k, v in _EXECUTION_REASONS.items()}


def _execute_buy(requested, quote, rule, settings):
    quantity, code = requested, quote.blocked
    if not requested:
        quantity, code = 0, code or "quantity_remainder"
    elif code:
        quantity = 0
    else:
        if rule.maximum_quantity is not None and quantity > rule.maximum_quantity:
            quantity, code = round_buy_quantity(Decimal(rule.maximum_quantity), rule), "order_limit"
        if quote.permitted is not None and quantity > quote.permitted:
            quantity, code = quote.permitted, "volume_limit"
    amount, fee = _order_cost(quantity, quote.price, settings)
    return {"units": quantity, "amount": amount, "fee": fee,
            "execution_price": float(quote.price) if quantity else None, "requested_units": requested,
            "price_limit": float(quote.cap) if quote.cap and settings.execution_mode == "bounded_close" else None,
            "reason": _EXECUTION_REASONS.get(code), "reason_code": code, "partial_fill": 0 < quantity < requested}


def simulate_buy(quantity: int, close: Decimal, previous_price: Decimal | None,
                 volume: int | None, rule: BuyOrderRule, settings: DcaSettings, require_volume=False) -> dict[str, object]:
    """数量在委托前已确定；费用足额另计，不削减买入数量。"""
    return _execute_buy(quantity, _buy_quote(close, previous_price, volume, rule, settings, require_volume), rule, settings)


def simulate_amount_buy(budget, close, previous_price, volume, rule, settings, require_volume=False):
    return _execute_amount_buy(budget, _buy_quote(close, previous_price, volume, rule, settings, require_volume), rule, settings)


def _execute_amount_buy(budget, quote, rule, settings):
    if settings.execution_mode == "close" and not quote.blocked:
        requested, amount, fee = affordable_order(budget, quote.price, rule, settings)
        if requested > 0 and (rule.maximum_quantity is None or requested <= rule.maximum_quantity) and (
                quote.permitted is None or requested <= quote.permitted):
            return {"units": requested, "amount": amount, "fee": fee,
                    "execution_price": float(quote.price), "requested_units": requested,
                    "price_limit": None, "reason": None, "reason_code": None, "partial_fill": False}
    else:
        sizing_price = quote.cap if settings.execution_mode == "bounded_close" else quote.price
        requested = affordable_order(budget, sizing_price, rule, settings)[0] if sizing_price else 0
    execution = _execute_buy(requested, quote, rule, settings)
    if not requested and not quote.blocked:
        execution.update(reason_code="budget_remainder", reason="累计预算不足最小含费买入金额，预算结转至下期。")
    elif execution["reason_code"]:
        execution["reason"] = _AMOUNT_EXECUTION_REASONS.get(execution["reason_code"], execution["reason"])
    return execution


def _execute_ideal_buy(budget: Decimal, price: Decimal) -> dict[str, object]:
    """理想金额全额成交；保留 Decimal 小数份额，不经过交易单位或费用约束。"""
    quantity = budget / price
    return {"units": quantity, "requested_units": quantity, "amount": budget, "fee": _ZERO,
            "execution_price": float(price) if budget else None, "price_limit": None,
            "reason": None if budget else "本期算法未安排投入。",
            "reason_code": None if budget else "zero_amount", "partial_fill": False}


def _calculate_dca(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings,
                   strategies: tuple[DcaStrategy, ...], *, order_rule: BuyOrderRule,
                   corporate_actions: CorporateActions, trading_volumes: Mapping[date, int] | None,
                   detail_strategies: tuple[DcaStrategy, ...], include_curves: bool = False,
                   opening: DcaOpeningPosition | None = None,
                   opening_input: DcaOpeningInput | None = None,
                   calculate_annualized: bool = True,
                   checkpoint_dates: frozenset[date] | None = None,
                   checkpoint_market: DcaCheckpointEvaluator | None = None) -> dict[str, object]:
    parameters = {**asdict(settings), "start_date": settings.start_date.isoformat(),
                  "end_date": settings.end_date.isoformat(), "weekdays": list(settings.weekdays)}
    payload = {"parameters": parameters, "reference_symbol": settings.reference_symbol,
               "reference_rule": "historical" if settings.reference_symbol == REFERENCE_SYMBOL else "custom",
               "price_basis": "unadjusted_close", "valuation_date": None, "data_start_date": None,
               "order_rule": order_rule.as_dict(), "quantity_reference": None, "curves": []}
    try:
        if checkpoint_market is not None:
            target = checkpoint_market.target
            start_index = bisect_left(checkpoint_market.dates, settings.start_date)
            visible_dates = checkpoint_market.dates[start_index:]
            visible_prices_dec = checkpoint_market.prices_dec[start_index:]
            visible_prices_flt = checkpoint_market.prices_flt[start_index:]
            visible_ordinals = checkpoint_market.ordinals[start_index:]
            visible_iso = checkpoint_market.iso_dates[start_index:]
            before_day = checkpoint_market.dates[start_index - 1] if start_index > 0 else None
            before_price = checkpoint_market.prices_dec[start_index - 1] if start_index > 0 else None
            all_dates_for_plan = checkpoint_market.dates
            parsed_actions_for_plan = checkpoint_market.parsed_actions
        else:
            before = sorted((row for row in target_rows if row[0] < settings.start_date), key=lambda row: row[0])
            target = _prices([*before[-1:], *(row for row in target_rows if row[0] >= settings.start_date)],
                             settings.end_date, "成交收盘价")
            all_dates_for_plan = list(target)
            start_index = bisect_left(all_dates_for_plan, settings.start_date)
            visible_dates = all_dates_for_plan[start_index:]
            visible_prices_dec = [target[day] for day in visible_dates]
            visible_prices_flt = [float(price) for price in visible_prices_dec]
            visible_ordinals = [day.toordinal() for day in visible_dates]
            visible_iso = [day.isoformat() for day in visible_dates]
            before_day = before[-1][0] if before else None
            before_price = target[before_day] if before_day else None
            parsed_actions_for_plan = None
        if not visible_dates:
            raise ValueError("选中区间没有可用于定投的日线。")
        plan = _execution_plan(target, visible_dates, settings, order_rule, corporate_actions,
                               checkpoint_market.schedule if checkpoint_market else build_schedule,
                               target_dates=all_dates_for_plan, parsed_actions=parsed_actions_for_plan)
    except (ValueError, InvalidOperation) as exc:
        payload["strategies"] = [_unavailable(key, str(exc)) for key in strategies]
        return payload
    settings = plan.settings
    parameters["base_quantity"] = settings.base_quantity
    parameters["base_amount"] = settings.base_amount
    amount_mode = settings.investment_mode != "quantity"
    actions = plan.actions
    dividend_dates = {day for day, kind, _ in actions if kind == "dividend"}
    valuation_date = visible_dates[-1]
    valuation_ord = visible_ordinals[-1]
    payload.update(valuation_date=visible_iso[-1], data_start_date=visible_iso[0],
                   quantity_reference=plan.quantity_reference)
    if checkpoint_market is not None:
        reference_dates, reference_prices, reference_error = checkpoint_market.reference(plan.schedule)
    else:
        try:
            reference = _prices([row for row in reference_rows if plan.schedule and row[0] < plan.schedule[-1]], settings.end_date)
            reference_dates, reference_prices, reference_error = list(reference), list(reference.values()), None
        except ValueError as exc:
            reference_dates, reference_prices, reference_error = [], [], str(exc)
    # 风险和回本经历必须观察每个交易日；只有交易决策与结果输出按事件/检查点处理。
    if opening is None and opening_input is not None:
        anchor_day = date.fromisoformat(str(plan.quantity_reference["price_date"]))
        opening = resolve_opening_position(opening_input, anchor_day, plan.anchor)
    opening_value = opening.units * opening.price if opening else _ZERO
    opening_profit = opening_value - opening.cost if opening else _ZERO
    opening_profit_f = float(opening_profit)
    opening_val_ord = opening.valuation_date.toordinal() if opening else 0
    hold_only_summary, hold_only_checkpoints = (
        _simulate_hold_only(
            opening, target, visible_dates, actions, checkpoint_dates if checkpoint_market else None,
            reinvest_dividends=settings.reinvest_dividends, risk_free_rate_pct=settings.risk_free_rate_pct,
        )
        if opening else (None, {})
    )
    if opening:
        payload["opening_position"] = {
            "valuation_date": opening.valuation_date.isoformat(), "units": float(opening.units),
            "cost": float(opening.cost), "price": float(opening.price),
            "market_value": float(opening_value), "profit": float(opening_profit),
            "return_pct": float(opening_profit / opening.cost * 100) if opening.cost > 0 else None,
        }
        payload["hold_only_benchmark"] = hold_only_summary
    else:
        payload["hold_only_benchmark"] = None

    _INF_ORD = 10_000_000
    n_days = len(visible_dates)
    schedule_ords = [day.toordinal() for day in plan.schedule]
    schedule_len = len(schedule_ords)
    action_ords = [row[0].toordinal() for row in actions]
    action_len = len(action_ords)
    if checkpoint_market is not None:
        cp_ords = sorted(day.toordinal() for day in checkpoint_dates)
        cp_len = len(cp_ords)
    else:
        cp_ords = []
        cp_len = 0
    cancelled_is_set = checkpoint_market.cancelled.is_set if (checkpoint_market is not None and checkpoint_market.cancelled is not None) else None
    is_rolling = checkpoint_market is not None
    take_profit_enabled = settings.take_profit_mode != "none"
    has_opening = opening is not None
    first_visible_ord = visible_ordinals[0]
    tp_pct_dec = Decimal(str(settings.take_profit_pct)) if take_profit_enabled else _ZERO
    tp_dd_dec = Decimal(str(settings.trailing_drawdown_pct)) if take_profit_enabled else _ZERO
    tp_sell_ratio_dec = Decimal(str(settings.take_profit_sell_ratio_pct)) / Decimal(100) if take_profit_enabled else _ZERO
    max_total_inv_dec = Decimal(settings.max_total_investment) if settings.max_total_investment is not None else None

    results = []
    for key in strategies:
        include_details = key in detail_strategies
        fast_mode = is_rolling and (not take_profit_enabled) and (not include_details)
        base = Decimal(settings.base_amount if amount_mode else settings.base_quantity)
        units = opening.units if opening else _ZERO
        cycle_cost = opening.cost if opening else _ZERO
        invested = previous_value = opening_value
        units_f = float(units)
        cash_f = 0.0
        invested_f = prev_val_f = float(opening_value)
        total_cost_basis_f = invested_f - opening_profit_f
        cash = purchase_total = fees_total = dividend_total = pending = planned_total = _ZERO
        budget_cash = base_contributions = supplemental_contributions = _ZERO
        harvested_cash = realized_profit_total = _ZERO
        take_profit_count = 0
        take_profit_events: list[dict[str, object]] = []
        trailing_armed = False
        trailing_peak_price = _ZERO
        filled_total = unfilled_total = 0
        contributions = [(opening.valuation_date, float(opening_value))] if opening else []
        transactions, equity_curve, comparison_curve, reasons = [], [], [], {}
        buy_count = skip_count = plan_count = action_index = 0
        nav_f = peak_nav_f = 1.0
        max_dd_f = 0.0
        metrics = AccountMetrics(keep_details=include_details, opening_date=opening.valuation_date if opening else None,
                                 opening_value=opening_value)
        exits = DcaExitTracker(fee_rate_bps=settings.fee_rate_bps, minimum_fee=settings.minimum_fee,
            slippage_bps=settings.slippage_bps, keep_details=include_details) if not is_rolling else None
        performance = DcaPerformanceTracker()
        risk = DcaRiskTracker(risk_free_rate_pct=settings.risk_free_rate_pct, keep_tail=not is_rolling)
        metrics_observe = metrics.observe
        perf_observe_fast = performance.observe_fast
        risk_observe_fast = risk.observe_fast
        total_initial_underwater = bool(opening and _money(opening_profit) < 0)
        total_recovery_date: date | None = None if total_initial_underwater else (opening.valuation_date if opening else None)
        max_total_loss_amount_f = max(0.0, -opening_profit_f) if opening else 0.0
        max_total_loss_pct_f = max(0.0, -opening_profit_f / float(opening.cost) * 100.0) if opening and opening.cost > 0 else 0.0

        schedule_idx = 0
        while schedule_idx < schedule_len and schedule_ords[schedule_idx] < first_visible_ord:
            schedule_idx += 1
        next_schedule_ord = schedule_ords[schedule_idx] if schedule_idx < schedule_len else _INF_ORD
        next_action_ord = action_ords[0] if action_len else _INF_ORD
        cp_idx = 0
        while cp_idx < cp_len and cp_ords[cp_idx] < first_visible_ord:
            cp_idx += 1
        next_cp_ord = cp_ords[cp_idx] if cp_idx < cp_len else _INF_ORD
        next_event_ord = min(next_action_ord, next_schedule_ord, next_cp_ord)
        market_value = opening_value
        value = opening_value
        try:
            for event_index in range(n_days):
                if is_rolling and (event_index & 63) == 0 and cancelled_is_set is not None and cancelled_is_set():
                    raise CancelledError()
                day_ord = visible_ordinals[event_index]
                if fast_mode and day_ord < next_event_ord:
                    if invested_f > 0.0:
                        day = visible_dates[event_index]
                        val_f = units_f * visible_prices_flt[event_index] + cash_f
                        if prev_val_f > 0.0:
                            nav_f *= val_f / prev_val_f
                        if nav_f >= peak_nav_f:
                            peak_nav_f = nav_f
                        else:
                            dd_f = -(nav_f / peak_nav_f - 1.0) * 100.0
                            if dd_f > max_dd_f:
                                max_dd_f = dd_f
                        metrics_observe(day, invested_f, val_f, day_ord=day_ord)
                        perf_observe_fast(day, invested_f, val_f, nav_f)
                        risk_observe_fast(day, day_ord, nav_f)
                        if has_opening:
                            total_profit_f = val_f - total_cost_basis_f
                            if total_profit_f < 0.0:
                                loss_amt_f = -total_profit_f
                                if loss_amt_f > max_total_loss_amount_f:
                                    max_total_loss_amount_f = loss_amt_f
                                if total_cost_basis_f > 0.0:
                                    loss_pct_f = loss_amt_f / total_cost_basis_f * 100.0
                                    if loss_pct_f > max_total_loss_pct_f:
                                        max_total_loss_pct_f = loss_pct_f
                            if total_recovery_date is None:
                                if total_profit_f > 0.0050001:
                                    total_recovery_date = day
                                elif total_profit_f >= -0.0050001:
                                    exact_tp = units * visible_prices_dec[event_index] + cash - (invested - opening_profit)
                                    if _money(exact_tp) >= 0:
                                        total_recovery_date = day
                        prev_val_f = val_f
                    continue

                day = visible_dates[event_index]
                price_dec = visible_prices_dec[event_index]
                price_f = visible_prices_flt[event_index]
                is_action = day_ord >= next_action_ord
                is_schedule = day_ord == next_schedule_ord
                is_checkpoint = day_ord == next_cp_ord
                if is_action or is_schedule:
                    if event_index > 0:
                        previous_day = visible_dates[event_index - 1]
                        previous_price = visible_prices_dec[event_index - 1]
                    else:
                        previous_day = before_day
                        previous_price = before_price
                amount = fee = deposit = dividend = _ZERO
                if is_action:
                    while action_index < action_len and action_ords[action_index] <= day_ord:
                        _, kind, act_value = actions[action_index]
                        if kind == "split":
                            units *= act_value
                            if previous_price is not None:
                                previous_price /= act_value
                            if trailing_peak_price > 0:
                                trailing_peak_price /= act_value
                        else:
                            income = _money(units * act_value)
                            cash += income
                            dividend += income
                            dividend_total += income
                            if settings.reinvest_dividends and income > 0 and price_dec > 0:
                                if settings.investment_mode == "ideal_amount":
                                    drip_units = income / price_dec
                                    units += drip_units
                                    cash -= income
                                    purchase_total += income
                                    cycle_cost += income
                                else:
                                    drip_vol = trading_volumes.get(day) if trading_volumes is not None else None
                                    drip_exec = simulate_amount_buy(income, price_dec, previous_price, drip_vol, order_rule, settings, trading_volumes is not None)
                                    drip_qty, drip_amt, drip_fee = drip_exec["units"], drip_exec["amount"], drip_exec["fee"]
                                    units += drip_qty
                                    cash -= drip_amt + drip_fee
                                    purchase_total += drip_amt
                                    fees_total += drip_fee
                                    cycle_cost += drip_amt + drip_fee
                                    if amount_mode:
                                        budget_cash += income - drip_amt - drip_fee
                        action_index += 1
                    next_action_ord = action_ords[action_index] if action_index < action_len else _INF_ORD
                    units_f = float(units)
                    cash_f = float(cash)
                before_deposit_val_f = units_f * price_f + cash_f
                previous_nav_f = nav_f
                if prev_val_f > 0.0:
                    nav_f *= before_deposit_val_f / prev_val_f
                if is_schedule:
                    schedule_idx += 1
                    next_schedule_ord = schedule_ords[schedule_idx] if schedule_idx < schedule_len else _INF_ORD
                    prior_pending = pending
                    prior_budget = budget_cash
                    decision = ({"pricing_date": previous_day.isoformat() if previous_day else None,
                                 "reference_price": float(previous_price) if previous_price is not None else None}
                                if include_details else None)
                    if key == "fixed":
                        planned = base
                        if decision is not None:
                            decision["multiplier"] = 1.0
                    elif key == "alipay":
                        if reference_error:
                            raise ValueError(reference_error)
                        if is_rolling:
                            multiplier = checkpoint_market.multiplier(day, reference_dates, reference_prices)
                        else:
                            end = bisect_left(reference_dates, day)
                            prior = reference_prices[max(0, end - settings.ma_window):end]
                            multiplier = alipay_multiplier(prior, settings.ma_window, settings.reference_symbol)
                            if decision is not None:
                                mean = sum(prior) / settings.ma_window
                                decision.update(pricing_date=reference_dates[end - 1].isoformat(), reference_price=float(prior[-1]),
                                    ma_value=float(mean), deviation_pct=float((prior[-1] / mean - 1) * 100),
                                    amplitude_pct=float((max(prior[-10:]) / min(prior[-10:]) - 1) * 100), multiplier=float(multiplier))
                        planned = base * multiplier
                    elif key == "alipay_change":
                        cost = cycle_cost
                        deviation = units * previous_price / cost - 1 if units and cost and previous_price else _ZERO
                        multiplier = alipay_change_multiplier(deviation)
                        planned = base * multiplier
                        if decision is not None:
                            decision.update(average_cost=float(cost / units) if units else None,
                                prior_invested_amount=float(cost), prior_units=float(units),
                                deviation_pct=float(deviation * 100) if units else None, multiplier=float(multiplier))
                    else:
                        if previous_price is None and not amount_mode:
                            raise ValueError("缺少起点前价格，无法计算价值平均股数。")
                        position_value = units * previous_price if previous_price else _ZERO
                        if amount_mode:
                            planned = danjuan_amount(base, plan_count, position_value + budget_cash, settings.danjuan_mode, opening_value)
                            if decision is not None:
                                target_value = opening_value + base * (plan_count + 1)
                                decision.update(target_value=float(target_value), position_value=float(position_value),
                                    pending_budget=float(budget_cash), raw_amount=float(target_value - position_value - budget_cash),
                                    lower_amount=float(base if settings.danjuan_mode == "fixed_minimum" else 1), upper_amount=float(5 * base))
                        else:
                            planned = danjuan_quantity(base, plan_count, previous_price, plan.anchor, units, pending,
                                                       settings.danjuan_mode, opening_value)
                            if decision is not None:
                                target_value = opening_value + base * plan.anchor * (plan_count + 1)
                                decision.update(anchor_price=float(plan.anchor), target_value=float(target_value),
                                    position_value=float(position_value), pending_units=float(pending),
                                    raw_units=float(target_value / previous_price - units - pending),
                                    lower_units=float(base if settings.danjuan_mode == "fixed_minimum" else _ZERO), upper_units=float(5 * base))
                    pause = key == "alipay_change" and day in dividend_dates
                    if pause:
                        planned = _ZERO
                    remaining_cap = (max_total_inv_dec - (invested - opening_value)
                                     if max_total_inv_dec is not None else None)
                    cap_hit = remaining_cap is not None and remaining_cap <= _ZERO
                    if cap_hit:
                        planned = _ZERO
                    volume = trading_volumes.get(day) if trading_volumes is not None else None
                    if amount_mode:
                        if key not in ("fixed", "danjuan"):
                            planned = _money(planned)
                        if remaining_cap is not None and not cap_hit:
                            planned = min(planned, _money(remaining_cap))
                        deposit = planned
                        budget_cash += deposit
                        cash += deposit
                        available = _ZERO if (pause or cap_hit) else budget_cash
                        execution = (_execute_ideal_buy(available, price_dec) if settings.investment_mode == "ideal_amount"
                                     else checkpoint_market.buy_amount(available, price_dec, previous_price, volume) if is_rolling
                                     else simulate_amount_buy(available, price_dec, previous_price, volume, order_rule, settings, trading_volumes is not None))
                        requested = execution["requested_units"]
                    else:
                        total = pending + planned
                        requested = 0 if (pause or cap_hit) else round_buy_quantity(total, order_rule)
                        pending = total - requested
                        execution = (checkpoint_market.buy(requested, price_dec, previous_price, volume) if is_rolling
                                     else simulate_buy(requested, price_dec, previous_price, volume, order_rule, settings, trading_volumes is not None))
                        if remaining_cap is not None and not cap_hit and (execution["amount"] + execution["fee"]) > remaining_cap:
                            capped_exec = simulate_amount_buy(remaining_cap, price_dec, previous_price, volume, order_rule, settings, trading_volumes is not None)
                            if capped_exec["units"] == 0:
                                cap_hit = True
                                execution = {**capped_exec, "reason": "剩余本金上限不足买入一手，跳过本期。", "reason_code": "capital_cap"}
                            else:
                                execution = capped_exec
                                requested = capped_exec["requested_units"]
                    if cap_hit:
                        execution = {**execution, "reason": "已达到设定的累计定投本金上限，停止新增投入。", "reason_code": "capital_cap"}
                    elif pause:
                        execution = {**execution, "reason": "分红当期暂停买入，原结转保留，不补加本期计划。", "reason_code": "dividend_pause"}
                    quantity, amount, fee = execution["units"], execution["amount"], execution["fee"]
                    # 金额模式按计划注资并留存预算；股数模式按成交注资。股息不重复计入本金。
                    if amount_mode:
                        budget_cash -= amount + fee
                        cash -= amount + fee
                        base_deposit = min(deposit, base)
                        supplement = max(_ZERO, deposit - base)
                    else:
                        deposit = amount + fee
                        base_deposit, supplement = deposit, _ZERO
                    base_contributions += base_deposit
                    supplemental_contributions += supplement
                    metrics.contribute(day, deposit, base_deposit, supplement, max(_ZERO, base - deposit) if amount_mode else _ZERO)
                    invested += deposit
                    if deposit:
                        contributions.append((day, float(deposit)))
                    units += quantity
                    purchase_total += amount
                    fees_total += fee
                    cycle_cost += amount + fee
                    planned_total += planned if not amount_mode else _ZERO
                    filled_total += quantity
                    unfilled_total += requested - quantity
                    plan_count += 1
                    buy_count += bool(quantity)
                    skip_count += not bool(quantity)
                    reason_code = execution["reason_code"]
                    if reason_code:
                        reasons[reason_code] = reasons.get(reason_code, 0) + 1
                    if include_details:
                        transactions.append({"sequence": plan_count, "trade_date": visible_iso[event_index],
                            "status": "filled" if quantity else "skipped", **{k: v for k, v in execution.items() if k not in ("amount", "fee")},
                            "units": float(quantity), "requested_units": float(requested),
                            "contribution": float(deposit), "planned_units": None if amount_mode else float(planned), "prior_pending_units": float(prior_pending),
                            "planned_amount": float(planned) if amount_mode else None,
                            "base_contribution": float(base_deposit), "supplemental_contribution": float(supplement),
                            "prior_budget_cash": float(prior_budget), "budget_cash": float(budget_cash),
                            "pending_units": float(pending), "unfilled_units": float(requested - quantity),
                            "amount": float(amount), "fee": float(fee), "price": float(price_dec),
                            "total_units": float(units), "invested_amount": float(invested), "cash_balance": float(cash), "decision": decision})
                    units_f = float(units)
                    cash_f = float(cash)
                    invested_f = float(invested)
                    total_cost_basis_f = invested_f - opening_profit_f
                val_f = units_f * price_f + cash_f
                if is_schedule:
                    pre_trade_val_f = before_deposit_val_f + float(deposit)
                    if pre_trade_val_f > 0.0:
                        nav_f *= val_f / pre_trade_val_f
                need_exact_val = take_profit_enabled or is_checkpoint or ((not is_rolling) and (include_curves or include_details)) or has_opening
                if need_exact_val:
                    market_value = units * price_dec
                    value = market_value + cash
                # 可选止盈落袋（目标收益率止盈 / 移动止盈），卖出净回款进入现金并开启新一轮定投周期。
                if take_profit_enabled and units > 0 and cycle_cost > 0:
                    cycle_ret_pct = (market_value / cycle_cost - Decimal(1)) * Decimal(100)
                    should_take_profit = False
                    if settings.take_profit_mode == "target_return":
                        should_take_profit = cycle_ret_pct >= tp_pct_dec
                    else:
                        if cycle_ret_pct >= tp_pct_dec:
                            trailing_armed = True
                            trailing_peak_price = max(trailing_peak_price, price_dec)
                        if trailing_armed and trailing_peak_price > 0:
                            trailing_peak_price = max(trailing_peak_price, price_dec)
                            pullback_pct = (Decimal(1) - price_dec / trailing_peak_price) * Decimal(100)
                            should_take_profit = pullback_pct >= tp_dd_dec
                    if should_take_profit:
                        sell_units = (units if tp_sell_ratio_dec >= Decimal(1)
                                      else (units * tp_sell_ratio_dec if settings.investment_mode == "ideal_amount"
                                            else Decimal(int(units * tp_sell_ratio_dec))))
                        if sell_units > 0:
                            sell_price = (price_dec if settings.investment_mode == "ideal_amount"
                                          else price_dec * (Decimal(1) - Decimal(str(settings.slippage_bps)) / Decimal(10000)))
                            gross = _money(sell_units * sell_price)
                            sell_fee = (_ZERO if settings.investment_mode == "ideal_amount"
                                        else (_money(max(Decimal(str(settings.minimum_fee)),
                                                         gross * Decimal(str(settings.fee_rate_bps)) / Decimal(10000)))
                                              if (settings.minimum_fee or settings.fee_rate_bps) else _ZERO))
                            net_proceeds = max(_ZERO, gross - sell_fee)
                            sold_cost = cycle_cost * (sell_units / units)
                            realized_p = net_proceeds - sold_cost
                            pre_sell_val_f = val_f
                            units -= sell_units
                            cycle_cost = max(_ZERO, cycle_cost - sold_cost)
                            cash += net_proceeds
                            harvested_cash += net_proceeds
                            realized_profit_total += realized_p
                            fees_total += sell_fee
                            take_profit_count += 1
                            market_value = units * price_dec
                            value = market_value + cash
                            units_f = float(units)
                            cash_f = float(cash)
                            val_f = units_f * price_f + cash_f
                            if pre_sell_val_f > 0.0:
                                nav_f *= val_f / pre_sell_val_f
                            trailing_armed = False
                            trailing_peak_price = _ZERO
                            if units == _ZERO:
                                plan_count = 0
                            if include_details:
                                take_profit_events.append({
                                    "date": visible_iso[event_index],
                                    "price": float(price_dec),
                                    "sell_price": float(sell_price),
                                    "units_sold": float(sell_units),
                                    "proceeds": float(net_proceeds),
                                    "fee": float(sell_fee),
                                    "realized_profit": float(realized_p),
                                    "cycle_return_pct": float(cycle_ret_pct),
                                    "mode": settings.take_profit_mode,
                                })
                if nav_f >= peak_nav_f:
                    peak_nav_f = nav_f
                    drawdown_f = 0.0
                else:
                    drawdown_f = (nav_f / peak_nav_f - 1.0) * 100.0
                    if -drawdown_f > max_dd_f:
                        max_dd_f = -drawdown_f
                metrics_observe(day, invested_f, val_f, day_ord=day_ord)
                if invested_f > 0.0:
                    perf_observe_fast(day, invested_f, val_f, nav_f)
                    risk_observe_fast(day, day_ord, nav_f)
                exit_estimate = exits.observe(day, invested=invested, units=units, price=price_dec, cash=cash) if exits else None
                if has_opening:
                    total_cost_basis = invested - opening_profit
                    total_profit_now = value - total_cost_basis
                    total_profit_f = val_f - total_cost_basis_f
                    if total_profit_f < 0.0:
                        loss_amt_f = -total_profit_f
                        if loss_amt_f > max_total_loss_amount_f:
                            max_total_loss_amount_f = loss_amt_f
                        if total_cost_basis_f > 0.0:
                            loss_pct_f = loss_amt_f / total_cost_basis_f * 100.0
                            if loss_pct_f > max_total_loss_pct_f:
                                max_total_loss_pct_f = loss_pct_f
                    if total_recovery_date is None and _money(total_profit_now) >= 0:
                        total_recovery_date = day
                need_point = is_checkpoint or ((not is_rolling) and (include_curves or include_details))
                if need_point:
                    point = {"date": visible_iso[event_index], "profit": float(value - invested),
                             "return_pct": float((value / invested - 1) * 100) if invested else None,
                             "unit_nav": nav_f if invested else None, "drawdown_pct": drawdown_f if invested else None,
                             "position_pct": float(market_value / value * 100) if value else None}
                    if has_opening:
                        point.update(
                            total_profit=float(total_profit_now),
                            total_return_pct=float(total_profit_now / total_cost_basis * 100) if total_cost_basis > 0 else None,
                        )
                    if is_rolling:
                        cp_idx += 1
                        next_cp_ord = cp_ords[cp_idx] if cp_idx < cp_len else _INF_ORD
                        checkpoint_recovery = None
                        if has_opening:
                            hold_cp = hold_only_checkpoints.get(day)
                            rec_days = (total_recovery_date.toordinal() - opening_val_ord) if total_recovery_date else None
                            hold_rec_days = hold_cp["recovery_days"] if hold_cp else None
                            checkpoint_recovery = {
                                "initial_underwater": total_initial_underwater,
                                "recovered": total_recovery_date is not None,
                                "recovery_date": total_recovery_date.isoformat() if total_recovery_date else None,
                                "recovery_days": rec_days,
                                "max_total_loss_amount": max_total_loss_amount_f,
                                "max_total_loss_pct": max_total_loss_pct_f,
                                "excess_profit_vs_hold": (point["total_profit"] - hold_cp["total_profit"]) if hold_cp else None,
                                "recovery_days_saved_vs_hold": (hold_rec_days - rec_days) if (rec_days is not None and hold_rec_days is not None) else None,
                                "recovered_while_hold_unrecovered": bool(total_recovery_date is not None and hold_cp and not hold_cp["recovered"]),
                            }
                        iso_map = checkpoint_market.iso_map
                        comparison_curve.append({**point, "invested_amount": invested_f, "buy_count": buy_count,
                            "max_drawdown_pct": max_dd_f, "account_metrics": metrics.snapshot(day, day_ord=day_ord, iso_map=iso_map),
                            "performance_summary": performance.summary(iso_map=iso_map),
                            "risk_metrics": risk.snapshot(include_tail=False, compact=True),
                            "recovery_summary": checkpoint_recovery})
                    else:
                        if include_curves:
                            comparison_curve.append(point)
                        if include_details:
                            basis_for_be = (invested - opening_profit) if has_opening else invested
                            equity_curve.append({"date": visible_iso[event_index], "price": float(price_dec), "contribution": float(deposit),
                                "invested_amount": invested_f, "units": units_f, "market_value": float(market_value),
                                "cash_balance": cash_f, "total_assets": float(value), "purchase_amount": float(amount),
                                "fee": float(fee), "dividend_income": float(dividend), "daily_profit": float(value - previous_value - deposit),
                                "daily_return_pct": (nav_f / previous_nav_f - 1.0) * 100.0 if (prev_val_f > 0.0 or deposit) else None,
                                "average_cost": float(cycle_cost / units) if units > 0 else None,
                                "break_even_price": float(max(_ZERO, basis_for_be - cash) / units) if units > 0 else None,
                                "exit_estimate": exit_estimate, **point})
                if need_exact_val:
                    previous_value = value
                prev_val_f = val_f
                next_event_ord = min(next_action_ord, next_schedule_ord, next_cp_ord)
            market_value = units * visible_prices_dec[-1]
            value = market_value + cash
            xirr, xirr_reason = calculate_xirr(contributions, valuation_date, float(value)) if calculate_annualized else (None, "按需计算年化收益。")
            result = {"strategy": key, "status": "ok" if invested else "empty",
                "reason": None if invested else "区间内没有新增投入；请查看计划日程、结转或未成交原因。",
                "invested_amount": float(invested), "final_value": float(value), "market_value": float(market_value),
                "cash_balance": float(cash), "purchase_amount": float(purchase_total), "fees": float(fees_total),
                "base_contributions": float(base_contributions), "supplemental_contributions": float(supplemental_contributions),
                "budget_cash": float(budget_cash),
                "dividend_income": float(dividend_total), "planned_units": None if amount_mode else float(planned_total), "filled_units": float(filled_total),
                "pending_units": float(pending), "unfilled_units": float(unfilled_total), "execution_reasons": reasons, "units": float(units),
                "position_pct": float(market_value / value * 100) if value else None, "unit_nav": nav_f if invested else None,
                "max_drawdown_pct": max_dd_f if invested else None, "profit": float(value - invested),
                "return_pct": float((value / invested - 1) * 100) if invested else None, "xirr_pct": xirr, "xirr_reason": xirr_reason,
                "contribution_count": len(contributions), "buy_count": buy_count, "skip_count": skip_count,
                "first_contribution_date": contributions[0][0].isoformat() if contributions else None,
                "last_contribution_date": contributions[-1][0].isoformat() if contributions else None,
                "take_profit_count": take_profit_count, "harvested_cash": float(harvested_cash),
                "realized_profit": float(realized_profit_total)}
            result["account_metrics"] = {**metrics.snapshot(valuation_date, day_ord=valuation_ord),
                "average_cost": float(cycle_cost / units) if units else None,
                "break_even_price": float(max(_ZERO, ((invested - opening_profit) if opening else invested) - cash) / units) if units else None}
            result["exit_analysis"] = exits.summary(valuation_date) if exits else None
            result["performance_summary"] = performance.summary()
            result["risk_metrics"] = risk.snapshot(include_tail=not is_rolling)
            if opening:
                total_cost_basis = invested - opening_profit
                total_profit_final = value - total_cost_basis
                rec_days = (total_recovery_date.toordinal() - opening_val_ord) if total_recovery_date else None
                hold_rec_days = hold_only_summary["recovery_days"] if hold_only_summary else None
                result.update(
                    total_cost=float(total_cost_basis),
                    total_profit=float(total_profit_final),
                    total_return_pct=float(total_profit_final / total_cost_basis * 100) if total_cost_basis > 0 else None,
                    additional_contributions=float(invested - opening_value),
                    recovery_summary={
                        "opening_cost": float(opening.cost),
                        "opening_market_value": float(opening_value),
                        "opening_profit": float(opening_profit),
                        "opening_return_pct": float(opening_profit / opening.cost * 100) if opening.cost > 0 else 0.0,
                        "opening_underwater": total_initial_underwater,
                        "initial_underwater": total_initial_underwater,
                        "recovered": total_recovery_date is not None,
                        "recovery_date": total_recovery_date.isoformat() if total_recovery_date else None,
                        "recovery_days": rec_days,
                        "max_total_loss_amount": max_total_loss_amount_f,
                        "max_total_loss_pct": max_total_loss_pct_f,
                        "hold_only_recovered": hold_only_summary["recovered"] if hold_only_summary else None,
                        "hold_only_recovery_date": hold_only_summary["recovery_date"] if hold_only_summary else None,
                        "hold_only_recovery_days": hold_rec_days,
                        "excess_profit_vs_hold": (float(total_profit_final) - hold_only_summary["total_profit"]) if hold_only_summary else None,
                        "recovery_days_saved_vs_hold": (hold_rec_days - rec_days) if (rec_days is not None and hold_rec_days is not None) else None,
                        "recovered_while_hold_unrecovered": bool(total_recovery_date is not None and hold_only_summary and not hold_only_summary["recovered"]),
                    },
                )
            else:
                result["recovery_summary"] = None
            if include_details:
                result.update(transactions=transactions, equity_curve=equity_curve, take_profit_events=take_profit_events)
                result["account_history"] = {k: v for k, v in metrics.snapshot(valuation_date, details=True, day_ord=valuation_ord).items()
                    if k in ("monthly_contributions", "loss_periods")}
                result["account_history"]["exit_windows"] = exits.details(valuation_date) if exits else []
            results.append(result)
            if include_curves:
                payload["curves"].append({"strategy": key, "points": comparison_curve})
        except ValueError as exc:
            results.append(_unavailable(key, str(exc)))
    payload["strategies"] = results
    baseline = next((row for row in results if row["strategy"] == "fixed" and row["status"] == "ok"), None)
    if opening is None and checkpoint_market is None and baseline is not None and baseline.get("invested_amount") and baseline.get("first_contribution_date"):
        ls = _simulate_lump_sum(
            Decimal(str(baseline["invested_amount"])),
            date.fromisoformat(str(baseline["first_contribution_date"])),
            target, visible_dates, actions, settings, order_rule, trading_volumes,
        )
        if ls is not None:
            ls["excess_dca_return_pp"] = (
                baseline["return_pct"] - ls["return_pct"]
                if baseline["return_pct"] is not None and ls["return_pct"] is not None else None
            )
            ls["drawdown_saved_pp"] = (
                ls["max_drawdown_pct"] - baseline["max_drawdown_pct"]
                if baseline["max_drawdown_pct"] is not None and ls["max_drawdown_pct"] is not None else None
            )
            base_loss = (baseline.get("account_metrics") or {}).get("max_loss_pct")
            ls["principal_loss_saved_pp"] = (
                ls["max_loss_pct"] - base_loss
                if base_loss is not None and ls["max_loss_pct"] is not None else None
            )
        payload["lump_sum_benchmark"] = ls
    else:
        payload["lump_sum_benchmark"] = None
    for row in results:
        comparable = baseline is not None and row["status"] == "ok"
        row["excess_profit"] = row["profit"] - baseline["profit"] if comparable else None
        row["net_contribution_vs_fixed"] = row["invested_amount"] - baseline["invested_amount"] if comparable else None
        row["excess_return_pp"] = row["return_pct"] - baseline["return_pct"] if comparable else None
    return payload
