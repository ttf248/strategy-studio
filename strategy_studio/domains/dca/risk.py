"""定投每日时间加权净值的波动率、风险调整收益与尾部风险核算。"""

from __future__ import annotations

from array import array
from datetime import date
from decimal import Decimal
from math import isfinite, sqrt

TRADING_DAYS_PER_YEAR = 252.0
SQRT_252 = sqrt(TRADING_DAYS_PER_YEAR)
MIN_TAIL_SAMPLES = 5


class DcaRiskTracker:
    """增量追踪每日时间加权净值收益率与回撤，支持期末与滚动检查点快照。

    口径约定：
    - 收益率取时间加权日净值变化 r_t = nav_t / nav_{t-1} - 1，剔除注资现金流干扰；
    - 无风险利率默认 Rf = 0%（跨市场多币种通用口径），可按年化百分比传入；
    - 下行波动率采用目标半偏差（MAR = 0，分母为全部有效日收益样本数 N）；
    - VaR / CVaR 采用历史模拟法 95% 置信度，以非负损失百分比表示。
    """

    __slots__ = (
        "rf_annual", "rf_daily", "keep_tail",
        "first_day", "first_day_ord", "first_nav",
        "last_day", "last_day_ord", "last_nav", "previous_nav",
        "count", "sum_r", "sum_r2", "sum_down_r2", "positive_days",
        "max_gain", "max_loss",
        "dd_count", "sum_dd2", "max_dd_pct",
        "peak_nav", "peak_day", "peak_day_ord",
        "max_dd_peak_day", "max_dd_peak_ord", "max_dd_peak_nav",
        "max_dd_recovery_day", "max_dd_recovery_ord",
        "returns",
    )

    def __init__(self, *, risk_free_rate_pct: float = 0.0, keep_tail: bool = True) -> None:
        self.rf_annual = risk_free_rate_pct / 100.0
        self.rf_daily = self.rf_annual / TRADING_DAYS_PER_YEAR
        self.keep_tail = keep_tail
        self.first_day: date | None = None
        self.first_day_ord = 0
        self.first_nav: float | None = None
        self.last_day: date | None = None
        self.last_day_ord = 0
        self.last_nav: float | None = None
        self.previous_nav: float | None = None
        self.count = 0
        self.sum_r = 0.0
        self.sum_r2 = 0.0
        self.sum_down_r2 = 0.0
        self.positive_days = 0
        self.max_gain: float | None = None
        self.max_loss: float | None = None
        self.dd_count = 0
        self.sum_dd2 = 0.0
        self.max_dd_pct = 0.0
        self.peak_nav = 1.0
        self.peak_day: date | None = None
        self.peak_day_ord = 0
        self.max_dd_peak_day: date | None = None
        self.max_dd_peak_ord = 0
        self.max_dd_peak_nav: float | None = None
        self.max_dd_recovery_day: date | None = None
        self.max_dd_recovery_ord = 0
        self.returns = array("d") if keep_tail else None

    def observe(self, day: date, *, invested: Decimal | float, nav: Decimal | float, day_ord: int | None = None) -> None:
        if invested <= 0:
            return
        nav_f = float(nav)
        if not isfinite(nav_f) or nav_f <= 0.0:
            return
        self.observe_fast(day, day_ord if day_ord is not None else day.toordinal(), nav_f)

    def observe_fast(self, day: date, ord_now: int, nav_f: float) -> None:
        if self.first_day is None:
            self.first_day = day
            self.first_day_ord = ord_now
            self.first_nav = nav_f
            self.peak_nav = nav_f
            self.peak_day = day
            self.peak_day_ord = ord_now
        else:
            prev = self.previous_nav
            if prev is not None and prev > 0.0:
                ret = nav_f / prev - 1.0
                self.count += 1
                self.sum_r += ret
                self.sum_r2 += ret * ret
                if ret < 0.0:
                    self.sum_down_r2 += ret * ret
                elif self.keep_tail and ret > 0.0:
                    self.positive_days += 1
                if self.keep_tail:
                    if self.max_gain is None or ret > self.max_gain:
                        self.max_gain = ret
                    if self.max_loss is None or ret < self.max_loss:
                        self.max_loss = ret
                    if self.returns is not None:
                        self.returns.append(ret)

        if nav_f > self.peak_nav:
            self.peak_nav = nav_f
            if self.keep_tail:
                self.peak_day = day
                self.peak_day_ord = ord_now
            dd_pct = 0.0
        else:
            dd_pct = (1.0 - nav_f / self.peak_nav) * 100.0 if self.peak_nav > 0.0 else 0.0
            if dd_pct < 0.0:
                dd_pct = 0.0
        self.dd_count += 1
        self.sum_dd2 += dd_pct * dd_pct
        if dd_pct > self.max_dd_pct:
            self.max_dd_pct = dd_pct
            if self.keep_tail:
                self.max_dd_peak_day = self.peak_day
                self.max_dd_peak_ord = self.peak_day_ord
                self.max_dd_peak_nav = self.peak_nav
                self.max_dd_recovery_day = None
                self.max_dd_recovery_ord = 0
        elif (
            self.keep_tail
            and self.max_dd_peak_nav is not None
            and self.max_dd_recovery_day is None
            and nav_f >= self.max_dd_peak_nav
        ):
            self.max_dd_recovery_day = day
            self.max_dd_recovery_ord = ord_now

        self.previous_nav = nav_f
        self.last_day = day
        self.last_day_ord = ord_now
        self.last_nav = nav_f

    def snapshot(self, *, include_tail: bool = True, compact: bool = False) -> dict[str, float | int | None] | None:
        if self.first_day is None or self.last_day is None or self.first_nav is None or self.last_nav is None:
            return None

        twrr_ann_pct: float | None = None
        span_days = self.last_day_ord - self.first_day_ord
        if span_days > 0 and self.first_nav > 0 and self.last_nav > 0:
            ratio = self.last_nav / self.first_nav
            twrr_ann_pct = (pow(ratio, 365.0 / span_days) - 1.0) * 100.0
            if not isfinite(twrr_ann_pct):
                twrr_ann_pct = None

        ann_vol_pct: float | None = None
        down_vol_pct: float | None = None
        sharpe: float | None = None
        sortino: float | None = None
        if self.count >= 2:
            mean_r = self.sum_r / self.count
            variance = max(0.0, (self.sum_r2 - self.count * mean_r * mean_r) / (self.count - 1))
            daily_std = sqrt(variance)
            ann_vol_pct = daily_std * SQRT_252 * 100.0

            down_daily = sqrt(max(0.0, self.sum_down_r2 / self.count))
            down_vol_pct = down_daily * SQRT_252 * 100.0

            excess_daily = mean_r - self.rf_daily
            if daily_std > 1e-12:
                sharpe = excess_daily / daily_std * SQRT_252
            if down_daily > 1e-12:
                sortino = excess_daily / down_daily * SQRT_252

        calmar: float | None = None
        if twrr_ann_pct is not None and self.max_dd_pct > 1e-9:
            calmar = twrr_ann_pct / self.max_dd_pct

        ulcer_index = sqrt(self.sum_dd2 / self.dd_count) if self.dd_count > 0 else 0.0

        if compact:
            return {
                "annualized_volatility_pct": round(ann_vol_pct, 4) if ann_vol_pct is not None else None,
                "downside_volatility_pct": round(down_vol_pct, 4) if down_vol_pct is not None else None,
                "sharpe_ratio": round(sharpe, 4) if sharpe is not None else None,
                "sortino_ratio": round(sortino, 4) if sortino is not None else None,
                "calmar_ratio": round(calmar, 4) if calmar is not None else None,
                "ulcer_index": round(ulcer_index, 4),
            }

        var_95_pct: float | None = None
        cvar_95_pct: float | None = None
        if include_tail and self.returns is not None and len(self.returns) >= MIN_TAIL_SAMPLES:
            ordered = sorted(self.returns)
            # 5% 左尾分位索引（至少 1 个尾部样本）
            tail_count = max(1, int(len(ordered) * 0.05))
            cutoff = ordered[tail_count - 1]
            tail_values = ordered[:tail_count]
            var_95_pct = max(0.0, -cutoff * 100.0)
            cvar_95_pct = max(0.0, -(sum(tail_values) / len(tail_values)) * 100.0)

        recovery_days: int | None = None
        if self.max_dd_peak_day is not None and self.max_dd_recovery_day is not None:
            recovery_days = self.max_dd_recovery_ord - self.max_dd_peak_ord

        return {
            "trading_days": self.count,
            "twrr_annualized_pct": round(twrr_ann_pct, 4) if twrr_ann_pct is not None else None,
            "annualized_volatility_pct": round(ann_vol_pct, 4) if ann_vol_pct is not None else None,
            "downside_volatility_pct": round(down_vol_pct, 4) if down_vol_pct is not None else None,
            "sharpe_ratio": round(sharpe, 4) if sharpe is not None else None,
            "sortino_ratio": round(sortino, 4) if sortino is not None else None,
            "calmar_ratio": round(calmar, 4) if calmar is not None else None,
            "ulcer_index": round(ulcer_index, 4),
            "var_95_pct": round(var_95_pct, 4) if var_95_pct is not None else None,
            "cvar_95_pct": round(cvar_95_pct, 4) if cvar_95_pct is not None else None,
            "positive_day_ratio_pct": round(self.positive_days / self.count * 100.0, 4) if self.count else None,
            "max_daily_gain_pct": round(self.max_gain * 100.0, 4) if self.max_gain is not None else None,
            "max_daily_loss_pct": round(self.max_loss * 100.0, 4) if self.max_loss is not None else None,
            "max_drawdown_recovery_days": recovery_days,
        }
