"""信号段查询筛选、时间窗口及市场口径。"""
from __future__ import annotations

from strategy_studio.domains.signals.calculation import get_signal_definition
from datetime import date, datetime, timedelta
import pandas as pd
from sqlalchemy import case, select, exists, func
from sqlalchemy.orm import Session
from strategy_studio.persistence.models import (
    Instrument,
    MarketDataSeries,
    MarketDataSignalSegment,
    SymbolPool,
    SymbolPoolMember,
)

_SIGNAL_SEGMENT_MARKET_LABELS = {
    "US": "美股",
    "HK": "港股",
    "CN": "A股",
    "JP": "日股",
}

_SIGNAL_SEGMENT_MARKET_CURRENCIES = {
    "US": "USD",
    "HK": "HKD",
    "CN": "CNY",
    "JP": "JPY",
}

_RECENT_SEGMENT_SORT_FIELDS = {
    "since_ret", "direction_return", "max_gain", "max_drawdown", "start_time", "end_time", "holding_days",
    "benchmark_return", "best_return", "worst_return", "win_rate", "expectancy", "profit_factor", "asset_delta",
}

_RECENT_SEGMENT_SORT_ORDERS = {"asc", "desc"}

def _normalize_recent_segment_sort(sort_by: str | None, sort_order: str | None) -> tuple[str, str]:
    normalized_sort_by = str(sort_by or "start_time").strip().lower()
    normalized_sort_order = str(sort_order or "desc").strip().lower()
    if normalized_sort_by not in _RECENT_SEGMENT_SORT_FIELDS:
        raise ValueError(f"不支持的信号闭环排序字段：{sort_by}")
    if normalized_sort_order not in _RECENT_SEGMENT_SORT_ORDERS:
        raise ValueError(f"不支持的信号闭环排序方向：{sort_order}")
    return normalized_sort_by, normalized_sort_order

def _normalize_recent_segment_market(market: str | None) -> str:
    normalized = str(market or "").strip().upper()
    if not normalized:
        return ""
    if normalized in {"SH", "SZ", "BJ", "CN"}:
        return "CN"
    if normalized == "T":
        return "JP"
    if normalized not in _SIGNAL_SEGMENT_MARKET_LABELS:
        raise ValueError(f"不支持的市场筛选：{market}")
    return normalized

def _normalize_recent_segment_direction(direction: str | None) -> str:
    """方向筛选规范化：all / buy / sell；非法值抛 ValueError。"""

    normalized = str(direction or "all").strip().lower()
    if normalized in {"", "all"}:
        return "all"
    if normalized in {"buy", "long"}:
        return "buy"
    if normalized in {"sell", "short"}:
        return "sell"
    raise ValueError(f"不支持的方向筛选：{direction}")

def _resolve_recent_segment_time_window(
    *,
    days: int,
    start_year: int | None,
    end_year: int | None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, object]:
    """决定闭环信号查询的时间窗。

    优先级：
      1. ``start_date`` / ``end_date`` 任一存在 → 日期窗口（mode="date_range"），
         精度到日；端点取 ``[start_date, end_date + 1 day)``，保持原有
         左闭右开语义，不漏掉 end_date 当天闭环。
      2. ``start_year`` / ``end_year`` 任一存在 → 年份窗口（mode="year_range"），
         保留给 K 线面板等老调用方继续用。
      3. 否则 → ``days`` 滚动窗口（mode="rolling_days"）。

    返回：
      - mode: "date_range" | "year_range" | "rolling_days"
      - cutoff_start: datetime，左闭右开窗口的起点
      - cutoff_end: datetime | None，窗口的右端（None 表示开放）
      - label: dict[str, int | str]，用于回传到前端
        （start_date/end_date / start_year/end_year / days）
    """

    has_date = bool(start_date) or bool(end_date)
    has_year = start_year is not None or end_year is not None
    # 上限放宽到 3650（≈10 年），配合 signals 工具栏新增的 1/3/5/10 年滚动窗口选项；
    # 仍保留最小值 1，避免负数或 0 导致 ``pd.Timedelta`` 越界。
    safe_days = min(max(int(days), 1), 3650)
    if has_date:
        try:
            parsed_start = date.fromisoformat(str(start_date)) if start_date else None
        except ValueError as exc:
            raise ValueError(f"开始日期格式错误，应为 YYYY-MM-DD：{start_date}") from exc
        try:
            parsed_end = date.fromisoformat(str(end_date)) if end_date else None
        except ValueError as exc:
            raise ValueError(f"结束日期格式错误，应为 YYYY-MM-DD：{end_date}") from exc
        today = datetime.now().date()
        min_allowed = date(2000, 1, 1)
        # 与 year_range 的「单年窗口」语义保持一致：只给 start_date 时，
        # end_date 默认等于 start_date（单日窗口），让用户后续可以单独调整一端。
        resolved_start_date = parsed_start or parsed_end or (today - timedelta(days=365))
        resolved_end_date = parsed_end or parsed_start
        if resolved_start_date > today:
            raise ValueError(f"开始日期不能晚于今天 {today.isoformat()}：{resolved_start_date.isoformat()}")
        if resolved_start_date < min_allowed:
            raise ValueError(f"开始日期不能早于 {min_allowed.isoformat()}：{resolved_start_date.isoformat()}")
        if resolved_end_date < resolved_start_date:
            raise ValueError(
                f"结束日期 {resolved_end_date.isoformat()} 不能早于开始日期 {resolved_start_date.isoformat()}"
            )
        cutoff_start = datetime(resolved_start_date.year, resolved_start_date.month, resolved_start_date.day)
        # 右端开区间取到 end_date 的下一天 00:00，避免漏掉 end_date 当天的段。
        cutoff_end = datetime(resolved_end_date.year, resolved_end_date.month, resolved_end_date.day) + timedelta(days=1)
        return {
            "mode": "date_range",
            "cutoff_start": cutoff_start,
            "cutoff_end": cutoff_end,
            "label": {
                "start_date": resolved_start_date.isoformat(),
                "end_date": resolved_end_date.isoformat(),
            },
        }
    if has_year:
        today_year = pd.Timestamp(datetime.now().date()).year
        default_start_year = today_year - 5
        resolved_start = int(start_year) if start_year is not None else int(end_year) if end_year is not None else default_start_year
        resolved_end = int(end_year) if end_year is not None else resolved_start
        if resolved_start > today_year:
            raise ValueError(f"开始年份不能晚于当前年份 {today_year}：{resolved_start}")
        if resolved_end < resolved_start:
            raise ValueError(f"结束年份 {resolved_end} 不能早于开始年份 {resolved_start}")
        cutoff_start = datetime(resolved_start, 1, 1)
        # 右端开区间取到下一年的 1 月 1 日，避免漏掉 end_year 年内整段闭环。
        cutoff_end = datetime(resolved_end + 1, 1, 1)
        return {
            "mode": "year_range",
            "cutoff_start": cutoff_start,
            "cutoff_end": cutoff_end,
            "label": {"start_year": resolved_start, "end_year": resolved_end},
        }
    cutoff_start = pd.Timestamp(datetime.now().date()).to_pydatetime() - pd.Timedelta(days=safe_days - 1)
    return {
        "mode": "rolling_days",
        "cutoff_start": cutoff_start,
        "cutoff_end": None,
        "label": {"days": safe_days},
    }

def _normalize_recent_segment_symbol_pool(session: Session, symbol_pool: str | None) -> str:
    normalized = str(symbol_pool or "").strip()
    if not normalized:
        return ""
    exists = session.execute(
        select(SymbolPool.id)
        .where(SymbolPool.pool_key == normalized)
        .where(SymbolPool.is_active.is_(True))
        .limit(1)
    ).scalar_one_or_none()
    if exists is None:
        raise ValueError(f"不支持的合约池筛选：{symbol_pool}")
    return normalized

def _build_recent_segment_symbol_pool_options(session: Session) -> list[dict[str, object]]:
    pools = session.execute(
        select(SymbolPool, func.count(SymbolPoolMember.id))
        .outerjoin(SymbolPoolMember, SymbolPoolMember.pool_id == SymbolPool.id)
        .where(SymbolPool.is_active.is_(True))
        .group_by(SymbolPool.id)
        .order_by(SymbolPool.pool_key.asc())
    ).all()
    return [
        {
            "key": pool.pool_key,
            "label": pool.name,
            "symbol_count": int(member_count),
            "market_code": pool.market_code or "",
            "is_default": bool((pool.metadata_json or {}).get("default")),
        }
        for pool, member_count in pools
    ]

def _resolve_recent_segment_market(series: MarketDataSeries, instrument: Instrument) -> str:
    raw_market = str(series.market or "").strip().upper()
    if raw_market in {"US", "HK", "CN", "JP"}:
        return raw_market
    symbol = str(instrument.symbol or "").strip().upper()
    exchange = str(instrument.exchange or "").strip().upper()
    if symbol.endswith(".HK") or exchange in {"HKG", "HK"}:
        return "HK"
    if symbol.endswith((".SS", ".SZ")) or exchange in {"SH", "SZ", "SSE", "SZSE", "BJ"}:
        return "CN"
    if symbol.endswith(".T") or exchange in {"T", "TYO", "JP"}:
        return "JP"
    return "US"

def _resolve_recent_segment_currency(series: MarketDataSeries, market_code: str) -> str:
    normalized = str(series.currency or "").strip().upper()
    if normalized:
        return normalized
    return _SIGNAL_SEGMENT_MARKET_CURRENCIES.get(str(market_code or "").strip().upper(), "")

def _recent_segment_market_sql_expr():
    """SQL 版市场推断，保持与 Python 序列化同一口径。"""

    series_market = func.upper(func.coalesce(MarketDataSeries.market, ""))
    symbol = func.upper(func.coalesce(Instrument.symbol, ""))
    exchange = func.upper(func.coalesce(Instrument.exchange, ""))
    return case(
        (series_market.in_(("US", "HK", "CN", "JP")), series_market),
        (symbol.like("%.HK"), "HK"),
        (exchange.in_(("HKG", "HK")), "HK"),
        (symbol.like("%.SS"), "CN"),
        (symbol.like("%.SZ"), "CN"),
        (exchange.in_(("SH", "SZ", "SSE", "SZSE", "BJ")), "CN"),
        (symbol.like("%.T"), "JP"),
        (exchange.in_(("T", "TYO", "JP")), "JP"),
        else_="US",
    )

def _signal_segment_holding_days_sql_expr(session: Session):
    """跨数据库计算信号段持仓天数。"""

    dialect_name = session.get_bind().dialect.name if session.get_bind() is not None else ""
    if dialect_name == "sqlite":
        return case(
            (MarketDataSignalSegment.end_time.is_(None), None),
            else_=func.julianday(MarketDataSignalSegment.end_time) - func.julianday(MarketDataSignalSegment.start_time),
        )
    return case(
        (MarketDataSignalSegment.end_time.is_(None), None),
        else_=func.date(MarketDataSignalSegment.end_time) - func.date(MarketDataSignalSegment.start_time),
    )

def _entry_event_type_for_segment(*, signal_key: str, signal: int) -> str:
    definition = get_signal_definition(str(signal_key))
    if signal == 1:
        return definition.event_types[0] if definition.event_types else ""
    return definition.event_types[1] if len(definition.event_types) > 1 else ""

def _optional_rounded(value: object, digits: int) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)

def _recent_segment_currency_sql_expr():
    series_currency = func.upper(func.coalesce(MarketDataSeries.currency, ""))
    market_expr = _recent_segment_market_sql_expr()
    return case(
        (series_currency != "", series_currency),
        (market_expr == "US", "USD"),
        (market_expr == "HK", "HKD"),
        (market_expr == "CN", "CNY"),
        (market_expr == "JP", "JPY"),
        else_="",
    )

def pd_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    return pd.Timestamp(value).to_pydatetime()
