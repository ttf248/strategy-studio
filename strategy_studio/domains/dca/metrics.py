"""按每日收盘账户计算资金需求与本金亏损经历，不以净值回撤替代本金亏损。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

_CENT = Decimal(".01")
_ZERO = Decimal(0)


class AccountMetrics:
    __slots__ = (
        "keep_details",
        "first_funded", "first_funded_ord",
        "previous_day", "previous_ord",
        "previous_invested", "capital_days",
        "max_contribution", "max_monthly", "saved", "months", "month_totals",
        "max_loss", "max_loss_pct",
        "loss_start", "loss_start_ord",
        "first_loss", "first_loss_ord",
        "first_recovery", "first_recovery_ord",
        "last_recovery", "longest", "recoveries", "periods",
        "profit_days", "flat_days", "loss_days",
        "previous_state",
        "profit_start", "profit_start_ord", "longest_profit",
    )

    def __init__(self, *, keep_details: bool, opening_date: date | None = None, opening_value=Decimal(0)):
        self.keep_details = keep_details
        self.first_funded = self.previous_day = opening_date
        ord0 = opening_date.toordinal() if opening_date is not None else 0
        self.first_funded_ord = self.previous_ord = ord0
        self.previous_invested = float(opening_value)
        self.capital_days = 0.0
        self.max_contribution = 0.0
        self.max_monthly = _ZERO
        self.saved = 0.0
        self.months: dict[tuple[int, int], list[Decimal]] = {}
        self.month_totals: dict[int, Decimal] = {}
        self.max_loss = 0.0
        self.max_loss_pct = 0.0
        self.loss_start: date | None = None
        self.loss_start_ord = 0
        self.first_loss: date | None = None
        self.first_loss_ord = 0
        self.first_recovery: date | None = None
        self.first_recovery_ord = 0
        self.last_recovery: date | None = None
        self.longest = 0
        self.recoveries = 0
        self.periods: list[dict[str, object]] = []
        self.profit_days = 0
        self.flat_days = 0
        self.loss_days = 0
        # 0 = None, 1 = profit, 2 = flat, 3 = loss
        self.previous_state = 2 if opening_value > 0 else 0
        self.profit_start: date | None = None
        self.profit_start_ord = 0
        self.longest_profit = 0

    @property
    def time_days(self) -> dict[str, int]:
        return {"profit": self.profit_days, "flat": self.flat_days, "loss": self.loss_days}

    def contribute(self, day: date, amount: Decimal, base: Decimal, supplement: Decimal, saved: Decimal) -> None:
        if saved:
            self.saved += float(saved)
        amt_f = float(amount)
        if amt_f > self.max_contribution:
            self.max_contribution = amt_f
        if self.keep_details:
            ym = (day.year, day.month)
            month = self.months.get(ym)
            if month is None:
                self.months[ym] = [amount, base, supplement, saved]
                total = amount
            else:
                month[0] += amount
                month[1] += base
                month[2] += supplement
                month[3] += saved
                total = month[0]
            if total > self.max_monthly:
                self.max_monthly = total
        else:
            ym_key = day.year * 12 + day.month
            prev_total = self.month_totals.get(ym_key)
            total = amount if prev_total is None else prev_total + amount
            self.month_totals[ym_key] = total
            if total > self.max_monthly:
                self.max_monthly = total

    def observe(self, day: date, invested: Decimal | float, value: Decimal | float, *, day_ord: int | None = None) -> None:
        ord_now = day_ord if day_ord is not None else day.toordinal()
        inv_f = float(invested)
        val_f = float(value)
        if self.previous_day is not None:
            delta = ord_now - self.previous_ord
            self.capital_days += self.previous_invested * delta
            st = self.previous_state
            if st == 1:
                self.profit_days += delta
            elif st == 2:
                self.flat_days += delta
            elif st == 3:
                self.loss_days += delta
        self.previous_day = day
        self.previous_ord = ord_now
        self.previous_invested = inv_f
        if inv_f <= 0.0:
            self.previous_state = 0
            return
        if self.first_funded is None:
            self.first_funded = day
            self.first_funded_ord = ord_now
        profit_f = val_f - inv_f
        if profit_f < 0.0:
            loss_amt = -profit_f
            if loss_amt > self.max_loss:
                self.max_loss = loss_amt
            loss_pct = loss_amt / inv_f * 100.0
            if loss_pct > self.max_loss_pct:
                self.max_loss_pct = loss_pct

        # 与滚动盈利分类统一按分判定；绝大多数日期远离 ±0.005 边界，快速跳过 Decimal.quantize。
        if profit_f > 0.0050001:
            state = 1
        elif profit_f < -0.0050001:
            state = 3
        else:
            exact_profit = (value - invested) if isinstance(value, Decimal) and isinstance(invested, Decimal) else Decimal(str(profit_f))
            rounded = exact_profit.quantize(_CENT, rounding=ROUND_HALF_UP)
            state = 1 if rounded > 0 else 3 if rounded < 0 else 2

        self.previous_state = state
        if state == 1:
            if self.profit_start is None:
                self.profit_start = day
                self.profit_start_ord = ord_now
            span = ord_now - self.profit_start_ord + 1
            if span > self.longest_profit:
                self.longest_profit = span
        elif self.profit_start is not None:
            span = ord_now - self.profit_start_ord
            if span > self.longest_profit:
                self.longest_profit = span
            self.profit_start = None

        if state == 3:
            if self.loss_start is None:
                self.loss_start = day
                self.loss_start_ord = ord_now
                if self.first_loss is None:
                    self.first_loss = day
                    self.first_loss_ord = ord_now
            span = ord_now - self.loss_start_ord + 1
            if span > self.longest:
                self.longest = span
        elif self.loss_start is not None:
            days = ord_now - self.loss_start_ord
            if days > self.longest:
                self.longest = days
            if self.first_recovery is None:
                self.first_recovery = day
                self.first_recovery_ord = ord_now
            self.last_recovery = day
            self.recoveries += 1
            if self.keep_details:
                self.periods.append(self._period(day, days))
            self.loss_start = None

    def _period(self, recovered: date | None, days: int) -> dict[str, object]:
        return {
            "start_date": self.loss_start.isoformat(),
            "recovery_date": recovered.isoformat() if recovered else None,
            "days": days,
            "ongoing": recovered is None,
        }

    def snapshot(self, day: date, *, details: bool = False, day_ord: int | None = None, iso_map=None) -> dict[str, object]:
        ord_now = day_ord if day_ord is not None else day.toordinal()
        duration = ord_now - self.first_funded_ord if self.first_funded is not None else 0
        current = ord_now - self.loss_start_ord + 1 if self.loss_start is not None else 0
        p_days = self.profit_days
        f_days = self.flat_days
        l_days = self.loss_days
        if self.previous_state != 0:
            extra = ord_now - self.previous_ord + 1
            if self.previous_state == 1:
                p_days += extra
            elif self.previous_state == 2:
                f_days += extra
            else:
                l_days += extra
        observed_days = p_days + f_days + l_days
        cur_profit = ord_now - self.profit_start_ord + 1 if self.profit_start is not None else 0
        if iso_map is not None:
            first_loss_iso = iso_map.get(self.first_loss) if self.first_loss else None
            first_rec_iso = iso_map.get(self.first_recovery) if self.first_recovery else None
            last_rec_iso = iso_map.get(self.last_recovery) if (self.last_recovery and not self.loss_start) else None
            loss_start_iso = iso_map.get(self.loss_start) if self.loss_start else None
        else:
            first_loss_iso = self.first_loss.isoformat() if self.first_loss else None
            first_rec_iso = self.first_recovery.isoformat() if self.first_recovery else None
            last_rec_iso = self.last_recovery.isoformat() if (self.last_recovery and not self.loss_start) else None
            loss_start_iso = self.loss_start.isoformat() if self.loss_start else None
        result: dict[str, object] = {
            "observed_days": observed_days,
            "profit_days": p_days,
            "flat_days": f_days,
            "loss_days": l_days,
            "profit_time_pct": p_days / observed_days * 100.0 if observed_days else None,
            "flat_time_pct": f_days / observed_days * 100.0 if observed_days else None,
            "loss_time_pct": l_days / observed_days * 100.0 if observed_days else None,
            "longest_profit_days": self.longest_profit if self.longest_profit >= cur_profit else cur_profit,
            "max_single_contribution": self.max_contribution,
            "max_monthly_contribution": float(self.max_monthly),
            "saved_contributions": self.saved,
            "capital_days": self.capital_days,
            "funding_days": duration,
            "average_invested_amount": self.capital_days / duration if duration else None,
            "max_loss_amount": self.max_loss,
            "max_loss_pct": self.max_loss_pct,
            "has_loss": self.first_loss is not None,
            "current_loss_days": current,
            "longest_loss_days": self.longest if self.longest >= current else current,
            "recovery_count": self.recoveries,
            "first_loss_date": first_loss_iso,
            "first_recovery_date": first_rec_iso,
            "first_recovery_days": (self.first_recovery_ord - self.first_loss_ord) if self.first_recovery is not None else None,
            "sustained_recovery_date": last_rec_iso,
            "ongoing_loss_start": loss_start_iso,
        }
        if details:
            result["monthly_contributions"] = [
                {
                    "month": f"{y:04d}-{m:02d}",
                    "contribution": float(values[0]),
                    "base_contribution": float(values[1]),
                    "supplemental_contribution": float(values[2]),
                    "saved_contribution": float(values[3]),
                }
                for (y, m), values in sorted(self.months.items())
            ]
            result["loss_periods"] = [*self.periods, *([self._period(None, current)] if self.loss_start else [])]
        return result
