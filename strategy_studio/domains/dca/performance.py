"""历史定投每日收盘收益极值及最大净值回撤过程。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal


class DcaPerformanceTracker:
    __slots__ = (
        "has_sample",
        "hr_val", "hr_day", "hr_profit", "hr_inv",
        "lr_val", "lr_day", "lr_profit", "lr_inv",
        "hp_val", "hp_day", "hp_ret", "hp_inv",
        "lp_val", "lp_day", "lp_ret", "lp_inv",
        "peak_nav", "peak_date", "peak_nav_dec",
        "dd_pct", "dd_peak_date", "dd_trough_date", "dd_recovery_date", "dd_peak_nav",
        "dd_pct_exact",
    )

    def __init__(self) -> None:
        self.has_sample = False
        self.hr_val = self.lr_val = self.hp_val = self.lp_val = 0.0
        self.hr_profit = self.lr_profit = self.hp_ret = self.lp_ret = 0.0
        self.hr_inv = self.lr_inv = self.hp_inv = self.lp_inv = 0.0
        self.hr_day: date | None = None
        self.lr_day: date | None = None
        self.hp_day: date | None = None
        self.lp_day: date | None = None
        self.peak_nav = 1.0
        self.peak_date: date | None = None
        self.peak_nav_dec: Decimal | None = Decimal(1)
        self.dd_pct = 0.0
        self.dd_peak_date: date | None = None
        self.dd_trough_date: date | None = None
        self.dd_recovery_date: date | None = None
        self.dd_peak_nav = 0.0
        self.dd_pct_exact: float | None = None

    def observe(self, day: date, *, invested: Decimal | float, value: Decimal | float, nav: Decimal | float) -> None:
        inv_f = float(invested)
        if inv_f <= 0.0:
            return
        val_f = float(value)
        nav_f = float(nav)
        if isinstance(nav, Decimal) and self.peak_nav_dec is not None:
            if not self.has_sample:
                self.peak_date = day
            if nav > self.peak_nav_dec:
                self.peak_nav_dec = nav
            prev_dd = self.dd_pct
            self.observe_fast(day, inv_f, val_f, nav_f)
            if self.dd_pct > prev_dd:
                self.dd_pct_exact = float((Decimal(1) - nav / self.peak_nav_dec) * Decimal(100))
        else:
            self.peak_nav_dec = None
            self.observe_fast(day, inv_f, val_f, nav_f)

    def observe_fast(self, day: date, inv_f: float, val_f: float, nav_f: float) -> None:
        if inv_f <= 0.0:
            return
        profit = val_f - inv_f
        ret = profit / inv_f * 100.0
        if not self.has_sample:
            self.has_sample = True
            self.hr_val = self.lr_val = self.hp_ret = self.lp_ret = ret
            self.hp_val = self.lp_val = self.hr_profit = self.lr_profit = profit
            self.hr_inv = self.lr_inv = self.hp_inv = self.lp_inv = inv_f
            self.hr_day = self.lr_day = self.hp_day = self.lp_day = day
            self.peak_date = day
        else:
            if ret > self.hr_val:
                self.hr_val, self.hr_day, self.hr_profit, self.hr_inv = ret, day, profit, inv_f
            elif ret < self.lr_val:
                self.lr_val, self.lr_day, self.lr_profit, self.lr_inv = ret, day, profit, inv_f
            if profit > self.hp_val:
                self.hp_val, self.hp_day, self.hp_ret, self.hp_inv = profit, day, ret, inv_f
            elif profit < self.lp_val:
                self.lp_val, self.lp_day, self.lp_ret, self.lp_inv = profit, day, ret, inv_f

        if nav_f > self.peak_nav:
            self.peak_nav = nav_f
            self.peak_date = day
        decline = (1.0 - nav_f / self.peak_nav) * 100.0
        if decline > self.dd_pct:
            self.dd_pct = decline
            self.dd_pct_exact = None
            self.dd_peak_date = self.peak_date
            self.dd_trough_date = day
            self.dd_recovery_date = None
            self.dd_peak_nav = self.peak_nav
        elif self.dd_pct > 0.0 and self.dd_recovery_date is None and nav_f >= self.dd_peak_nav:
            self.dd_recovery_date = day

    def summary(self, iso_map=None) -> dict[str, object] | None:
        if not self.has_sample:
            return None
        if iso_map is not None:
            hr_iso = iso_map[self.hr_day]
            lr_iso = iso_map[self.lr_day]
            hp_iso = iso_map[self.hp_day]
            lp_iso = iso_map[self.lp_day]
            dd = (
                {
                    "drawdown_pct": self.dd_pct_exact if self.dd_pct_exact is not None else self.dd_pct,
                    "peak_date": iso_map[self.dd_peak_date],
                    "trough_date": iso_map[self.dd_trough_date],
                    "recovery_date": iso_map[self.dd_recovery_date] if self.dd_recovery_date else None,
                }
                if self.dd_pct > 0.0
                else None
            )
        else:
            hr_iso = self.hr_day.isoformat()
            lr_iso = self.lr_day.isoformat()
            hp_iso = self.hp_day.isoformat()
            lp_iso = self.lp_day.isoformat()
            dd = (
                {
                    "drawdown_pct": self.dd_pct_exact if self.dd_pct_exact is not None else self.dd_pct,
                    "peak_date": self.dd_peak_date.isoformat(),
                    "trough_date": self.dd_trough_date.isoformat(),
                    "recovery_date": self.dd_recovery_date.isoformat() if self.dd_recovery_date else None,
                }
                if self.dd_pct > 0.0
                else None
            )
        return {
            "highest_return": {
                "date": hr_iso,
                "return_pct": self.hr_val,
                "profit": self.hr_profit,
                "invested_amount": self.hr_inv,
            },
            "lowest_return": {
                "date": lr_iso,
                "return_pct": self.lr_val,
                "profit": self.lr_profit,
                "invested_amount": self.lr_inv,
            },
            "highest_profit": {
                "date": hp_iso,
                "return_pct": self.hp_ret,
                "profit": self.hp_val,
                "invested_amount": self.hp_inv,
            },
            "lowest_profit": {
                "date": lp_iso,
                "return_pct": self.lp_ret,
                "profit": self.lp_val,
                "invested_amount": self.lp_inv,
            },
            "max_drawdown": dd,
        }
