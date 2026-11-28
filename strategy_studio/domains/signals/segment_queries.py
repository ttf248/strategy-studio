"""事实信号段筛选、分页、统计及交易明细查询。"""
from __future__ import annotations

from strategy_studio.domains.signals.segment_statistics import _pick_recent_signal_segment_top_symbols
from strategy_studio.domains.signals.segment_statistics import (
    _build_recent_signal_segment_summary,
    _build_recent_signal_segment_symbol_summary_map,
    _build_segment_calculation_details,
    _build_symbol_asset_delta_map,
    _build_trade_records,
    _filter_items_by_capital_limit,
    _segment_direction_return,
    _serialize_recent_signal_segment_row,
    _single_asset_delta_summary,
    _sort_recent_signal_segments,
)
from strategy_studio.domains.signals.query_parameters import (
    _SIGNAL_SEGMENT_MARKET_LABELS,
    _build_recent_segment_symbol_pool_options,
    _entry_event_type_for_segment,
    _normalize_recent_segment_direction,
    _normalize_recent_segment_market,
    _normalize_recent_segment_sort,
    _normalize_recent_segment_symbol_pool,
    _optional_rounded,
    _recent_segment_currency_sql_expr,
    _recent_segment_market_sql_expr,
    _resolve_recent_segment_market,
    _resolve_recent_segment_time_window,
    _signal_segment_holding_days_sql_expr,
)
from strategy_studio.domains.signals.query_cache import (
    _recent_segments_dataset_cache,
    list_signal_definitions,
)
from strategy_studio.domains.signals.calculation import _jsonable_number, get_signal_definition
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Callable
from sqlalchemy import case, select, func
from sqlalchemy.orm import Session, aliased, Load
from strategy_studio.core.research_prices import RESEARCH_PRINCIPAL
from strategy_studio.core.period_returns import period_return
from strategy_studio.persistence.models import (
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalSegment,
    SymbolPool,
    SymbolPoolMember,
)
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol
from strategy_studio.domains.symbols.service import ensure_fixed_symbol_pools

def _attach_calc_details_to_item(
    item: dict[str, object],
    *,
    segment: MarketDataSignalSegment,
    latest_bar: MarketDataBar | None,
) -> None:
    """把 ``calculation_details`` 填回到此前关闭了计算的序列化项。

    分页前通常会跳过 ``_build_segment_calculation_details`` 以节省 N 倍开销；
    分页后只对 paged_items 做一次回填，前端 popover 仍能拿到完整字段。
    """

    item["calculation_details"] = _build_segment_calculation_details(
        segment=segment,
        latest_bar=latest_bar,
        direction_return=_segment_direction_return(segment),
    )

def _recent_segment_sql_direction_return() -> "sqlalchemy.sql.expression.ColumnElement":
    """数据库侧的 ``direction_return`` 计算表达式。"""

    return case(
        (MarketDataSignalSegment.since_ret.is_(None), None),
        (MarketDataSignalSegment.signal == 1, MarketDataSignalSegment.since_ret),
        else_=MarketDataSignalSegment.since_ret * -1,
    )

_SQL_SORT_COLUMN_BUILDERS: dict[str, Callable[[], "sqlalchemy.sql.expression.ColumnElement"]] = {
    "since_ret": lambda: MarketDataSignalSegment.since_ret,
    "direction_return": _recent_segment_sql_direction_return,
    "max_gain": lambda: MarketDataSignalSegment.max_gain,
    "max_drawdown": lambda: MarketDataSignalSegment.max_drawdown,
    "start_time": lambda: MarketDataSignalSegment.start_time,
    "end_time": lambda: MarketDataSignalSegment.end_time,
}

_RECENT_SEGMENT_SQL_PUSHABLE_SORTS = {
    "since_ret", "direction_return", "max_gain", "max_drawdown", "start_time", "end_time",
}

_FILTERED_WIN_RATE_OVERLAY_KEYS = frozenset({
    "segment_count",
    "closed_count",
    "open_count",
    "evaluable_count",
    "win_count",
    "loss_count",
    "win_rate_pct",
    "first_segment_start_time",
    "latest_segment_start_time",
    "latest_segment_end_time",
})

_ALL_TIME_SUMMARY_SORTS = frozenset({"best_return", "worst_return", "win_rate", "expectancy", "profit_factor"})

def _can_push_recent_segment_to_sql(
    *,
    lite: bool,
    normalized_market: str,
    min_holding_days: int | None,
    max_holding_days: int | None,
    min_direction_return: float | None,
    max_direction_return: float | None,
    min_win_rate: float | None,
    min_signal_count: int | None,
    event_type: str | None,
    capital_limits: dict[str, float] | None,
    sort_by: str,
) -> bool:
    """判定当前筛选条件下能否走 ``ORDER BY ... LIMIT/OFFSET`` SQL push 路径。"""

    if lite:
        return False
    if normalized_market:
        return False
    if min_holding_days is not None or max_holding_days is not None:
        return False
    if min_direction_return is not None or max_direction_return is not None:
        return False
    # 合约胜率是 symbol-level 聚合后的二次过滤，无法在 SQL 层下推；
    # 强制走 full-fetch，避免分页后胜率被高估。
    if min_win_rate is not None:
        return False
    # 信号出现次数是 symbol-level 聚合后的二次过滤，不能在分页 SQL 中下推。
    if min_signal_count is not None:
        return False
    if event_type:
        return False
    if capital_limits:
        return False
    if sort_by not in _RECENT_SEGMENT_SQL_PUSHABLE_SORTS:
        return False
    return True

def _recent_segment_threshold_symbols(
    rows: Iterable[tuple[str, float | None]],
    *,
    min_win_rate: float | None,
    min_signal_count: int | None,
) -> set[str]:
    counts: dict[str, list[int]] = {}
    for symbol, direction_return in rows:
        count = counts.setdefault(symbol or "未知", [0, 0, 0])
        count[0] += 1
        if direction_return is not None:
            count[1] += 1
            count[2] += int(direction_return > 0)
    return {
        symbol for symbol, (total, evaluable, wins) in counts.items()
        if (min_signal_count is None or total >= int(min_signal_count))
        and (min_win_rate is None or (evaluable and round(wins * 100 / evaluable, 2) >= float(min_win_rate)))
    }

def _prefilter_recent_segment_statement(
    session: Session,
    statement,
    *,
    normalized_market: str,
    min_holding_days: int | None,
    max_holding_days: int | None,
    min_direction_return: float | None,
    max_direction_return: float | None,
    min_win_rate: float | None,
    min_signal_count: int | None,
):
    """用窄行判断窗口合约阈值，只为达标段加载完整 ORM 对象。

    保留未筛选的市场/事件选项。计数顺序和两位小数胜率沿用 Python 口径，
    事件类型、资金限制仍在合约阈值之后应用。
    """
    if min_win_rate is None and min_signal_count is None:
        return statement, None
    latest_bar = statement.column_descriptions[3]["entity"]
    projected = statement.with_only_columns(
        Instrument.symbol, MarketDataSeries.market, Instrument.exchange,
        MarketDataSignalSegment.signal_key, MarketDataSignalSegment.signal, MarketDataSignalSegment.since_ret,
        MarketDataSignalSegment.start_time, MarketDataSignalSegment.end_time,
        latest_bar.bar_time.label("latest_bar_time"),
        maintain_column_froms=True,
    ).order_by(None)
    candidates: list[tuple[str, float | None]] = []
    option_keys: set[tuple[str, str, int]] = set()
    for row in session.execute(projected):
        market = _resolve_recent_segment_market(row, row)
        option_keys.add((market, str(row.signal_key), int(row.signal)))
        if normalized_market and market != normalized_market:
            continue
        end_time = row.end_time or row.latest_bar_time
        holding_days = (end_time.date() - row.start_time.date()).days if end_time and row.start_time else None
        if min_holding_days is not None and (holding_days is None or holding_days < min_holding_days):
            continue
        if max_holding_days is not None and (holding_days is None or holding_days > max_holding_days):
            continue
        direction_return = _segment_direction_return(row)
        if min_direction_return is not None and (direction_return is None or direction_return < min_direction_return):
            continue
        if max_direction_return is not None and (direction_return is None or direction_return > max_direction_return):
            continue
        candidates.append((str(row.symbol or ""), direction_return))
    eligible_symbols = _recent_segment_threshold_symbols(
        candidates, min_win_rate=min_win_rate, min_signal_count=min_signal_count,
    )
    options = []
    for market, signal_key, signal in option_keys:
        events = get_signal_definition(signal_key).event_types
        event_type = events[0] if signal == 1 else events[1] if len(events) > 1 else ""
        options.append({"market": market, "entry_event_type": event_type})
    return statement.where(Instrument.symbol.in_(sorted(eligible_symbols))), options

def _finalize_recent_segment_full_fetch(
    session: Session,
    statement,
    *,
    normalized_signal_keys: list[str],
    normalized_market: str,
    normalized_sort_by: str,
    normalized_sort_order: str,
    safe_page: int,
    safe_page_size: int,
    min_holding_days: int | None,
    max_holding_days: int | None,
    min_direction_return: float | None,
    max_direction_return: float | None,
    min_win_rate: float | None,
    min_signal_count: int | None,
    event_type: str | None,
    capital_limits: dict[str, float] | None,
    lite: bool,
) -> dict[str, object]:
    """执行已构造好的 statement，跑 Python 侧过滤 + 排序 + 分页 + 附加字段。"""

    unfiltered_options = None
    if not lite:
        statement, unfiltered_options = _prefilter_recent_segment_statement(
            session, statement, normalized_market=normalized_market,
            min_holding_days=min_holding_days, max_holding_days=max_holding_days,
            min_direction_return=min_direction_return, max_direction_return=max_direction_return,
            min_win_rate=min_win_rate, min_signal_count=min_signal_count,
        )
    rows = list(session.execute(statement).all())
    # 保留 ORM 行引用，便于分页后只对 paged_items 填充 calculation_details。
    unfiltered_items = [
        _serialize_recent_signal_segment_row(
            segment=segment,
            series=series,
            instrument=instrument,
            latest_bar=bar,
            include_calc_details=False,
        )
        for segment, series, instrument, bar in rows
    ]
    segment_lookup: dict[int, tuple[MarketDataSignalSegment, MarketDataBar | None]] = {
        int(segment.id): (segment, bar)
        for segment, _series, _instrument, bar in rows
    }
    items = [
        item for item in unfiltered_items
        if not normalized_market or str(item.get("market") or "") == normalized_market
    ]
    if min_holding_days is not None:
        items = [item for item in items if item.get("holding_days") is not None and int(item["holding_days"]) >= min_holding_days]
    if max_holding_days is not None:
        items = [item for item in items if item.get("holding_days") is not None and int(item["holding_days"]) <= max_holding_days]
    if min_direction_return is not None:
        items = [item for item in items if item.get("direction_return") is not None and float(item["direction_return"]) >= min_direction_return]
    if max_direction_return is not None:
        items = [item for item in items if item.get("direction_return") is not None and float(item["direction_return"]) <= max_direction_return]
    # 列表阈值已由窄行计算；交易明细沿用原 SQL 读取顺序，保留同时间记录的原有顺序。
    if lite and (min_win_rate is not None or min_signal_count is not None):
        eligible_symbols = _recent_segment_threshold_symbols(
            ((str(item.get("symbol") or ""), item["direction_return"]) for item in items),
            min_win_rate=min_win_rate, min_signal_count=min_signal_count,
        )
        items = [item for item in items if str(item.get("symbol") or "") in eligible_symbols]
    if event_type:
        normalized_event_type = str(event_type).strip()
        if normalized_event_type:
            items = [item for item in items if str(item.get("entry_event_type") or "") == normalized_event_type]
    capital_excluded_count = 0
    capital_excluded_by_currency: dict[str, dict[str, object]] = {}
    if capital_limits:
        items, capital_excluded_count, capital_excluded_by_currency = _filter_items_by_capital_limit(items, capital_limits)

    filtered_symbol_asset_delta = _build_symbol_asset_delta_map(items)
    all_time_symbol_summaries: dict[str, dict[str, object]] = {}
    page_symbol_summaries: dict[str, dict[str, object]] = {}
    if not lite:
        if normalized_sort_by in _ALL_TIME_SUMMARY_SORTS:
            all_time_symbol_summaries = _fetch_all_time_symbol_summary_map(
                session,
                symbols=sorted({str(item["symbol"]) for item in items}),
                signal_keys=normalized_signal_keys,
                market=normalized_market or None,
            )
        items = _sort_recent_signal_segments(
            items,
            sort_by=normalized_sort_by,
            sort_order=normalized_sort_order,
            symbol_summaries=filtered_symbol_asset_delta if normalized_sort_by == "asset_delta" else all_time_symbol_summaries,
        )
    total = len(items)
    pages = (total + safe_page_size - 1) // safe_page_size
    offset = (safe_page - 1) * safe_page_size
    paged_items = items[offset:offset + safe_page_size]
    if not lite:
        # benchmark 对齐与 calculation_details 只对返回页（默认 16 条）做。
        _attach_recent_segment_benchmark_returns(session, paged_items)
        for _paged_item in paged_items:
            _refs = segment_lookup.get(int(_paged_item.get("segment_id") or 0))
            if _refs is None:
                continue
            _segment, _bar = _refs
            _attach_calc_details_to_item(
                _paged_item,
                segment=_segment,
                latest_bar=_bar,
            )
        page_symbols = {
            str(item.get("symbol") or "").strip().upper()
            for item in paged_items
            if str(item.get("symbol") or "").strip()
        }
        if normalized_sort_by not in _ALL_TIME_SUMMARY_SORTS:
            all_time_symbol_summaries = _fetch_all_time_symbol_summary_map(
                session, symbols=sorted(page_symbols), signal_keys=normalized_signal_keys,
                market=normalized_market or None,
            )
        all_time_symbol_summaries = {
            symbol: {**summary, **filtered_symbol_asset_delta.get(symbol, {})}
            for symbol, summary in all_time_symbol_summaries.items()
        }
        page_symbol_summaries = {
            symbol_key: summary
            for symbol_key, summary in all_time_symbol_summaries.items()
            if symbol_key in page_symbols
        }
    return {
        "unfiltered_items": unfiltered_items if unfiltered_options is None else unfiltered_options,
        "segment_lookup": segment_lookup,
        "items": items,
        "paged_items": paged_items,
        "total": total,
        "pages": pages,
        "all_time_symbol_summaries": all_time_symbol_summaries,
        "page_symbol_summaries": page_symbol_summaries,
        "filtered_symbol_asset_delta": filtered_symbol_asset_delta,
        "capital_excluded_count": capital_excluded_count,
        "capital_excluded_by_currency": capital_excluded_by_currency,
    }

def _fetch_recent_segment_pushed(
    session: Session,
    statement,
    *,
    normalized_signal_keys: list[str],
    normalized_sort_by: str,
    normalized_sort_order: str,
    safe_page: int,
    safe_page_size: int,
    lite: bool,
) -> dict[str, object]:
    """SQL push 路径：先 count(*) 拿 total，再 ORDER BY + LIMIT/OFFSET 取页。

    summary 只算 page symbols；benchmark 与 calculation_details 直接打到 16 条。
    """
    count_value = int(
        session.execute(
            select(func.count()).select_from(statement.subquery())
        ).scalar_one()
    )
    sort_column = _SQL_SORT_COLUMN_BUILDERS[normalized_sort_by]()
    if normalized_sort_order == "desc":
        order_clause = (
            sort_column.desc().nulls_last(),
            MarketDataSignalSegment.start_time.desc(),
            MarketDataSignalSegment.id.desc(),
        )
    else:
        order_clause = (
            sort_column.asc().nulls_last(),
            MarketDataSignalSegment.start_time.desc(),
            MarketDataSignalSegment.id.desc(),
        )
    offset = (safe_page - 1) * safe_page_size
    # SQLAlchemy 的 ``Select.order_by`` 默认追加而非替换，必须先 ``order_by(None)`` 清掉
    # 主查询早期附上的 ``start_time DESC``，否则 sort key 会被它盖掉。
    paged_stmt = (
        statement.order_by(None)
        .order_by(*order_clause)
        .limit(safe_page_size)
        .offset(offset)
    )
    rows = list(session.execute(paged_stmt).all())
    unfiltered_items = [
        _serialize_recent_signal_segment_row(
            segment=segment,
            series=series,
            instrument=instrument,
            latest_bar=bar,
            include_calc_details=False,
        )
        for segment, series, instrument, bar in rows
    ]
    segment_lookup: dict[int, tuple[MarketDataSignalSegment, MarketDataBar | None]] = {
        int(segment.id): (segment, bar)
        for segment, _series, _instrument, bar in rows
    }
    items = list(unfiltered_items)
    all_time_symbol_summaries: dict[str, dict[str, object]] = {}
    page_symbol_summaries: dict[str, dict[str, object]] = {}
    if not lite:
        page_symbols_now = {
            str(item.get("symbol") or "").strip().upper()
            for item in items
            if str(item.get("symbol") or "").strip()
        }
        all_time_symbol_summaries = _fetch_all_time_symbol_summary_map(
            session,
            symbols=sorted(page_symbols_now),
            signal_keys=normalized_signal_keys,
            market=None,
        )
        page_symbol_summaries = {
            sym: sm for sym, sm in all_time_symbol_summaries.items()
            if sym in page_symbols_now
        }
        _attach_recent_segment_benchmark_returns(session, items)
        for _paged_item in items:
            _refs = segment_lookup.get(int(_paged_item.get("segment_id") or 0))
            if _refs is None:
                continue
            _segment, _bar = _refs
            _attach_calc_details_to_item(
                _paged_item,
                segment=_segment,
                latest_bar=_bar,
            )
    filtered_symbol_asset_delta = _fetch_filtered_symbol_asset_delta_map(session, statement)
    filtered_symbol_win_rate = _fetch_filtered_symbol_win_rate_map(session, statement)
    page_symbol_summaries = {
        symbol: {
            **summary,
            **filtered_symbol_asset_delta.get(symbol, {}),
            **filtered_symbol_win_rate.get(symbol, {}),
        }
        for symbol, summary in page_symbol_summaries.items()
    }
    total = count_value
    pages = (total + safe_page_size - 1) // safe_page_size if total else 0
    return {
        "unfiltered_items": unfiltered_items,
        "segment_lookup": segment_lookup,
        "items": items,
        "paged_items": items,
        "total": total,
        "pages": pages,
        "all_time_symbol_summaries": all_time_symbol_summaries,
        "page_symbol_summaries": page_symbol_summaries,
        "filtered_symbol_asset_delta": filtered_symbol_asset_delta,
        "capital_excluded_count": 0,
        "capital_excluded_by_currency": {},
    }

def _attach_recent_segment_benchmark_returns(
    session: Session,
    items: list[dict[str, object]],
    *,
    benchmark_symbol: str = "510300.SS",
) -> None:
    """批量读取基准复权价；缺少准确起止日时不提供同期超额。"""
    if not items:
        return
    series = get_active_market_data_series_for_symbol(
        session, symbol=benchmark_symbol, interval="1d",
    )
    starts = [datetime.fromisoformat(str(item["start_time"])).date() for item in items]
    ends = [datetime.fromisoformat(str(item.get("end_time") or item.get("latest_date") or item["start_time"])).date() for item in items]
    bars = list(session.execute(
        select(MarketDataBar)
        .where(
            MarketDataBar.series_id == series.id,
            MarketDataBar.bar_time >= datetime.combine(min(starts), datetime.min.time()),
            MarketDataBar.bar_time < datetime.combine(max(ends) + timedelta(days=1), datetime.min.time()),
        )
        .order_by(MarketDataBar.bar_time.asc())
    ).scalars()) if series is not None else []
    by_date = {bar.bar_time.date(): bar.adj_close for bar in bars}
    for item, start_date, end_date in zip(items, starts, ends):
        endpoints = [(day, by_date[day]) for day in (start_date, end_date) if day in by_date]
        result = period_return(benchmark_symbol, endpoints, required_dates=(start_date, end_date))
        if not item.get("end_time") and not item.get("latest_date"):
            result.update(status="unavailable", return_pct=None, reason="进行中信号缺少实际盯市日期。")
        benchmark_return = float(result["return_pct"]) / 100 if result["return_pct"] is not None else None
        item["benchmark_return"] = benchmark_return
        direction_return = _jsonable_number(item.get("direction_return"))
        item["excess_return_pp"] = direction_return * 100 - float(result["return_pct"]) if direction_return is not None and benchmark_return is not None else None
        item["benchmark"] = {
            "symbol": benchmark_symbol, "price_basis": "adj_close",
            "startDate": start_date.isoformat(), "endDate": end_date.isoformat(),
            "firstBarDate": result["first_bar_date"], "lastBarDate": result["last_bar_date"],
            "startPrice": result["start_price"], "endPrice": result["end_price"],
            "returnPct": benchmark_return,
            "status": result["status"], "reason": result["reason"],
        }

def _fetch_filtered_symbol_win_rate_map(
    session: Session,
    statement,
) -> dict[str, dict[str, object]]:
    """从已构造的筛选 SQL 中聚合每个合约的胜率统计。

    返回字段：segment_count / closed_count / open_count / evaluable_count /
    win_count / loss_count / win_rate_pct / first_segment_start_time /
    latest_segment_start_time / latest_segment_end_time。``win_rate_pct`` =
    ``win_count * 100 / evaluable_count``（百分比，保留 2 位），与
    ``_build_recent_signal_segment_symbol_summary`` 保持一致口径；
    ``evaluable_count = 0`` 时输出 ``None``，避免除零。

    调用方负责把它叠加到 ``page_symbol_summaries`` 上，覆盖 all-time 数值。
    """

    direction_return = case(
        (MarketDataSignalSegment.since_ret.is_(None), None),
        (MarketDataSignalSegment.signal == 1, MarketDataSignalSegment.since_ret),
        else_=MarketDataSignalSegment.since_ret * -1,
    )
    scoped = (
        statement
        .with_only_columns(
            Instrument.symbol.label("symbol"),
            MarketDataSignalSegment.signal_status.label("signal_status"),
            direction_return.label("direction_return"),
            MarketDataSignalSegment.start_time.label("start_time"),
            MarketDataSignalSegment.end_time.label("end_time"),
        )
        .order_by(None)
        .subquery("filtered_symbol_win_rate")
    )
    aggregate = (
        select(
            scoped.c.symbol.label("symbol"),
            func.count().label("segment_count"),
            func.count().filter(scoped.c.signal_status == 0).label("closed_count"),
            func.count().filter(scoped.c.signal_status == 1).label("open_count"),
            func.count(scoped.c.direction_return).label("evaluable_count"),
            func.count().filter(scoped.c.direction_return > 0).label("win_count"),
            func.count().filter(scoped.c.direction_return < 0).label("loss_count"),
            func.min(scoped.c.start_time).label("first_segment_start_time"),
            func.max(scoped.c.start_time).label("latest_segment_start_time"),
            func.max(scoped.c.end_time).label("latest_segment_end_time"),
        )
        .group_by(scoped.c.symbol)
    )
    result: dict[str, dict[str, object]] = {}
    for row in session.execute(aggregate).mappings():
        symbol = str(row["symbol"] or "").strip().upper()
        if not symbol:
            continue
        evaluable_count = int(row["evaluable_count"] or 0)
        win_count = int(row["win_count"] or 0)
        first_time = row["first_segment_start_time"]
        latest_start = row["latest_segment_start_time"]
        latest_end = row["latest_segment_end_time"]
        result[symbol] = {
            "segment_count": int(row["segment_count"] or 0),
            "closed_count": int(row["closed_count"] or 0),
            "open_count": int(row["open_count"] or 0),
            "evaluable_count": evaluable_count,
            "win_count": win_count,
            "loss_count": int(row["loss_count"] or 0),
            "win_rate_pct": round(win_count * 100 / evaluable_count, 2) if evaluable_count else None,
            "first_segment_start_time": first_time.isoformat(sep=" ") if first_time else None,
            "latest_segment_start_time": latest_start.isoformat(sep=" ") if latest_start else None,
            "latest_segment_end_time": latest_end.isoformat(sep=" ") if latest_end else None,
        }
    return result

def _fetch_filtered_symbol_asset_delta_map(
    session: Session,
    statement,
) -> dict[str, dict[str, object]]:
    """从已构造的筛选 SQL 中聚合每个合约的金额变动。"""

    currency_expr = _recent_segment_currency_sql_expr()
    scoped = (
        statement
        .with_only_columns(
            Instrument.symbol.label("symbol"),
            currency_expr.label("currency"),
            MarketDataSignalSegment.start_price.label("start_price"),
            MarketDataSignalSegment.end_price.label("end_price"),
        )
        .where(
            MarketDataSignalSegment.signal == 1,
            MarketDataSignalSegment.start_price > 0,
            MarketDataSignalSegment.end_price.is_not(None),
            currency_expr != "",
        )
        .order_by(None)
        .subquery("filtered_long_signal_amounts")
    )
    aggregate = (
        select(
            scoped.c.symbol,
            scoped.c.currency,
            func.count().label("segment_count"),
            (func.count() * RESEARCH_PRINCIPAL).label("invested_amount"),
            func.sum(scoped.c.end_price / scoped.c.start_price * RESEARCH_PRINCIPAL).label("exit_or_mark_amount"),
            func.sum((scoped.c.end_price / scoped.c.start_price - 1) * RESEARCH_PRINCIPAL).label("delta_amount"),
        )
        .group_by(scoped.c.symbol, scoped.c.currency)
    )
    buckets_by_symbol: dict[str, dict[str, dict[str, object]]] = {}
    for row in session.execute(aggregate).mappings():
        symbol = str(row["symbol"] or "").strip().upper()
        currency = str(row["currency"] or "").strip().upper()
        if not symbol or not currency:
            continue
        buckets_by_symbol.setdefault(symbol, {})[currency] = {
            "segment_count": int(row["segment_count"] or 0),
            "invested_amount": round(float(row["invested_amount"] or 0.0), 2),
            "exit_or_mark_amount": round(float(row["exit_or_mark_amount"] or 0.0), 2),
            "delta_amount": round(float(row["delta_amount"] or 0.0), 2),
        }
    return {
        symbol: _single_asset_delta_summary(buckets)
        for symbol, buckets in buckets_by_symbol.items()
    }

def _all_time_segment_detail_from_row(
    row: object,
    *,
    prefix: str,
    fallback_signal_key: str,
    market: str,
    market_label: str,
    symbol: str,
    name: str,
) -> dict[str, object] | None:
    segment_id = row.get(f"{prefix}_segment_id")  # type: ignore[attr-defined]
    if segment_id is None:
        return None
    signal = int(row.get(f"{prefix}_signal") or 0)  # type: ignore[attr-defined]
    signal_status = int(row.get(f"{prefix}_signal_status") or 0)  # type: ignore[attr-defined]
    start_time = row.get(f"{prefix}_start_time")  # type: ignore[attr-defined]
    end_time = row.get(f"{prefix}_end_time")  # type: ignore[attr-defined]
    max_time = row.get(f"{prefix}_max_time")  # type: ignore[attr-defined]
    max_drawdown_time = row.get(f"{prefix}_max_drawdown_time")  # type: ignore[attr-defined]
    signal_key = str(row.get(f"{prefix}_signal_key") or fallback_signal_key)  # type: ignore[attr-defined]
    definition = get_signal_definition(signal_key)
    return {
        "segment_id": int(segment_id),
        "symbol": symbol,
        "name": name,
        "market": market,
        "market_label": market_label,
        "signal_key": signal_key,
        "signal_label": definition.display_name,
        "direction": "buy" if signal == 1 else "sell",
        "direction_label": "做多" if signal == 1 else "做空/避险",
        "signal_status": signal_status,
        "status_label": "进行中" if signal_status == 1 else "已闭环",
        "start_time": start_time.isoformat(sep=" ") if start_time else None,
        "end_time": end_time.isoformat(sep=" ") if end_time else None,
        "holding_days": int(row.get(f"{prefix}_holding_days")) if row.get(f"{prefix}_holding_days") is not None else None,  # type: ignore[attr-defined]
        "direction_return": _optional_rounded(row.get(f"{prefix}_direction_return"), 6),  # type: ignore[attr-defined]
        "max_gain": _optional_rounded(row.get(f"{prefix}_max_gain"), 6),  # type: ignore[attr-defined]
        "max_time": max_time.isoformat(sep=" ") if max_time else None,
        "max_drawdown": _optional_rounded(row.get(f"{prefix}_max_drawdown"), 6),  # type: ignore[attr-defined]
        "max_drawdown_time": max_drawdown_time.isoformat(sep=" ") if max_drawdown_time else None,
        "entry_event_type": _entry_event_type_for_segment(signal_key=signal_key, signal=signal),
    }

def _fetch_all_time_symbol_summary_map(
    session: Session,
    *,
    symbols: list[str],
    signal_keys: list[str],
    market: str | None,
) -> dict[str, dict[str, object]]:
    if not symbols:
        return {}

    market_expr = _recent_segment_market_sql_expr().label("market")
    direction_return = case(
        (MarketDataSignalSegment.since_ret.is_(None), None),
        (MarketDataSignalSegment.signal == 1, MarketDataSignalSegment.since_ret),
        else_=MarketDataSignalSegment.since_ret * -1,
    )
    holding_days = _signal_segment_holding_days_sql_expr(session)
    base_statement = (
        select(
            MarketDataSignalSegment.id.label("segment_id"),
            MarketDataSignalSegment.signal_key.label("signal_key"),
            MarketDataSignalSegment.start_time.label("start_time"),
            MarketDataSignalSegment.end_time.label("end_time"),
            MarketDataSignalSegment.signal.label("signal"),
            MarketDataSignalSegment.signal_status.label("signal_status"),
            MarketDataSignalSegment.max_gain.label("max_gain"),
            MarketDataSignalSegment.max_time.label("max_time"),
            MarketDataSignalSegment.max_drawdown.label("max_drawdown"),
            MarketDataSignalSegment.max_drawdown_time.label("max_drawdown_time"),
            Instrument.symbol.label("symbol"),
            Instrument.name.label("name"),
            market_expr,
            direction_return.label("direction_return"),
            holding_days.label("holding_days"),
        )
        .join(MarketDataSeries, MarketDataSeries.id == MarketDataSignalSegment.series_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .where(
            MarketDataSeries.interval == "1d",
            Instrument.symbol.in_(symbols),
        )
    )
    if signal_keys:
        base_statement = base_statement.where(MarketDataSignalSegment.signal_key.in_(signal_keys))
    if market:
        base_statement = base_statement.where(market_expr == market)

    scoped = base_statement.subquery("scoped_signal_segments")
    aggregate = (
        select(
            scoped.c.symbol.label("symbol"),
            func.max(scoped.c.name).label("name"),
            func.max(scoped.c.market).label("market"),
            func.count().label("segment_count"),
            func.count().filter(scoped.c.signal_status == 0).label("closed_count"),
            func.count().filter(scoped.c.signal_status == 1).label("open_count"),
            func.count(scoped.c.direction_return).label("evaluable_count"),
            func.count().filter(scoped.c.direction_return > 0).label("win_count"),
            func.count().filter(scoped.c.direction_return < 0).label("loss_count"),
            func.avg(scoped.c.direction_return).label("avg_direction_return"),
            func.sum(scoped.c.direction_return).filter(scoped.c.holding_days > 0).label("sum_annualized_return"),
            func.sum(scoped.c.holding_days).filter(scoped.c.direction_return.is_not(None), scoped.c.holding_days > 0).label("sum_annualized_holding_days"),
            func.max(scoped.c.direction_return).label("best_direction_return"),
            func.min(scoped.c.direction_return).label("worst_direction_return"),
            func.sum(scoped.c.direction_return).filter(scoped.c.direction_return > 0).label("sum_positive_return"),
            func.sum(scoped.c.direction_return).filter(scoped.c.direction_return < 0).label("sum_negative_return"),
            func.avg(scoped.c.direction_return).filter(scoped.c.direction_return > 0).label("avg_win_return"),
            func.avg(scoped.c.direction_return).filter(scoped.c.direction_return < 0).label("avg_loss_return"),
            func.avg(scoped.c.holding_days).label("avg_holding_days"),
            func.avg(scoped.c.max_gain).label("avg_max_gain"),
            func.avg(scoped.c.max_drawdown).label("avg_max_drawdown"),
        )
        .group_by(scoped.c.symbol)
        .subquery("all_time_segment_aggregate")
    )

    def ranked_subquery(name: str, *order_by):
        return (
            select(
                scoped,
                func.row_number()
                .over(partition_by=scoped.c.symbol, order_by=order_by)
                .label("rank_no"),
            )
            .subquery(name)
        )

    latest = ranked_subquery("latest_segment_by_symbol", scoped.c.start_time.desc(), scoped.c.segment_id.desc())
    first = ranked_subquery("first_segment_by_symbol", scoped.c.start_time.asc(), scoped.c.segment_id.asc())
    best = ranked_subquery(
        "best_segment_by_symbol",
        scoped.c.direction_return.desc().nulls_last(),
        scoped.c.start_time.desc(),
        scoped.c.segment_id.desc(),
    )
    worst = ranked_subquery(
        "worst_segment_by_symbol",
        scoped.c.direction_return.asc().nulls_last(),
        scoped.c.start_time.desc(),
        scoped.c.segment_id.desc(),
    )

    def detail_columns(source, prefix: str):
        return [
            source.c.segment_id.label(f"{prefix}_segment_id"),
            source.c.signal_key.label(f"{prefix}_signal_key"),
            source.c.name.label(f"{prefix}_name"),
            source.c.start_time.label(f"{prefix}_start_time"),
            source.c.end_time.label(f"{prefix}_end_time"),
            source.c.signal.label(f"{prefix}_signal"),
            source.c.signal_status.label(f"{prefix}_signal_status"),
            source.c.direction_return.label(f"{prefix}_direction_return"),
            source.c.max_gain.label(f"{prefix}_max_gain"),
            source.c.max_time.label(f"{prefix}_max_time"),
            source.c.max_drawdown.label(f"{prefix}_max_drawdown"),
            source.c.max_drawdown_time.label(f"{prefix}_max_drawdown_time"),
            source.c.holding_days.label(f"{prefix}_holding_days"),
        ]

    statement = (
        select(
            aggregate,
            *detail_columns(latest, "latest"),
            first.c.start_time.label("first_start_time"),
            *detail_columns(best, "best"),
            *detail_columns(worst, "worst"),
        )
        .outerjoin(latest, (latest.c.symbol == aggregate.c.symbol) & (latest.c.rank_no == 1))
        .outerjoin(first, (first.c.symbol == aggregate.c.symbol) & (first.c.rank_no == 1))
        .outerjoin(best, (best.c.symbol == aggregate.c.symbol) & (best.c.rank_no == 1))
        .outerjoin(worst, (worst.c.symbol == aggregate.c.symbol) & (worst.c.rank_no == 1))
        .order_by(aggregate.c.symbol.asc())
    )

    result: dict[str, dict[str, object]] = {}
    for row in session.execute(statement).mappings():
        symbol = str(row["symbol"] or "")
        market_code = str(row["market"] or "")
        market_label = _SIGNAL_SEGMENT_MARKET_LABELS.get(market_code, market_code)
        signal_key = str(row["latest_signal_key"] or row["best_signal_key"] or row["worst_signal_key"] or "")
        evaluable_count = int(row["evaluable_count"] or 0)
        win_count = int(row["win_count"] or 0)
        avg_win_return = _optional_rounded(row["avg_win_return"], 6)
        avg_loss_return = _optional_rounded(row["avg_loss_return"], 6)
        annualized_direction_return = None
        sum_annualized_holding_days = row["sum_annualized_holding_days"]
        if sum_annualized_holding_days is not None and float(sum_annualized_holding_days) > 0:
            annualized_direction_return = round(
                float(row["sum_annualized_return"] or 0.0) / float(sum_annualized_holding_days) * 365,
                6,
            )
        sum_positive = _optional_rounded(row["sum_positive_return"], 6) if evaluable_count else None
        sum_negative = _optional_rounded(row["sum_negative_return"], 6) if evaluable_count else None
        if evaluable_count:
            sum_positive = sum_positive if sum_positive is not None else 0.0
            sum_negative = sum_negative if sum_negative is not None else 0.0
        expectancy = round(((sum_positive or 0.0) + (sum_negative or 0.0)) / evaluable_count, 6) if evaluable_count else None
        if avg_loss_return is None:
            profit_factor = None
        elif avg_win_return is None:
            profit_factor = 0.0
        else:
            profit_factor = round(avg_win_return / abs(avg_loss_return), 4)
        detail_kwargs = {
            "fallback_signal_key": signal_key,
            "market": market_code,
            "market_label": market_label,
            "symbol": symbol,
            "name": str(row["latest_name"] or row["name"] or ""),
        }
        latest_signal = int(row["latest_signal"] or 0)
        latest_signal_key = str(row["latest_signal_key"] or signal_key)
        result[symbol] = {
            "symbol": symbol,
            "name": str(row["latest_name"] or row["name"] or ""),
            "market": market_code,
            "market_label": market_label,
            "segment_count": int(row["segment_count"] or 0),
            "closed_count": int(row["closed_count"] or 0),
            "open_count": int(row["open_count"] or 0),
            "evaluable_count": evaluable_count,
            "win_count": win_count,
            "loss_count": int(row["loss_count"] or 0),
            "win_rate_pct": round(win_count * 100 / evaluable_count, 2) if evaluable_count else None,
            "avg_direction_return": _optional_rounded(row["avg_direction_return"], 6),
            "annualized_direction_return": annualized_direction_return,
            "best_direction_return": _optional_rounded(row["best_direction_return"], 6),
            "worst_direction_return": _optional_rounded(row["worst_direction_return"], 6),
            "sum_positive_return": sum_positive,
            "sum_negative_return": sum_negative,
            "avg_win_return": avg_win_return,
            "avg_loss_return": avg_loss_return,
            "expectancy": expectancy,
            "profit_factor": profit_factor,
            "avg_holding_days": _optional_rounded(row["avg_holding_days"], 1),
            "avg_max_gain": _optional_rounded(row["avg_max_gain"], 6),
            "avg_max_drawdown": _optional_rounded(row["avg_max_drawdown"], 6),
            "first_segment_start_time": row["first_start_time"].isoformat(sep=" ") if row["first_start_time"] else None,
            "latest_segment_start_time": row["latest_start_time"].isoformat(sep=" ") if row["latest_start_time"] else None,
            "latest_segment_end_time": row["latest_end_time"].isoformat(sep=" ") if row["latest_end_time"] else None,
            "latest_signal_status": int(row["latest_signal_status"]) if row["latest_signal_status"] is not None else None,
            "latest_direction": "buy" if latest_signal == 1 else "sell",
            "latest_direction_label": "做多" if latest_signal == 1 else "做空/避险",
            "latest_entry_event_type": _entry_event_type_for_segment(signal_key=latest_signal_key, signal=latest_signal) if latest_signal_key else None,
            "best_segment": _all_time_segment_detail_from_row(row, prefix="best", **detail_kwargs),
            "worst_segment": _all_time_segment_detail_from_row(row, prefix="worst", **detail_kwargs),
        }
    return result

def _fetch_recent_signal_segments_dataset(
    days: int = 60,
    page: int = 1,
    page_size: int = 16,
    signal_keys: list[str] | None = None,
    market: str | None = None,
    symbol_pool: str | None = None,
    closed: bool | None = None,
    sort_by: str | None = "start_time",
    sort_order: str | None = "desc",
    start_year: int | None = None,
    end_year: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    direction: str | None = None,
    include_presets: bool = True,
    min_holding_days: int | None = None,
    max_holding_days: int | None = None,
    min_direction_return: float | None = None,
    max_direction_return: float | None = None,
    min_win_rate: float | None = None,
    min_signal_count: int | None = None,
    event_type: str | None = None,
    sectors: list[str | None] | None = None,
    market_cap_bucket: str | None = None,
    pe_bucket: str | None = None,
    symbol: str | None = None,
    capital_limits: dict[str, float] | None = None,
    lite: bool = False,
    omit_window_summary: bool = False,
    force_full_fetch: bool = False,
) -> dict[str, object]:
    """读取 signals 页 / K 线侧栏共用的数据集。

    ``lite=True`` 时跳过交易记录页（trade-records）不需要的若干开销：
    - 不附加沪深300 benchmark 收益
    - 不计算 all-time symbol summary（窗口函数 + 多表 join）
    - 不调用 ``_sort_recent_signal_segments``（items 已按 start_time desc 返回）
    - 不计算 current symbol summary / top symbols / 各 options 字典

    仍保留完整过滤（market / holding_days / direction_return / event_type / capital_limits），
    以及 ``items`` 列表中的所有字段（trade-records 自身再做按 exit_time 排序）。

    ``omit_window_summary=True`` 时额外跳过 ``current_symbol_summaries`` 与
    ``top_symbols``：最近闭环列表 API 不消费这两个字段，省掉一次 Python 端
    symbol 分组 + top 选排序。
    """

    safe_days = min(max(int(days), 1), 3650)
    safe_page = max(int(page), 1)
    safe_page_size = min(max(int(page_size), 1), 100)
    time_window = _resolve_recent_segment_time_window(
        days=safe_days,
        start_year=start_year,
        end_year=end_year,
        start_date=start_date,
        end_date=end_date,
    )
    cutoff_start = time_window["cutoff_start"]
    cutoff_end = time_window["cutoff_end"]
    normalized_market = _normalize_recent_segment_market(market)
    normalized_direction = _normalize_recent_segment_direction(direction)
    normalized_sort_by, normalized_sort_order = _normalize_recent_segment_sort(sort_by, sort_order)
    normalized_signal_keys: list[str] = []
    for raw_key in signal_keys or []:
        if str(raw_key or "").strip():
            normalized_signal_keys.append(get_signal_definition(str(raw_key)).key)

    # 纯字符串归一化（DB 校验留在 session 内），让 cache key 可以在打开
    # session 之前就构造，避免命中分支再开一次 session 跑便宜查询。
    normalized_symbol_pool_key = str(symbol_pool or "").strip()

    push_to_sql = (not force_full_fetch) and _can_push_recent_segment_to_sql(
        lite=lite, normalized_market=normalized_market,
        min_holding_days=min_holding_days, max_holding_days=max_holding_days,
        min_direction_return=min_direction_return, max_direction_return=max_direction_return,
        min_win_rate=min_win_rate, min_signal_count=min_signal_count,
        event_type=event_type, capital_limits=capital_limits, sort_by=normalized_sort_by,
    )
    # TTL 缓存：signals 页前端同时拉 recent/summary（和 trade-records），
    # 它们走同一份重 ORM 数据集。把过滤条件的指纹写入 cache key；命中后
    # 复用 items / all_time_symbol_summaries / segment_lookup，仅在末尾重新
    # 切片 paged_items 与刷新按调用方需要的 presets / symbol_pool_options。
    recent_segments_cache_key = "|".join((
        f"d={safe_days}",
        f"win={time_window['mode'].split('|')[0]}",
        f"start={cutoff_start.isoformat() if cutoff_start else ''}",
        f"end={cutoff_end.isoformat() if cutoff_end else ''}",
        f"mk={normalized_market}",
        f"dir={normalized_direction}",
        f"sk={','.join(sorted(normalized_signal_keys))}",
        f"sy={str(symbol).strip().upper() if symbol else ''}",
        f"pool={normalized_symbol_pool_key}",
        f"closed={'' if closed is None else int(closed)}",
        f"hold={min_holding_days}-{max_holding_days}",
        f"ret={min_direction_return}-{max_direction_return}",
        f"wr={min_win_rate}",
        f"sc={min_signal_count}",
        f"et={str(event_type or '').strip()}",
        f"capl={repr(sorted(capital_limits.items())) if capital_limits else ''}",
        f"sort={normalized_sort_by}:{normalized_sort_order}",
        f"page={safe_page if push_to_sql else ''}",
        f"page_size={safe_page_size if push_to_sql else ''}",
        f"lite={int(bool(lite))}",
        f"owns={int(bool(omit_window_summary))}",
        f"full={int(bool(force_full_fetch))}",
    ))
    cached_dataset = _recent_segments_dataset_cache.get(recent_segments_cache_key)
    if cached_dataset is not None:
        return _finalize_recent_segments_dataset_from_cache(
            cached_dataset,
            page=safe_page,
            page_size=safe_page_size,
            include_presets=include_presets,
            lite=lite,
        )

    from strategy_studio.persistence.repositories.signal_filter_presets import (
        list_filter_presets,
    )

    ensure_fixed_symbol_pools()
    with open_session() as session:
        normalized_symbol_pool = _normalize_recent_segment_symbol_pool(session, symbol_pool)
        # lite 路径不消费合约池选项，跳过对应聚合。
        symbol_pool_options = (
            _build_recent_segment_symbol_pool_options(session) if not lite else []
        )
        preset_options = list_filter_presets(session) if include_presets else []
        latest_bar = aliased(MarketDataBar)

        if time_window["mode"] in {"year_range", "date_range"}:
            date_filter = (
                (MarketDataSignalSegment.start_time >= cutoff_start)
                & (MarketDataSignalSegment.start_time < cutoff_end)
            )
        else:
            date_filter = MarketDataSignalSegment.start_time >= cutoff_start
        statement = (
            select(MarketDataSignalSegment, MarketDataSeries, Instrument, latest_bar)
            .options(
                Load(MarketDataSeries).load_only(MarketDataSeries.id, MarketDataSeries.interval,
                    MarketDataSeries.market, MarketDataSeries.exchange, MarketDataSeries.currency, raiseload=True),
                Load(Instrument).load_only(Instrument.id, Instrument.symbol, Instrument.name, Instrument.exchange, raiseload=True),
                Load(latest_bar).load_only(latest_bar.bar_time, latest_bar.close, latest_bar.adj_close, raiseload=True),
            )
            .join(MarketDataSeries, MarketDataSeries.id == MarketDataSignalSegment.series_id)
            .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
            .outerjoin(
                latest_bar,
                (latest_bar.series_id == MarketDataSeries.id)
                & (latest_bar.bar_time == MarketDataSeries.last_bar_time),
            )
            .where(
                MarketDataSeries.interval == "1d",
                date_filter,
            )
            .order_by(MarketDataSignalSegment.start_time.desc())
        )
        if normalized_signal_keys:
            statement = statement.where(MarketDataSignalSegment.signal_key.in_(normalized_signal_keys))
        if normalized_symbol_pool:
            statement = (
                statement
                .join(SymbolPoolMember, SymbolPoolMember.symbol == Instrument.symbol)
                .join(SymbolPool, SymbolPool.id == SymbolPoolMember.pool_id)
                .where(SymbolPool.pool_key == normalized_symbol_pool)
            )
        if closed is not None:
            statement = statement.where(MarketDataSignalSegment.signal_status == (0 if closed else 1))
        if normalized_direction != "all":
            statement = statement.where(MarketDataSignalSegment.signal == (1 if normalized_direction == "buy" else 0))
        normalized_symbol = str(symbol or "").strip().upper()
        if normalized_symbol:
            statement = statement.where(Instrument.symbol == normalized_symbol)
        # 决定走哪条路径：
        # push：所有筛选都能下推到 SQL + 排序字段直接来源 segment 列
        #       → 一次 count(*) + LIMIT/OFFSET 直接拿当页；
        # full：否则走原路径（全量 fetch + Python 过滤 + 排序 + 分页）。
        if push_to_sql:
            finalized = _fetch_recent_segment_pushed(
                session,
                statement,
                normalized_signal_keys=normalized_signal_keys,
                normalized_sort_by=normalized_sort_by,
                normalized_sort_order=normalized_sort_order,
                safe_page=safe_page,
                safe_page_size=safe_page_size,
                lite=lite,
            )
        else:
            finalized = _finalize_recent_segment_full_fetch(
                session,
                statement,
                normalized_signal_keys=normalized_signal_keys,
                normalized_market=normalized_market,
                normalized_sort_by=normalized_sort_by,
                normalized_sort_order=normalized_sort_order,
                safe_page=safe_page,
                safe_page_size=safe_page_size,
                min_holding_days=min_holding_days,
                max_holding_days=max_holding_days,
                min_direction_return=min_direction_return,
                max_direction_return=max_direction_return,
                min_win_rate=min_win_rate,
                min_signal_count=min_signal_count,
                event_type=event_type,
                capital_limits=capital_limits,
                lite=lite,
            )
        unfiltered_items = finalized["unfiltered_items"]
        items = finalized["items"]
        paged_items = finalized["paged_items"]
        all_time_symbol_summaries = finalized["all_time_symbol_summaries"]
        page_symbol_summaries = finalized["page_symbol_summaries"]
        total = finalized["total"]
        pages = finalized["pages"]
        capital_excluded_count = finalized["capital_excluded_count"]
        capital_excluded_by_currency = finalized["capital_excluded_by_currency"]
        filtered_symbol_asset_delta = finalized["filtered_symbol_asset_delta"]

    signal_options: list[dict[str, object]]
    market_options: list[dict[str, object]]
    event_type_options: list[dict[str, object]]
    if lite:
        signal_options = []
        market_options = []
        event_type_options = []
    else:
        signal_options = [
            {"key": item["key"], "label": item["display_name"]}
            for item in sorted(list_signal_definitions(), key=lambda value: str(value["display_name"]))
        ]
        market_options = [
            {"key": market_code, "label": _SIGNAL_SEGMENT_MARKET_LABELS.get(market_code, market_code)}
            for market_code in sorted({
                str(item.get("market") or "")
                for item in unfiltered_items
                if str(item.get("market") or "")
            })
        ]
        event_type_options = [
            {"key": event_type_item, "label": event_type_item}
            for event_type_item in sorted({
                str(item.get("entry_event_type") or "") for item in unfiltered_items
                if str(item.get("entry_event_type") or "")
            })
        ]
    current_symbol_summaries: dict[str, dict[str, object]] = (
        _build_recent_signal_segment_symbol_summary_map(items, include_amounts=False)
        if (not lite and not omit_window_summary) else {}
    )
    if not lite:
        page_symbol_summaries = {
            symbol: {
                **summary,
                **filtered_symbol_asset_delta.get(symbol, {}),
                **{k: v for k, v in current_symbol_summaries.get(symbol, {}).items()
                   if k in _FILTERED_WIN_RATE_OVERLAY_KEYS},
            }
            for symbol, summary in page_symbol_summaries.items()
        }
    top_symbols: list[dict[str, object]] = []
    if not lite and not omit_window_summary:
        top_candidates = _pick_recent_signal_segment_top_symbols(current_symbol_summaries)
        top_symbol_keys = {str(item.get("symbol") or "") for item in top_candidates}
        detailed_top_symbols = _build_recent_signal_segment_symbol_summary_map(
            [item for item in items if str(item.get("symbol") or "") in top_symbol_keys],
        )
        top_symbols = [
            detailed_top_symbols[str(item.get("symbol") or "")]
            for item in top_candidates
            if str(item.get("symbol") or "") in detailed_top_symbols
        ]
    annualization_end_date = (
        (cutoff_end - timedelta(days=1)).date()
        if cutoff_end is not None
        else datetime.now().date()
    )
    dataset_response: dict[str, object] = {
        "full_dataset": not push_to_sql,
        "summary_signal_keys": normalized_signal_keys,
        "summary_market": normalized_market,
        "days": safe_days,
        "start_year": time_window["label"].get("start_year"),
        "end_year": time_window["label"].get("end_year"),
        "start_date": time_window["label"].get("start_date"),
        "end_date": time_window["label"].get("end_date"),
        "window_mode": time_window["mode"],
        "annualization_start_date": cutoff_start.date().isoformat(),
        "annualization_end_date": annualization_end_date.isoformat(),
        "direction": normalized_direction,
        "items": items,
        "paged_items": paged_items,
        "count": total,
        "total": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "pages": pages,
        "sort_by": normalized_sort_by,
        "sort_order": normalized_sort_order,
        "signal_options": signal_options,
        "market_options": market_options,
        "symbol_pool_options": symbol_pool_options if not lite else [],
        "presets": preset_options if not lite else [],
        "event_type_options": event_type_options,
        # 基础面筛选已下线；保留空值响应字段以兼容既有 API 消费方。
        "sectors": [],
        "market_cap_bucket": None,
        "capital_excluded_count": capital_excluded_count,
        "capital_excluded_by_currency": capital_excluded_by_currency,
        # summary endpoint 在指定当前合约时复用 signals 页的全历史合约汇总。
        "all_time_symbol_summaries": all_time_symbol_summaries,
        "filtered_symbol_asset_delta": filtered_symbol_asset_delta,
        "page_symbol_summaries": page_symbol_summaries,
        "current_symbol_summaries": current_symbol_summaries,
        "top_symbols": top_symbols,
    }
    # 写缓存（success 路径才写，None 入不入）。
    _recent_segments_dataset_cache.set(recent_segments_cache_key, dataset_response)
    return dataset_response

def _finalize_recent_segments_dataset_from_cache(
    cached_dataset: dict[str, object],
    *,
    page: int,
    page_size: int,
    include_presets: bool,
    lite: bool,
) -> dict[str, object]:
    """从缓存的 dataset 中按当前 (page, page_size) 重新切片。

    缓存命中时只重做依赖 session 的轻量字段（``presets``、非 lite 时的
    ``symbol_pool_options``），其余全部从 ``cached_dataset`` 复用，避免
    ``_fetch_recent_signal_segments_dataset`` 重复执行重 ORM JOIN 与序列化。
    """

    items = list(cached_dataset.get("items") or [])
    full_dataset = cached_dataset.get("full_dataset", True)
    total = int(cached_dataset["total"])
    safe_page = max(int(page), 1)
    safe_page_size = min(max(int(page_size), 1), 100)
    pages = (total + safe_page_size - 1) // safe_page_size if total else 0
    offset = (safe_page - 1) * safe_page_size
    paged_items = [dict(item) for item in (items[offset:offset + safe_page_size] if full_dataset else cached_dataset["paged_items"])]

    all_time_symbol_summaries = cached_dataset.get("all_time_symbol_summaries") or {}
    filtered_symbol_asset_delta = cached_dataset.get("filtered_symbol_asset_delta") or {}
    current_symbol_summaries = cached_dataset.get("current_symbol_summaries") or {}

    if lite:
        page_symbol_summaries: dict[str, dict[str, object]] = {}
    else:
        page_symbols = {
            str(item.get("symbol") or "").strip().upper()
            for item in paged_items
            if str(item.get("symbol") or "").strip()
        }
        page_symbol_summaries = {
            symbol: {
                **summary,
                **filtered_symbol_asset_delta.get(symbol, {}),
                **{k: v for k, v in current_symbol_summaries.get(symbol, {}).items()
                   if k in _FILTERED_WIN_RATE_OVERLAY_KEYS},
            }
            for symbol, summary in all_time_symbol_summaries.items()
            if symbol in page_symbols
        }

    preset_options: list[dict[str, object]] = []
    symbol_pool_options: list[dict[str, object]] = []
    needs_session_fetch = bool(include_presets) or not lite
    if needs_session_fetch:
        from strategy_studio.persistence.repositories.signal_filter_presets import (
            list_filter_presets,
        )
        with open_session() as session:
            if not lite:
                missing_symbols = sorted({str(item["symbol"]) for item in paged_items} - all_time_symbol_summaries.keys())
                if missing_symbols:
                    all_time_symbol_summaries.update(_fetch_all_time_symbol_summary_map(
                        session, symbols=missing_symbols,
                        signal_keys=list(cached_dataset.get("summary_signal_keys") or []),
                        market=str(cached_dataset.get("summary_market") or "") or None,
                    ))
                    page_symbol_summaries.update({
                        symbol: {
                            **all_time_symbol_summaries[symbol],
                            **filtered_symbol_asset_delta.get(symbol, {}),
                            **{key: value for key, value in current_symbol_summaries.get(symbol, {}).items()
                               if key in _FILTERED_WIN_RATE_OVERLAY_KEYS},
                        }
                        for symbol in missing_symbols if symbol in all_time_symbol_summaries
                    })
                missing_details = [item for item in paged_items if item.get("calculation_details") is None]
                if missing_details:
                    latest_bar = aliased(MarketDataBar)
                    rows = session.execute(
                        select(MarketDataSignalSegment, latest_bar)
                        .join(MarketDataSeries, MarketDataSeries.id == MarketDataSignalSegment.series_id)
                        .outerjoin(latest_bar, (latest_bar.series_id == MarketDataSeries.id)
                                   & (latest_bar.bar_time == MarketDataSeries.last_bar_time))
                        .where(MarketDataSignalSegment.id.in_([item["segment_id"] for item in missing_details]))
                    ).all()
                    by_id = {int(segment.id): (segment, bar) for segment, bar in rows}
                    for item in missing_details:
                        if refs := by_id.get(int(item["segment_id"])):
                            _attach_calc_details_to_item(item, segment=refs[0], latest_bar=refs[1])
                _attach_recent_segment_benchmark_returns(session, [item for item in paged_items if "benchmark" not in item])
            if include_presets:
                preset_options = list_filter_presets(session)
            if not lite:
                symbol_pool_options = _build_recent_segment_symbol_pool_options(session)

    response: dict[str, object] = {
        **cached_dataset,
        "paged_items": paged_items,
        "total": total,
        "count": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "pages": pages,
        "page_symbol_summaries": page_symbol_summaries,
        "presets": preset_options if not lite else [],
        "symbol_pool_options": symbol_pool_options if not lite else [],
    }
    return response

def fetch_recent_signal_segments(
    days: int = 60,
    page: int = 1,
    page_size: int = 16,
    signal_keys: list[str] | None = None,
    market: str | None = None,
    symbol_pool: str | None = None,
    closed: bool | None = None,
    sort_by: str | None = "start_time",
    sort_order: str | None = "desc",
    start_year: int | None = None,
    end_year: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    direction: str | None = None,
    include_presets: bool = True,
    min_holding_days: int | None = None,
    max_holding_days: int | None = None,
    min_direction_return: float | None = None,
    max_direction_return: float | None = None,
    min_win_rate: float | None = None,
    min_signal_count: int | None = None,
    event_type: str | None = None,
    sectors: list[str | None] | None = None,
    market_cap_bucket: str | None = None,
    pe_bucket: str | None = None,
    symbol: str | None = None,
    capital_limits: dict[str, float] | None = None,
    include_summary: bool = False,
    force_full_fetch: bool = False,
) -> dict[str, object]:
    """返回轻量版最近信号段列表。"""

    dataset = _fetch_recent_signal_segments_dataset(
        days=days,
        page=page,
        page_size=page_size,
        signal_keys=signal_keys,
        market=market,
        symbol_pool=symbol_pool,
        closed=closed,
        sort_by=sort_by,
        sort_order=sort_order,
        start_year=start_year,
        end_year=end_year,
        start_date=start_date,
        end_date=end_date,
        direction=direction,
        include_presets=include_presets,
        min_holding_days=min_holding_days,
        max_holding_days=max_holding_days,
        min_direction_return=min_direction_return,
        max_direction_return=max_direction_return,
        min_win_rate=min_win_rate,
        min_signal_count=min_signal_count,
        event_type=event_type,
        sectors=sectors,
        market_cap_bucket=market_cap_bucket,
        pe_bucket=pe_bucket,
        symbol=symbol,
        capital_limits=capital_limits,
        omit_window_summary=False,
        force_full_fetch=force_full_fetch,
    )
    response = {
        "days": dataset["days"],
        "start_year": dataset["start_year"],
        "end_year": dataset["end_year"],
        "start_date": dataset["start_date"],
        "end_date": dataset["end_date"],
        "window_mode": dataset["window_mode"],
        "direction": dataset["direction"],
        "count": dataset["count"],
        "total": dataset["total"],
        "page": dataset["page"],
        "page_size": dataset["page_size"],
        "pages": dataset["pages"],
        "items": dataset["paged_items"],
        "sort_by": dataset["sort_by"],
        "sort_order": dataset["sort_order"],
        "signal_options": dataset["signal_options"],
        "market_options": dataset["market_options"],
        "symbol_pool_options": dataset["symbol_pool_options"],
        "presets": dataset["presets"],
        "event_type_options": dataset["event_type_options"],
        "sectors": dataset["sectors"],
        "market_cap_bucket": dataset["market_cap_bucket"],
        "page_symbol_summaries": dataset["page_symbol_summaries"],
    }
    if include_summary:
        summary_payload = dataset.get("window_summary")
        if summary_payload is None:
            summary_payload = _build_recent_signal_segment_summary(
                list(dataset["items"]),
                include_by_symbol=False,
                annualization_start_date=date.fromisoformat(str(dataset["annualization_start_date"])),
                annualization_end_date=date.fromisoformat(str(dataset["annualization_end_date"])),
            )
            dataset["window_summary"] = summary_payload
        response.update({
            "summary": summary_payload,
            "top_symbols": dataset["top_symbols"],
            "capital_excluded_count": dataset["capital_excluded_count"],
            "capital_excluded_by_currency": dataset["capital_excluded_by_currency"],
        })
    return response

def fetch_recent_signal_segment_trade_records(
    days: int = 60,
    page: int = 1,
    page_size: int = 10,
    signal_keys: list[str] | None = None,
    market: str | None = None,
    symbol_pool: str | None = None,
    closed: bool | None = None,
    start_year: int | None = None,
    end_year: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    direction: str | None = None,
    min_holding_days: int | None = None,
    max_holding_days: int | None = None,
    min_direction_return: float | None = None,
    max_direction_return: float | None = None,
    min_win_rate: float | None = None,
    min_signal_count: int | None = None,
    event_type: str | None = None,
    sectors: list[str | None] | None = None,
    market_cap_bucket: str | None = None,
    pe_bucket: str | None = None,
    symbol: str | None = None,
    capital_limits: dict[str, float] | None = None,
) -> dict[str, object]:
    """返回当前筛选条件下的交易记录分页结果。"""

    safe_page = max(int(page), 1)
    safe_page_size = min(max(int(page_size), 1), 100)
    dataset = _fetch_recent_signal_segments_dataset(
        days=days,
        page=1,
        page_size=1,
        signal_keys=signal_keys,
        market=market,
        symbol_pool=symbol_pool,
        closed=closed,
        sort_by="direction_return",
        sort_order="desc",
        start_year=start_year,
        end_year=end_year,
        start_date=start_date,
        end_date=end_date,
        direction=direction,
        include_presets=False,
        min_holding_days=min_holding_days,
        max_holding_days=max_holding_days,
        min_direction_return=min_direction_return,
        max_direction_return=max_direction_return,
        min_win_rate=min_win_rate,
        min_signal_count=min_signal_count,
        event_type=event_type,
        sectors=sectors,
        market_cap_bucket=market_cap_bucket,
        pe_bucket=pe_bucket,
        symbol=symbol,
        capital_limits=capital_limits,
        lite=True,
    )
    records = _build_trade_records(list(dataset["items"]))
    total = len(records)
    pages = (total + safe_page_size - 1) // safe_page_size
    offset = (safe_page - 1) * safe_page_size
    paged_records = records[offset:offset + safe_page_size]
    return {
        "days": dataset["days"],
        "start_year": dataset["start_year"],
        "end_year": dataset["end_year"],
        "start_date": dataset["start_date"],
        "end_date": dataset["end_date"],
        "window_mode": dataset["window_mode"],
        "direction": dataset["direction"],
        "count": total,
        "total": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "pages": pages,
        "items": paged_records,
    }
