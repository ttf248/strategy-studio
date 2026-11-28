"""每日收盘清仓估算与盈利窗口；只观察原账户，不改变买入计划或模拟实际成交。"""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal(".01")


class DcaExitTracker:
    def __init__(self, *, fee_rate_bps, minimum_fee, slippage_bps, keep_details):
        self.fee_rate = Decimal(str(fee_rate_bps)) / 10000
        self.minimum_fee = Decimal(str(minimum_fee))
        self.slippage = Decimal(str(slippage_bps)) / 10000
        self.keep_details = keep_details
        self.first = self.first_rebound = self.best = self.latest = None
        self.window = None
        self.windows = []
        self.has_loss = False
        self.window_count = self.rebound_count = self.profitable_days = self.longest = 0
        self.previous_day = None

    def observe(self, day, *, invested, units, price, cash):
        if invested <= 0:
            return None
        market_value = units * price
        proceeds = (market_value * (1 - self.slippage)).quantize(CENT, rounding=ROUND_HALF_UP)
        fee = max(proceeds * self.fee_rate, self.minimum_fee).quantize(CENT, rounding=ROUND_HALF_UP) if units > 0 else Decimal(0)
        liquidation = proceeds - fee + cash
        profit = (liquidation - invested).quantize(CENT, rounding=ROUND_HALF_UP)
        quote = {"date": day.isoformat(), "invested_amount": float(invested),
            "estimated_exit_value": float(liquidation.quantize(CENT, rounding=ROUND_HALF_UP)),
            "estimated_sell_fee": float(fee),
            "estimated_slippage_cost": float((market_value - proceeds).quantize(CENT, rounding=ROUND_HALF_UP)),
            "net_profit": float(profit), "net_return_pct": float(profit / invested * 100),
            "gross_profit": float((market_value + cash - invested).quantize(CENT, rounding=ROUND_HALF_UP))}
        if self.window:
            self.profitable_days += (day - self.previous_day).days
        if profit > 0:
            self.first = self.first or quote
            if not self.window:
                self.window_count += 1
                self.rebound_count += int(self.has_loss)
                self.first_rebound = self.first_rebound or (quote if self.has_loss else None)
                self.window = {"start_date": day, "after_loss": self.has_loss, "entry": quote, "peak": quote, "last": quote}
            if quote["net_return_pct"] > self.window["peak"]["net_return_pct"]:
                self.window["peak"] = quote
            self.window["last"] = quote
        elif self.window:
            record = self._window(day - timedelta(days=1), closed_on=day)
            self.longest = max(self.longest, record["days"])
            if self.keep_details:
                self.windows.append(record)
            self.window = None
        self.has_loss = self.has_loss or profit < 0
        if self.best is None or quote["net_return_pct"] > self.best["net_return_pct"]:
            self.best = quote
        self.latest, self.previous_day = quote, day
        return quote

    def _window(self, end, *, closed_on=None):
        return {"start_date": self.window["start_date"].isoformat(), "end_date": end.isoformat(),
            "last_profitable_date": self.window["last"]["date"],
            "closed_on": closed_on.isoformat() if closed_on else None, "ongoing": closed_on is None,
            "days": (end - self.window["start_date"]).days + 1,
            "after_loss": self.window["after_loss"], "entry": self.window["entry"], "peak": self.window["peak"], "last": self.window["last"]}

    def summary(self, day):
        current_days = (day - self.window["start_date"]).days + 1 if self.window else 0
        return {"first_profitable_exit": self.first, "first_rebound_exit": self.first_rebound,
            "best_exit": self.best, "latest_exit": self.latest,
            "profitable_window_count": self.window_count, "rebound_window_count": self.rebound_count,
            "profitable_exit_days": self.profitable_days + ((day - self.previous_day).days + 1 if self.window else 0),
            "longest_profitable_window_days": max(self.longest, current_days),
            "ended_in_loss_after_profit": bool(self.first and self.latest and self.latest["net_profit"] < 0)}

    def details(self, day):
        return [*self.windows, *([self._window(day)] if self.window else [])]
