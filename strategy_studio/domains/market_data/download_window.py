"""Yahoo下载窗口与审计时间规则。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import pandas as pd
from strategy_studio.domains.market_data.adapters.yahoo import is_intraday_interval

_INTRADAY_FALLBACK_PERIODS = {"15m": "60d", "1m": "7d"}

@dataclass(frozen=True)
class YahooDownloadWindow:
    """单个标的的 Yahoo 下载窗口。"""

    mode: str
    period: str | None
    start_date: str | None
    end_date: str | None
    last_local_bar_time: datetime | None
    overlap_days: int
    fallback_reason: str = ""

    def to_summary(self) -> dict[str, object]:
        return {
            "download_mode": self.mode,
            "period": self.period or "",
            "start_date": self.start_date or "",
            "end_date": self.end_date or "",
            "last_local_bar_time": self.last_local_bar_time.isoformat(sep=" ") if self.last_local_bar_time else "",
            "overlap_days": self.overlap_days,
            "fallback_reason": self.fallback_reason,
        }

def _parse_yahoo_audit_timestamp(value: object) -> datetime | None:
    if not value:
        return None
    try:
        timestamp = pd.Timestamp(str(value))
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(UTC)
        return timestamp.to_pydatetime().astimezone(UTC)
    except (TypeError, ValueError):
        return None

def _default_period_for_interval(interval: str, requested_period: str | None) -> str | None:
    normalized_interval = (interval or "1d").strip().lower() or "1d"
    if normalized_interval == "1d":
        return "max"
    if normalized_interval in _INTRADAY_FALLBACK_PERIODS:
        return _INTRADAY_FALLBACK_PERIODS[normalized_interval]
    if requested_period:
        return requested_period
    if is_intraday_interval(normalized_interval):
        return "60d"
    return "max"

def _build_yahoo_download_window(
    *,
    interval: str,
    last_local_bar_time: datetime | None,
    requested_period: str | None,
    force: bool,
    daily_overlap_days: int = 5,
    daily_action_lookback_days: int = 45,
    daily_audit_interval_days: int = 31,
    daily_schema_current: bool = True,
    last_full_audit_at: datetime | None = None,
    now: datetime | None = None,
) -> YahooDownloadWindow:
    """日线在审计有效期内回看行情重叠与公司行动窗口的较大值。

    首次建库、强制下载、复权结构升级及审计到期时请求完整窗口。
    同日重复执行仍由处理成功水位跳过。
    """

    normalized_interval = (interval or "1d").strip().lower() or "1d"
    if normalized_interval == "1d" and last_local_bar_time is not None and not force:
        audit_due = (
            not daily_schema_current
            or last_full_audit_at is None
            or ((now or datetime.now(UTC)) - last_full_audit_at).days >= daily_audit_interval_days
        )
        if not audit_due:
            effective_overlap_days = max(daily_overlap_days, daily_action_lookback_days)
            start = (last_local_bar_time - timedelta(days=effective_overlap_days)).strftime("%Y-%m-%d")
            return YahooDownloadWindow(
                mode="incremental_actions",
                period=None,
                start_date=start,
                end_date=None,
                last_local_bar_time=last_local_bar_time,
                overlap_days=effective_overlap_days,
            )
    fallback_period = _default_period_for_interval(normalized_interval, requested_period)
    return YahooDownloadWindow(
        mode="full_period",
        period=fallback_period,
        start_date=None,
        end_date=None,
        last_local_bar_time=last_local_bar_time,
        overlap_days=0,
    )
