"""按每日收盘账户计算资金需求与本金亏损经历，不以净值回撤替代本金亏损。"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


class AccountMetrics:
    def __init__(self, *, keep_details: bool, opening_date: date | None = None, opening_value=Decimal(0)):
        self.keep_details = keep_details
        self.first_funded = self.previous_day = opening_date
        self.previous_invested = opening_value
        self.capital_days = Decimal(0)
        self.max_contribution = self.saved = Decimal(0)
        self.months = {}
        self.max_loss = self.max_loss_pct = Decimal(0)
        self.loss_start = self.first_loss = self.first_recovery = self.last_recovery = None
        self.longest = self.recoveries = 0
        self.periods = []
        self.time_days = dict.fromkeys(("profit", "flat", "loss"), 0)
        self.previous_state = "flat" if opening_value > 0 else None
        self.profit_start = None
        self.longest_profit = 0

    def contribute(self, day, amount, base, supplement, saved):
        self.saved += saved
        self.max_contribution = max(self.max_contribution, amount)
        month = self.months.setdefault(day.strftime("%Y-%m"), [Decimal(0)] * 4)
        for i, value in enumerate((amount, base, supplement, saved)):
            month[i] += value

    def observe(self, day, invested, value):
        if self.previous_day is not None:
            self.capital_days += self.previous_invested * (day - self.previous_day).days
            if self.previous_state is not None:
                self.time_days[self.previous_state] += (day - self.previous_day).days
        self.previous_day, self.previous_invested = day, invested
        if invested <= 0:
            self.previous_state = None
            return
        if self.first_funded is None:
            self.first_funded = day
        profit = value - invested
        self.max_loss = max(self.max_loss, -profit)
        self.max_loss_pct = max(self.max_loss_pct, -profit / invested * 100)
        # 与滚动盈利分类统一按分判定，避免小数份额尾差造成虚假亏损区间。
        rounded_profit = profit.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        self.previous_state = "profit" if rounded_profit > 0 else "loss" if rounded_profit < 0 else "flat"
        if rounded_profit > 0:
            self.profit_start = self.profit_start or day
            self.longest_profit = max(self.longest_profit, (day - self.profit_start).days + 1)
        elif self.profit_start is not None:
            self.longest_profit = max(self.longest_profit, (day - self.profit_start).days)
            self.profit_start = None
        losing = rounded_profit < 0
        if losing:
            if self.loss_start is None:
                self.loss_start = day
                self.first_loss = self.first_loss or day
            self.longest = max(self.longest, (day - self.loss_start).days + 1)
        elif self.loss_start is not None:
            days = (day - self.loss_start).days
            self.longest = max(self.longest, days)
            self.first_recovery = self.first_recovery or day
            self.last_recovery = day
            self.recoveries += 1
            if self.keep_details:
                self.periods.append(self._period(day, days))
            self.loss_start = None

    def _period(self, recovered, days):
        return {"start_date": self.loss_start.isoformat(), "recovery_date": recovered.isoformat() if recovered else None,
                "days": days, "ongoing": recovered is None}

    def snapshot(self, day, *, details=False):
        duration = (day - self.first_funded).days if self.first_funded else 0
        current = (day - self.loss_start).days + 1 if self.loss_start else 0
        # 收盘状态覆盖当日至下一次估值前一天，到期日计入；快照不改变累计值。
        time_days = self.time_days.copy()
        if self.previous_state is not None:
            time_days[self.previous_state] += (day - self.previous_day).days + 1
        observed_days = sum(time_days.values())
        result = {
            "observed_days": observed_days,
            **{f"{state}_days": days for state, days in time_days.items()},
            **{f"{state}_time_pct": days / observed_days * 100 if observed_days else None
               for state, days in time_days.items()},
            "longest_profit_days": max(self.longest_profit, (day - self.profit_start).days + 1 if self.profit_start else 0),
            "max_single_contribution": float(self.max_contribution),
            "max_monthly_contribution": float(max((m[0] for m in self.months.values()), default=0)),
            "saved_contributions": float(self.saved), "capital_days": float(self.capital_days),
            "funding_days": duration,
            "average_invested_amount": float(self.capital_days / duration) if duration else None,
            "max_loss_amount": float(self.max_loss), "max_loss_pct": float(self.max_loss_pct),
            "has_loss": self.first_loss is not None, "current_loss_days": current,
            "longest_loss_days": max(self.longest, current), "recovery_count": self.recoveries,
            "first_loss_date": self.first_loss.isoformat() if self.first_loss else None,
            "first_recovery_date": self.first_recovery.isoformat() if self.first_recovery else None,
            "first_recovery_days": (self.first_recovery - self.first_loss).days if self.first_recovery else None,
            "sustained_recovery_date": self.last_recovery.isoformat() if self.last_recovery and not self.loss_start else None,
            "ongoing_loss_start": self.loss_start.isoformat() if self.loss_start else None,
        }
        if details:
            result["monthly_contributions"] = [dict(month=month, contribution=float(values[0]),
                base_contribution=float(values[1]), supplemental_contribution=float(values[2]), saved_contribution=float(values[3]))
                for month, values in sorted(self.months.items())]
            result["loss_periods"] = [*self.periods, *([self._period(None, current)] if self.loss_start else [])]
        return result
