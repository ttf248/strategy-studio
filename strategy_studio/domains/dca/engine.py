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


def simulate_dca_position(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings, *,
                          opening: DcaOpeningPosition, order_rule: BuyOrderRule,
                          trading_volumes: Mapping[date, int] | None = None,
                          strategies: tuple[DcaStrategy, ...] = DCA_STRATEGIES,
                          include_details: bool = False) -> dict[str, object]:
    """已有持仓使用同一个股数、委托和账户引擎；收益以起点市值重新计量。"""
    return _calculate_dca(target_rows, reference_rows, settings, strategies, order_rule=order_rule,
                          corporate_actions=(), trading_volumes=trading_volumes,
                          detail_strategies=strategies if include_details else (), include_curves=True, opening=opening,
                          calculate_annualized=include_details)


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
            "performance_summary": None}


def compare_dca(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings, *,
                order_rule: BuyOrderRule, corporate_actions: CorporateActions = (),
                trading_volumes: Mapping[date, int] | None = None, include_curves: bool = False) -> dict[str, object]:
    """纯计算入口，按策略返回失败原因；不以截短区间隐藏预热不足。"""
    return _calculate_dca(target_rows, reference_rows, settings, DCA_STRATEGIES, order_rule=order_rule,
                          corporate_actions=corporate_actions, trading_volumes=trading_volumes,
                          detail_strategies=(), include_curves=include_curves)


def calculate_dca_details(target_rows: PriceRows, reference_rows: PriceRows, settings: DcaSettings,
                          strategy: DcaStrategy, *, order_rule: BuyOrderRule,
                          corporate_actions: CorporateActions = (), trading_volumes: Mapping[date, int] | None = None) -> dict[str, object]:
    """与汇总共用扣款及估值逻辑，只在请求明细时保留逐笔和逐日记录。"""
    if strategy not in DCA_STRATEGIES:
        raise ValueError("不支持的定投策略。")
    keys = (strategy,) if strategy == "fixed" else (strategy, "fixed")
    payload = _calculate_dca(target_rows, reference_rows, settings, keys, order_rule=order_rule,
                             corporate_actions=corporate_actions, trading_volumes=trading_volumes, detail_strategies=(strategy,))
    result = payload.pop("strategies")[0]
    payload.update(result=result, transactions=result.pop("transactions", []), equity_curve=result.pop("equity_curve", []))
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
        return self.settings.investment_mode, self.settings.base_amount, self.settings.base_quantity, self.anchor, self.schedule, self.actions


def _execution_plan(target, visible_dates, settings, order_rule, corporate_actions, schedule_builder):
    settings = replace(settings, base_quantity=resolve_base_quantity(settings, order_rule))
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
    preceding = [day for day in target if day < first]
    price_date = preceding[-1] if preceding else visible_dates[0]
    anchor = target[price_date]
    # 校准日不参与买入；四个算法使用相同日程，避免初始目标偷看当日价格。
    calibration_only = not preceding and (settings.investment_mode == "quantity" or settings.base_amount is None)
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
                 trading_volumes: Mapping[date, int] | None = None, cancelled=None):
        self.settings, self.rule = settings, order_rule
        self.target_rows, self.reference_rows = target_rows, reference_rows
        self.actions, self.volumes = corporate_actions, trading_volumes
        self.cancelled = cancelled
        self.target = _prices(target_rows, settings.end_date, "成交收盘价")
        self.dates = list(self.target)
        self.previous = {day: (self.dates[index - 1], self.target[self.dates[index - 1]]) if index else (None, None)
                         for index, day in enumerate(self.dates)}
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
            checkpoint_dates=checkpoint_dates, checkpoint_market=self)

    def execution_plan(self, start_date: date) -> DcaExecutionPlan:
        visible = self.dates[bisect_left(self.dates, start_date):]
        if not visible:
            raise ValueError("选中区间没有可用于定投的日线。")
        return _execution_plan(self.target, visible, replace(self.settings, start_date=start_date),
            self.rule, self.actions, self.schedule)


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
    reason = {"missing_reference": "缺少前一交易日价格，无法确定委托上限。",
              "no_volume": "当日无成交量，本期委托不成交，不自动追单。",
              "missing_volume": "缺少成交量，无法确认实际成交；请补齐行情。",
              "price_limit": "收盘价加滑点超过预定买入上限，本期不成交。",
              "quantity_remainder": "累计计划数量不足最小买入单位，零散数量结转。",
              "order_limit": "单笔数量上限限制，超出部分不自动追单。",
              "volume_limit": "成交量参与率限制，未成交部分不自动追单。"}.get(code)
    return {"units": quantity, "amount": amount, "fee": fee,
            "execution_price": float(quote.price) if quantity else None, "requested_units": requested,
            "price_limit": float(quote.cap) if quote.cap and settings.execution_mode == "bounded_close" else None,
            "reason": reason, "reason_code": code, "partial_fill": 0 < quantity < requested}


def simulate_buy(quantity: int, close: Decimal, previous_price: Decimal | None,
                 volume: int | None, rule: BuyOrderRule, settings: DcaSettings, require_volume=False) -> dict[str, object]:
    """数量在委托前已确定；费用足额另计，不削减买入数量。"""
    return _execute_buy(quantity, _buy_quote(close, previous_price, volume, rule, settings, require_volume), rule, settings)


def simulate_amount_buy(budget, close, previous_price, volume, rule, settings, require_volume=False):
    return _execute_amount_buy(budget, _buy_quote(close, previous_price, volume, rule, settings, require_volume), rule, settings)


def _execute_amount_buy(budget, quote, rule, settings):
    sizing_price = quote.cap if settings.execution_mode == "bounded_close" else quote.price
    requested = affordable_order(budget, sizing_price, rule, settings)[0] if sizing_price else 0
    execution = _execute_buy(requested, quote, rule, settings)
    if not requested and not quote.blocked:
        execution.update(reason_code="budget_remainder", reason="累计预算不足最小含费买入金额，预算结转至下期。")
    elif execution["reason"]:
        execution["reason"] = execution["reason"].replace("不自动追单", "预算保留至下次计划")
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
                   opening: DcaOpeningPosition | None = None, calculate_annualized: bool = True,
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
            before = [(day, target[day]) for day in checkpoint_market.dates[max(0, start_index - 1):start_index]]
        else:
            before = sorted((row for row in target_rows if row[0] < settings.start_date), key=lambda row: row[0])
            target = _prices([*before[-1:], *(row for row in target_rows if row[0] >= settings.start_date)],
                             settings.end_date, "成交收盘价")
            visible_dates = [day for day in target if day >= settings.start_date]
        if not visible_dates:
            raise ValueError("选中区间没有可用于定投的日线。")
        plan = _execution_plan(target, visible_dates, settings, order_rule, corporate_actions,
                               checkpoint_market.schedule if checkpoint_market else build_schedule)
    except (ValueError, InvalidOperation) as exc:
        payload["strategies"] = [_unavailable(key, str(exc)) for key in strategies]
        return payload
    settings = plan.settings
    parameters["base_quantity"] = settings.base_quantity
    parameters["base_amount"] = settings.base_amount
    amount_mode = settings.investment_mode != "quantity"
    schedule, actions = set(plan.schedule), plan.actions
    dividend_dates = {day for day, kind, _ in actions if kind == "dividend"}
    valuation_date = visible_dates[-1]
    payload.update(valuation_date=valuation_date.isoformat(), data_start_date=visible_dates[0].isoformat(),
                   quantity_reference=plan.quantity_reference)
    try:
        reference = _prices([row for row in reference_rows if plan.schedule and row[0] < plan.schedule[-1]], settings.end_date)
        reference_dates, reference_prices, reference_error = list(reference), list(reference.values()), None
    except ValueError as exc:
        reference_dates, reference_prices, reference_error = [], [], str(exc)
    if checkpoint_market:
        reference_dates, reference_prices, reference_error = checkpoint_market.reference(plan.schedule)
    event_dates = visible_dates
    # 风险和回本经历必须观察每个交易日；只有交易决策与结果输出按事件/检查点处理。
    opening_value = opening.units * opening.price if opening else _ZERO
    opening_profit = opening_value - opening.cost if opening else _ZERO
    if opening:
        payload["opening_position"] = {"valuation_date": opening.valuation_date.isoformat(), "units": float(opening.units),
            "cost": float(opening.cost), "price": float(opening.price), "market_value": float(opening_value), "profit": float(opening_profit)}
    results = []
    for key in strategies:
        include_details = key in detail_strategies
        base = Decimal(settings.base_amount if amount_mode else settings.base_quantity)
        units = opening.units if opening else _ZERO
        invested = previous_value = opening_value
        cash = purchase_total = fees_total = dividend_total = pending = planned_total = _ZERO
        budget_cash = base_contributions = supplemental_contributions = _ZERO
        filled_total = unfilled_total = 0
        contributions = [(opening.valuation_date, float(opening_value))] if opening else []
        transactions, equity_curve, comparison_curve, reasons = [], [], [], {}
        buy_count = skip_count = plan_count = action_index = 0
        nav = peak_nav = Decimal(1)
        max_drawdown = _ZERO
        previous_day = before[-1][0] if before else None
        previous_price = target[previous_day] if previous_day else None
        metrics = AccountMetrics(keep_details=include_details, opening_date=opening.valuation_date if opening else None,
                                 opening_value=opening_value)
        exits = DcaExitTracker(fee_rate_bps=settings.fee_rate_bps, minimum_fee=settings.minimum_fee,
            slippage_bps=settings.slippage_bps, keep_details=include_details) if checkpoint_market is None and opening is None else None
        performance = DcaPerformanceTracker() if opening is None else None
        try:
            for event_index, day in enumerate(event_dates):
                if checkpoint_market:
                    if event_index % 64 == 0 and checkpoint_market.cancelled is not None and checkpoint_market.cancelled.is_set():
                        raise CancelledError()
                    previous_day, previous_price = checkpoint_market.previous[day]
                amount = fee = deposit = dividend = _ZERO
                while action_index < len(actions) and actions[action_index][0] <= day:
                    _, kind, value = actions[action_index]
                    if kind == "split":
                        units *= value
                        if previous_price is not None:
                            previous_price /= value
                    else:
                        income = _money(units * value)
                        cash += income
                        dividend += income
                        dividend_total += income
                    action_index += 1
                before_deposit_value = units * target[day] + cash
                previous_nav = nav
                if previous_value > 0:
                    nav *= before_deposit_value / previous_value
                if day in schedule:
                    prior_pending = pending
                    prior_budget = budget_cash
                    decision = {"pricing_date": previous_day.isoformat() if previous_day else None,
                                "reference_price": float(previous_price) if previous_price is not None else None}
                    if key == "fixed":
                        planned = base
                        decision.update(multiplier=1.0)
                    elif key == "alipay":
                        if reference_error:
                            raise ValueError(reference_error)
                        end = bisect_left(reference_dates, day)
                        prior = reference_prices[max(0, end - settings.ma_window):end]
                        multiplier = (checkpoint_market.multiplier(day, reference_dates, reference_prices) if checkpoint_market
                                      else alipay_multiplier(prior, settings.ma_window, settings.reference_symbol))
                        planned = base * multiplier
                        if include_details:
                            mean = sum(prior) / settings.ma_window
                            decision.update(pricing_date=reference_dates[end - 1].isoformat(), reference_price=float(prior[-1]),
                                ma_value=float(mean), deviation_pct=float((prior[-1] / mean - 1) * 100),
                                amplitude_pct=float((max(prior[-10:]) / min(prior[-10:]) - 1) * 100), multiplier=float(multiplier))
                    elif key == "alipay_change":
                        cost = purchase_total + fees_total + (opening.cost if opening else _ZERO)
                        deviation = units * previous_price / cost - 1 if units and cost and previous_price else _ZERO
                        multiplier = alipay_change_multiplier(deviation)
                        planned = base * multiplier
                        decision.update(average_cost=float(cost / units) if units else None,
                            prior_invested_amount=float(cost), prior_units=float(units),
                            deviation_pct=float(deviation * 100) if units else None, multiplier=float(multiplier))
                    else:
                        if previous_price is None and not amount_mode:
                            raise ValueError("缺少起点前价格，无法计算价值平均股数。")
                        position_value = units * previous_price if previous_price else _ZERO
                        if amount_mode:
                            planned = danjuan_amount(base, plan_count, position_value + budget_cash, settings.danjuan_mode, opening_value)
                            target_value = opening_value + base * (plan_count + 1)
                            decision.update(target_value=float(target_value), position_value=float(position_value),
                                pending_budget=float(budget_cash), raw_amount=float(target_value - position_value - budget_cash),
                                lower_amount=float(base if settings.danjuan_mode == "fixed_minimum" else 1), upper_amount=float(5 * base))
                        else:
                            planned = danjuan_quantity(base, plan_count, previous_price, plan.anchor, units, pending,
                                                       settings.danjuan_mode, opening_value)
                            target_value = opening_value + base * plan.anchor * (plan_count + 1)
                            decision.update(anchor_price=float(plan.anchor), target_value=float(target_value),
                                position_value=float(position_value), pending_units=float(pending),
                                raw_units=float(target_value / previous_price - units - pending),
                                lower_units=float(base if settings.danjuan_mode == "fixed_minimum" else _ZERO), upper_units=float(5 * base))
                    pause = key == "alipay_change" and day in dividend_dates
                    if pause:
                        planned = _ZERO
                    volume = trading_volumes.get(day) if trading_volumes is not None else None
                    if amount_mode:
                        planned = _money(planned)
                        deposit = planned
                        budget_cash += deposit
                        cash += deposit
                        available = _ZERO if pause else budget_cash
                        execution = (_execute_ideal_buy(available, target[day]) if settings.investment_mode == "ideal_amount"
                                     else checkpoint_market.buy_amount(available, target[day], previous_price, volume) if checkpoint_market
                                     else simulate_amount_buy(available, target[day], previous_price, volume, order_rule, settings, trading_volumes is not None))
                        requested = execution["requested_units"]
                    else:
                        total = pending + planned
                        requested = 0 if pause else round_buy_quantity(total, order_rule)
                        pending = total - requested
                        execution = (checkpoint_market.buy(requested, target[day], previous_price, volume) if checkpoint_market
                                     else simulate_buy(requested, target[day], previous_price, volume, order_rule, settings, trading_volumes is not None))
                    if pause:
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
                    planned_total += planned if not amount_mode else _ZERO
                    filled_total += quantity
                    unfilled_total += requested - quantity
                    plan_count += 1
                    buy_count += bool(quantity)
                    skip_count += not bool(quantity)
                    if execution["reason_code"]:
                        reasons[execution["reason_code"]] = reasons.get(execution["reason_code"], 0) + 1
                    if include_details:
                        transactions.append({"sequence": plan_count, "trade_date": day.isoformat(),
                            "status": "filled" if quantity else "skipped", **{k: v for k, v in execution.items() if k not in ("amount", "fee")},
                            "units": float(quantity), "requested_units": float(requested),
                            "contribution": float(deposit), "planned_units": None if amount_mode else float(planned), "prior_pending_units": float(prior_pending),
                            "planned_amount": float(planned) if amount_mode else None,
                            "base_contribution": float(base_deposit), "supplemental_contribution": float(supplement),
                            "prior_budget_cash": float(prior_budget), "budget_cash": float(budget_cash),
                            "pending_units": float(pending), "unfilled_units": float(requested - quantity),
                            "amount": float(amount), "fee": float(fee), "price": float(target[day]),
                            "total_units": float(units), "invested_amount": float(invested), "cash_balance": float(cash), "decision": decision})
                market_value = units * target[day]
                value = market_value + cash
                pre_trade_value = before_deposit_value + deposit
                if pre_trade_value > 0:
                    nav *= value / pre_trade_value
                peak_nav = max(peak_nav, nav)
                drawdown = (nav / peak_nav - 1) * 100
                max_drawdown = max(max_drawdown, -drawdown)
                metrics.observe(day, invested, value)
                if performance:
                    performance.observe(day, invested=invested, value=value, nav=nav)
                exit_estimate = exits.observe(day, invested=invested, units=units, price=target[day], cash=cash) if exits else None
                point = {"date": day.isoformat(), "profit": float(value - invested),
                         "return_pct": float((value / invested - 1) * 100) if invested else None,
                         "unit_nav": float(nav) if invested else None, "drawdown_pct": float(drawdown) if invested else None,
                         "position_pct": float(market_value / value * 100) if value else None}
                if opening:
                    point.update(total_profit=float(value - invested + opening_profit),
                        total_return_pct=float((value - invested + opening_profit) / (invested - opening_profit) * 100))
                if checkpoint_market:
                    if day in checkpoint_dates:
                        comparison_curve.append({**point, "invested_amount": float(invested), "buy_count": buy_count,
                            "max_drawdown_pct": float(max_drawdown), "account_metrics": metrics.snapshot(day),
                            "performance_summary": performance.summary() if performance else None})
                elif include_curves:
                    comparison_curve.append(point)
                if include_details:
                    equity_curve.append({"date": day.isoformat(), "price": float(target[day]), "contribution": float(deposit),
                        "invested_amount": float(invested), "units": float(units), "market_value": float(market_value),
                        "cash_balance": float(cash), "total_assets": float(value), "purchase_amount": float(amount),
                        "fee": float(fee), "dividend_income": float(dividend), "daily_profit": float(value - previous_value - deposit),
                        "daily_return_pct": float((nav / previous_nav - 1) * 100) if previous_value or deposit else None,
                        "exit_estimate": exit_estimate, **point})
                previous_value, previous_price, previous_day = value, target[day], day
            xirr, xirr_reason = calculate_xirr(contributions, valuation_date, float(value)) if calculate_annualized else (None, "按需计算年化收益。")
            result = {"strategy": key, "status": "ok" if invested else "empty",
                "reason": None if invested else "区间内没有新增投入；请查看计划日程、结转或未成交原因。",
                "invested_amount": float(invested), "final_value": float(value), "market_value": float(market_value),
                "cash_balance": float(cash), "purchase_amount": float(purchase_total), "fees": float(fees_total),
                "base_contributions": float(base_contributions), "supplemental_contributions": float(supplemental_contributions),
                "budget_cash": float(budget_cash),
                "dividend_income": float(dividend_total), "planned_units": None if amount_mode else float(planned_total), "filled_units": float(filled_total),
                "pending_units": float(pending), "unfilled_units": float(unfilled_total), "execution_reasons": reasons, "units": float(units),
                "position_pct": float(market_value / value * 100) if value else None, "unit_nav": float(nav) if invested else None,
                "max_drawdown_pct": float(max_drawdown) if invested else None, "profit": float(value - invested),
                "return_pct": float((value / invested - 1) * 100) if invested else None, "xirr_pct": xirr, "xirr_reason": xirr_reason,
                "contribution_count": len(contributions), "buy_count": buy_count, "skip_count": skip_count,
                "first_contribution_date": contributions[0][0].isoformat() if contributions else None,
                "last_contribution_date": contributions[-1][0].isoformat() if contributions else None}
            result["account_metrics"] = {**metrics.snapshot(valuation_date),
                "average_cost": float((purchase_total + fees_total + (opening.cost if opening else _ZERO)) / units) if units else None,
                "break_even_price": float(max(_ZERO, invested - cash) / units) if units else None}
            result["exit_analysis"] = exits.summary(valuation_date) if exits else None
            result["performance_summary"] = performance.summary() if performance else None
            if opening:
                result.update(total_profit=float(value - invested + opening_profit),
                    total_return_pct=float((value - invested + opening_profit) / (invested - opening_profit) * 100),
                    additional_contributions=float(invested - opening_value))
            if include_details:
                result.update(transactions=transactions, equity_curve=equity_curve)
                result["account_history"] = {key: value for key, value in metrics.snapshot(valuation_date, details=True).items()
                    if key in ("monthly_contributions", "loss_periods")}
                result["account_history"]["exit_windows"] = exits.details(valuation_date) if exits else []
            results.append(result)
            if include_curves:
                payload["curves"].append({"strategy": key, "points": comparison_curve})
        except ValueError as exc:
            results.append(_unavailable(key, str(exc)))
    payload["strategies"] = results
    baseline = next((row for row in results if row["strategy"] == "fixed" and row["status"] == "ok"), None)
    for row in results:
        comparable = baseline is not None and row["status"] == "ok"
        row["excess_profit"] = row["profit"] - baseline["profit"] if comparable else None
        row["net_contribution_vs_fixed"] = row["invested_amount"] - baseline["invested_amount"] if comparable else None
        row["excess_return_pp"] = row["return_pct"] - baseline["return_pct"] if comparable else None
    return payload
