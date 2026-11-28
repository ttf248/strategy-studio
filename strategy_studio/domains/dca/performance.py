"""历史定投每日收盘收益极值及最大净值回撤过程。"""

from decimal import Decimal


class DcaPerformanceTracker:
    def __init__(self):
        self.extremes = {}
        self.peak_nav = Decimal(1)
        self.peak_date = None
        self.drawdown = None
        self.drawdown_peak = None

    def observe(self, day, *, invested, value, nav):
        if invested <= 0:
            return
        day = day.isoformat()
        profit = value - invested
        point = dict(date=day, return_pct=(value / invested - 1) * 100,
                     profit=profit, invested_amount=invested)
        for name, field, highest in (("highest_return", "return_pct", True),
                                     ("lowest_return", "return_pct", False),
                                     ("highest_profit", "profit", True),
                                     ("lowest_profit", "profit", False)):
            prior = self.extremes.get(name)
            if prior is None or (point[field] > prior[field] if highest else point[field] < prior[field]):
                self.extremes[name] = point
        if self.peak_date is None:
            self.peak_date = day
        if nav > self.peak_nav:
            self.peak_nav, self.peak_date = nav, day
        decline = (1 - nav / self.peak_nav) * 100
        if decline > 0 and (self.drawdown is None or decline > self.drawdown["drawdown_pct"]):
            self.drawdown = dict(drawdown_pct=decline, peak_date=self.peak_date,
                                 trough_date=day, recovery_date=None)
            self.drawdown_peak = self.peak_nav
        if self.drawdown and self.drawdown["recovery_date"] is None and nav >= self.drawdown_peak:
            self.drawdown["recovery_date"] = day

    def summary(self):
        if not self.extremes:
            return None
        def serialize(point):
            return {key: float(value) if isinstance(value, Decimal) else value for key, value in point.items()}
        return {**{key: serialize(point) for key, point in self.extremes.items()},
                "max_drawdown": serialize(self.drawdown) if self.drawdown else None}
