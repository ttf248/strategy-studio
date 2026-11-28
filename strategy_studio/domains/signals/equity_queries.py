"""信号事实段收益曲线数据读取与组装。"""
from __future__ import annotations

from strategy_studio.domains.signals.read_model_queries import fetch_signal_segment_search_read_model
from strategy_studio.domains.signals.equity_calculation import (
    _build_signal_equity_curve,
    _downsample_equity_points,
    _signal_equity_mark_time,
)
from strategy_studio.domains.signals.segment_statistics import _filter_items_by_capital_limit
from strategy_studio.domains.signals.query_parameters import (
    _SIGNAL_SEGMENT_MARKET_CURRENCIES,
    _SIGNAL_SEGMENT_MARKET_LABELS,
    _normalize_recent_segment_direction,
    _normalize_recent_segment_market,
    _recent_segment_market_sql_expr,
    _resolve_recent_segment_time_window,
)
from strategy_studio.domains.signals.query_cache import _equity_curve_dataset_cache
from strategy_studio.domains.signals.calculation import _jsonable_number, get_signal_definition
from datetime import datetime
from sqlalchemy import case, select, func, values, column, Integer, DateTime, literal, union_all, true
from sqlalchemy.orm import Session, aliased
from strategy_studio.persistence.models import (
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalSegment,
    SymbolPool,
    SymbolPoolMember,
)
from strategy_studio.persistence.session import open_session
from strategy_studio.domains.signals.definitions import SIGNAL_DEFINITIONS, SignalDefinition

_EQUITY_POINT_SAMPLE_CAP = 8

def _resolve_equity_point_bucket_days(span_days: int) -> int:
    """按曲线时间跨度选择降采样粒度（天）。

    - <= 3 年（1095 天）：逐日，不降采样；
    - 3~5 年（1095~1826 天）：每 3 天；
    - 5~10 年：每周（7 天）；
    - > 10 年：每月近似桶（30 天）。

    阈值参考用户建议，可按实际响应体积微调。
    """
    if span_days > 3650:
        return 30
    if span_days > 1826:
        return 7
    if span_days > 1095:
        return 3
    return 1

def _fetch_equity_curve_dataset(
    *,
    days: int = 60,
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
    load_daily_closes: bool = True,
    use_read_model: bool = False,
) -> dict[str, object]:
    """收益曲线专用数据集：Core 直查 + 字典构造，绕开 ORM 反射。

    与 ``_fetch_recent_signal_segments_dataset`` 的差异：
    - 只 select 曲线真正用到的 15 个列（不含 calculation_details / max_* 详情等
      25+ 字段），不 hydrate ORM 实体；
    - market / currency / direction_return / direction_label / entry_event_type
      等派生字段在 SQL 一次算好（event_type 在 Python 端按 signal 拼装）；
    - 不计算 benchmark / all-time summary / top_symbols / options /
      current_symbol_summaries 等下游不消费的 SQL；
    - 段过滤完成后按 ``series_id + 总时间范围`` 一次批量读取 Close，用于逐日盯市。

    仍然保留与共享路径一致的过滤语义：market / holding_days / direction /
    direction_return / event_type / symbol_pool，
    同样的 capital_limits 资金回滚。
    """

    safe_days = min(max(int(days), 1), 3650)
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

    normalized_signal_keys: list[str] = []
    for raw_key in signal_keys or []:
        if str(raw_key or "").strip():
            normalized_signal_keys.append(get_signal_definition(str(raw_key)).key)

    normalized_sectors: list[str] = []
    normalized_market_cap_bucket = ""
    normalized_pe_bucket = ""
    normalized_symbol_pool_key = str(symbol_pool or "").strip()

    # TTL 缓存：与 `_fetch_recent_signal_segments_dataset` 共用同一指纹空间，
    # 避免 equity-curve 在前端同帧和 recent/summary 一起跑重复的段 SQL +
    # JSON 转换。
    equity_curve_cache_key = "|".join((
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
        f"closes={int(load_daily_closes)}",
    ))
    cached_curve_dataset = _equity_curve_dataset_cache.get(equity_curve_cache_key)
    if cached_curve_dataset is not None:
        return cached_curve_dataset

    # 页面默认禁用读模型，保持与原始事实段 + 日线盯市完全一致的口径。
    # 仅供离线性能实验显式启用，不能作为 API 请求的数据源。
    read_model_dataset = fetch_signal_segment_search_read_model(
        days=safe_days,
        page=1,
        page_size=1,
        signal_keys=normalized_signal_keys,
        market=normalized_market or None,
        symbol_pool=normalized_symbol_pool_key or None,
        closed=closed,
        sort_by="direction_return",
        sort_order="desc",
        start_year=start_year,
        end_year=end_year,
        start_date=start_date,
        end_date=end_date,
        direction=normalized_direction,
        min_holding_days=min_holding_days,
        max_holding_days=max_holding_days,
        min_direction_return=min_direction_return,
        max_direction_return=max_direction_return,
        min_win_rate=min_win_rate,
        min_signal_count=min_signal_count,
        event_type=event_type,
        sectors=normalized_sectors,
        market_cap_bucket=normalized_market_cap_bucket or None,
        pe_bucket=normalized_pe_bucket or None,
        symbol=symbol,
        capital_limits=capital_limits,
        return_equity_scope=True,
    ) if use_read_model else None
    if read_model_dataset is not None:
        read_model_response = {
            "days": safe_days,
            "start_year": time_window["label"].get("start_year"),
            "end_year": time_window["label"].get("end_year"),
            "start_date": time_window["label"].get("start_date"),
            "end_date": time_window["label"].get("end_date"),
            "window_mode": time_window["mode"],
            "direction": normalized_direction,
            # PnL 聚合只消费主键；全量字段仅为 open-position top 10 保留。
            "items": [{"segment_id": int(segment_id)} for segment_id in read_model_dataset["segment_ids"]],
            "open_items": list(read_model_dataset["open_items"]),
            "equity_scope": True,
            "daily_closes_by_series": {},
            "count": int(read_model_dataset["count"]),
            "capital_excluded_count": 0,
            "capital_excluded_by_currency": {},
        }
        _equity_curve_dataset_cache.set(equity_curve_cache_key, read_model_response)
        return read_model_response

    market_expr = _recent_segment_market_sql_expr().label("market_code")
    currency_expr = func.upper(func.coalesce(MarketDataSeries.currency, "")).label("currency")
    # direction_return = since_ret（做多）或 -since_ret（做空/避险），与共享路径一致。
    direction_return = case(
        (MarketDataSignalSegment.since_ret.is_(None), None),
        (MarketDataSignalSegment.signal == 1, MarketDataSignalSegment.since_ret),
        else_=MarketDataSignalSegment.since_ret * -1,
    ).label("direction_return")

    # 进行中持仓的盯市价：取 series.last_bar_time 对应 bar 的 close。
    # outerjoin 兼容尚无最新 bar 的 series（理论上 1d 主流程不会出现）。
    latest_bar = aliased(MarketDataBar)
    latest_close_expr = func.coalesce(latest_bar.adj_close, latest_bar.close).label("latest_close")

    if time_window["mode"] in {"year_range", "date_range"}:
        date_filter = (
            (MarketDataSignalSegment.start_time >= cutoff_start)
            & (MarketDataSignalSegment.start_time < cutoff_end)
        )
    else:
        date_filter = MarketDataSignalSegment.start_time >= cutoff_start

    statement = (
        select(
            MarketDataSignalSegment.id.label("segment_id"),
            MarketDataSignalSegment.series_id.label("series_id"),
            MarketDataSignalSegment.signal_key.label("signal_key"),
            MarketDataSignalSegment.start_time.label("start_time"),
            MarketDataSignalSegment.end_time.label("end_time"),
            MarketDataSignalSegment.signal.label("signal"),
            MarketDataSignalSegment.signal_status.label("signal_status"),
            MarketDataSignalSegment.since_ret.label("since_ret"),
            MarketDataSignalSegment.start_price.label("start_price"),
            MarketDataSignalSegment.end_price.label("end_price"),
            MarketDataSignalSegment.max_time.label("max_time"),
            MarketDataSeries.last_bar_time.label("latest_bar_time"),
            market_expr,
            currency_expr,
            Instrument.symbol.label("symbol"),
            Instrument.name.label("name"),
            direction_return,
            latest_close_expr,
        )
        .join(MarketDataSeries, MarketDataSeries.id == MarketDataSignalSegment.series_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .outerjoin(
            latest_bar,
            (latest_bar.series_id == MarketDataSeries.id)
            & (latest_bar.bar_time == MarketDataSeries.last_bar_time),
        )
        .where(MarketDataSeries.interval == "1d", date_filter)
        # 稳定的 ``(start_time desc, id desc)`` 顺序保证事件链 ``cumulative_*
        # 累加与原路径完全一致；与共享 ``_fetch_recent_signal_segments_dataset``
        # 用的 ``start_time desc`` 等价。
        .order_by(MarketDataSignalSegment.start_time.desc(), MarketDataSignalSegment.id.desc())
    )
    if normalized_signal_keys:
        statement = statement.where(MarketDataSignalSegment.signal_key.in_(normalized_signal_keys))
    if symbol_pool:
        statement = (
            statement
            .join(SymbolPoolMember, SymbolPoolMember.symbol == Instrument.symbol)
            .join(SymbolPool, SymbolPool.id == SymbolPoolMember.pool_id)
            .where(SymbolPool.pool_key == symbol_pool)
        )
    if closed is not None:
        statement = statement.where(MarketDataSignalSegment.signal_status == (0 if closed else 1))
    if normalized_direction != "all":
        statement = statement.where(MarketDataSignalSegment.signal == (1 if normalized_direction == "buy" else 0))
    normalized_symbol = str(symbol or "").strip().upper()
    if normalized_symbol:
        statement = statement.where(Instrument.symbol == normalized_symbol)

    with open_session() as session:
        rows = session.execute(statement).all()
        items = _rows_to_equity_curve_items(
            rows=rows,
            normalized_event_type=str(event_type or "").strip(),
            normalized_market=normalized_market,
            min_holding_days=min_holding_days,
            max_holding_days=max_holding_days,
            min_direction_return=min_direction_return,
            max_direction_return=max_direction_return,
        )
        capital_excluded_count = 0
        capital_excluded_by_currency: dict[str, dict[str, object]] = {}
        if capital_limits:
            items, capital_excluded_count, capital_excluded_by_currency = _filter_items_by_capital_limit(
                items, capital_limits,
            )
        if min_signal_count is not None:
            counts_by_symbol: dict[str, int] = {}
            for item in items:
                symbol_key = str(item.get("symbol") or "")
                counts_by_symbol[symbol_key] = counts_by_symbol.get(symbol_key, 0) + 1
            items = [
                item for item in items
                if counts_by_symbol.get(str(item.get("symbol") or ""), 0) >= int(min_signal_count)
            ]
        # 合约胜率二次过滤：先用现有过滤后的窗口算 symbol 胜率，再丢不足阈值的段。
        # 收益曲线和 segments 数据保持同口径，与 sortby ``win_rate:desc`` 对齐。
        if min_win_rate is not None:
            symbol_win_rate: dict[str, float | None] = {}
            evaluables_by_symbol: dict[str, list[float]] = {}
            for item in items:
                symbol_key = str(item.get("symbol") or "")
                ret = item.get("direction_return")
                if ret is None:
                    continue
                evaluables_by_symbol.setdefault(symbol_key, []).append(float(ret))
            for symbol_key, rets in evaluables_by_symbol.items():
                wins = [r for r in rets if r > 0]
                symbol_win_rate[symbol_key] = (
                    round(len(wins) * 100 / len(rets), 2) if rets else None
                )
            items = [
                item for item in items
                if (rate := symbol_win_rate.get(str(item.get("symbol") or ""))) is not None
                and rate >= float(min_win_rate)
            ] if items else items
        daily_closes_by_series, daily_timeline = _fetch_equity_curve_price_history(session, items) if load_daily_closes else ({}, [])

    equity_curve_response: dict[str, object] = {
        "days": safe_days,
        "start_year": time_window["label"].get("start_year"),
        "end_year": time_window["label"].get("end_year"),
        "start_date": time_window["label"].get("start_date"),
        "end_date": time_window["label"].get("end_date"),
        "window_mode": time_window["mode"],
        "direction": normalized_direction,
        "items": items,
        "daily_closes_by_series": daily_closes_by_series,
        "daily_timeline": daily_timeline,
        "count": len(items),
        "capital_excluded_count": capital_excluded_count,
        "capital_excluded_by_currency": capital_excluded_by_currency,
    }
    _equity_curve_dataset_cache.set(equity_curve_cache_key, equity_curve_response)
    return equity_curve_response

def _rows_to_equity_curve_items(
    *,
    rows: list[object],
    normalized_event_type: str,
    normalized_market: str,
    min_holding_days: int | None,
    max_holding_days: int | None,
    min_direction_return: float | None,
    max_direction_return: float | None,
) -> list[dict[str, object]]:
    """把 Core 直查行转换成 ``_build_signal_equity_curve`` 期望的 dict 形态。

    字段集合与 ``_serialize_recent_signal_segment_row`` 的子集一致：
    仅保留曲线绘制 + capital filter 真正读取的列，避免 ORM 反射 + 25+ 字段
    序列化的开销。

    性能：signal_key 重复 lookup 走本地缓存（去 762 行 × 2 次
    ``get_signal_definition`` / ``SIGNAL_DEFINITIONS.get``）。
    """

    items: list[dict[str, object]] = []
    # signal_key 是上游已归一化字符串（IN 过滤已锁定到已知 key 集合），但 row.signal_key
    # 可能来自 SQL 列类型（驱动返回的对象），逐行 strip().lower() + dict 索引仍是不必要开销。
    # 用单层 dict cache 命中重复 key。
    signal_lookup_cache: dict[str, SignalDefinition | None] = {}

    for row in rows:
        market_code = str(row.market_code or "").strip().upper() or normalized_market or ""
        currency = str(row.currency or "").strip().upper()
        if not currency:
            currency = _SIGNAL_SEGMENT_MARKET_CURRENCIES.get(market_code, "")
        if normalized_market and market_code != normalized_market:
            continue

        start_time = row.start_time
        end_time = row.end_time
        latest_bar_time = row.latest_bar_time
        holding_days: int | None = None
        if start_time and end_time:
            holding_days = (end_time.date() - start_time.date()).days
        elif start_time and latest_bar_time:
            holding_days = (latest_bar_time.date() - start_time.date()).days
        if min_holding_days is not None and (holding_days is None or holding_days < min_holding_days):
            continue
        if max_holding_days is not None and (holding_days is None or holding_days > max_holding_days):
            continue

        direction_return_val = row.direction_return
        if direction_return_val is not None:
            direction_return_val = float(direction_return_val)
        if min_direction_return is not None and (
            direction_return_val is None or direction_return_val < min_direction_return
        ):
            continue
        if max_direction_return is not None and (
            direction_return_val is None or direction_return_val > max_direction_return
        ):
            continue

        signal_val = int(row.signal or 0)
        is_long = signal_val == 1
        signal_key_str = str(row.signal_key)
        # 本地缓存：重复 signal_key（如全表都用同一 key）只查一次 SIGNAL_DEFINITIONS。
        # 这里 ``signal_key_str`` 已知是归一化字符串（上游已 strip().lower() 后入库），
        # 直接 dict 索引 SIGNAL_DEFINITIONS；缓存 miss 时再走 ``.get`` 避免抛错。
        cached = signal_lookup_cache.get(signal_key_str)
        if cached is None and signal_key_str not in signal_lookup_cache:
            cached = SIGNAL_DEFINITIONS.get(signal_key_str)
            signal_lookup_cache[signal_key_str] = cached
        definition = cached
        signal_label = definition.display_name if definition is not None else signal_key_str
        direction_label = "做多" if is_long else "做空/避险"
        entry_event_type = ""
        if definition is not None and definition.event_types:
            entry_event_type = definition.event_types[0] if is_long else (
                definition.event_types[1] if len(definition.event_types) > 1 else ""
            )
        if normalized_event_type and entry_event_type != normalized_event_type:
            continue

        items.append({
            "segment_id": int(row.segment_id),
            "series_id": int(row.series_id),
            "symbol": str(row.symbol or ""),
            "name": str(row.name or ""),
            "market": market_code,
            "market_label": _SIGNAL_SEGMENT_MARKET_LABELS.get(market_code, market_code),
            "currency": currency,
            "signal_key": signal_key_str,
            "signal_label": signal_label,
            "signal": signal_val,
            "direction": "buy" if is_long else "sell",
            "direction_label": direction_label,
            "signal_status": int(row.signal_status or 0),
            "start_time": start_time.isoformat(sep=" ") if start_time else "",
            "end_time": end_time.isoformat(sep=" ") if end_time else "",
            "start_price": _jsonable_number(row.start_price),
            "end_price": _jsonable_number(row.end_price),
            "since_ret": _jsonable_number(row.since_ret),
            "direction_return": direction_return_val,
            "max_time": row.max_time.isoformat(sep=" ") if row.max_time else "",
            "latest_date": latest_bar_time.date().isoformat() if latest_bar_time else "",
            "latest_close": _jsonable_number(row.latest_close),
            "entry_event_type": entry_event_type,
        })

    return items

def _fetch_equity_curve_price_history(
    session: Session,
    items: list[dict[str, object]],
) -> tuple[dict[int, list[tuple[datetime, float]]], list[datetime]]:
    """按序列的持仓范围读取复权价，独立保留全局交易日期轴。

    未平仓序列仍盯市至全局末日；独立日期查询保留空仓区间、不同市场交易日
    和首尾平坦曲线，不把减少价格传输量变成删减曲线点。
    """
    if not items:
        return {}, []
    ranges: dict[int, tuple[datetime, datetime]] = {}
    open_series: set[int] = set()
    for item in items:
        if item.get("series_id") is None:
            continue
        try:
            start = datetime.fromisoformat(str(item.get("start_time") or ""))
            end = datetime.fromisoformat(str(_signal_equity_mark_time(item) or ""))
        except ValueError:
            continue
        series_id = int(item["series_id"])
        previous = ranges.get(series_id, (start, end))
        ranges[series_id] = (min(start, previous[0]), max(end, previous[1]))
        if int(item.get("signal_status") or 0) != 0 or not item.get("end_time"):
            open_series.add(series_id)
    if not ranges:
        return {}, []
    global_start = min(start for start, _ in ranges.values())
    global_end = max(end for _, end in ranges.values())
    for series_id in open_series:
        ranges[series_id] = (ranges[series_id][0], global_end)
    scope_rows = [(series_id, start, end) for series_id, (start, end) in sorted(ranges.items())]
    if session.get_bind().dialect.name == "sqlite":
        # SQLite 不支持 VALUES 的列别名；小批 UNION 保持相同范围语义并避开复合查询上限。
        batches = [scope_rows[index:index + 400] for index in range(0, len(scope_rows), 400)]
    else:
        batches = [scope_rows]
    result: dict[int, list[tuple[datetime, float]]] = {}
    for batch in batches:
        if session.get_bind().dialect.name == "sqlite":
            scope = union_all(*[select(literal(sid).label("series_id"), literal(start).label("start_time"), literal(end).label("end_time")) for sid, start, end in batch]).subquery("equity_scope")
        else:
            scope = values(column("series_id", Integer), column("start_time", DateTime), column("end_time", DateTime), name="equity_scope").data(batch)
        statement = (
            select(MarketDataBar.series_id, MarketDataBar.bar_time, func.coalesce(MarketDataBar.adj_close, MarketDataBar.close))
            .join(scope, (MarketDataBar.series_id == scope.c.series_id)
                  & (MarketDataBar.bar_time >= scope.c.start_time)
                  & (MarketDataBar.bar_time <= scope.c.end_time))
            # 显式提供常量边界，让优化器在 VALUES 关联前使用序列/日期索引；
            # 只给关联范围会被估算成全行情表的并行顺序扫描。
            .where(MarketDataBar.series_id.in_([row[0] for row in batch]),
                   MarketDataBar.bar_time >= global_start, MarketDataBar.bar_time <= global_end)
            .order_by(MarketDataBar.series_id, MarketDataBar.bar_time)
        )
        if session.get_bind().dialect.name == "postgresql":
            # 每个序列分别使用 (series_id, bar_time) 索引。OFFSET 0 保留相关子查询
            # 边界，防止规划器把数千个范围展开为全行情扫描的 Hash Join。
            scoped_bars = (
                select(MarketDataBar.bar_time, func.coalesce(MarketDataBar.adj_close, MarketDataBar.close).label("close"))
                .where(MarketDataBar.series_id == scope.c.series_id,
                       MarketDataBar.bar_time >= scope.c.start_time, MarketDataBar.bar_time <= scope.c.end_time)
                .order_by(MarketDataBar.bar_time).offset(0).lateral("scoped_bars")
            )
            statement = (
                select(scope.c.series_id, scoped_bars.c.bar_time, scoped_bars.c.close)
                .select_from(scope.join(scoped_bars, true()))
                .order_by(scope.c.series_id, scoped_bars.c.bar_time)
            )
        for series_id, bar_time, close in session.execute(statement):
            result.setdefault(int(series_id), []).append((bar_time, float(close)))
    if all(start == global_start and end == global_end for start, end in ranges.values()):
        return result, sorted({bar_time for bars in result.values() for bar_time, _ in bars})
    statement = (
        select(MarketDataBar.bar_time).distinct()
        .where(
            MarketDataBar.series_id.in_(sorted(ranges)),
            MarketDataBar.bar_time >= global_start,
            MarketDataBar.bar_time <= global_end,
        )
        .order_by(MarketDataBar.bar_time)
    )
    return result, list(session.scalars(statement))

def fetch_recent_signal_segment_equity_curve(
    days: int = 60,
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
    resolution: str = "auto",
) -> dict[str, object]:
    """返回当前筛选条件下的收益曲线。

    性能说明：曲线接口只回 ``points``，不需要沪深300 benchmark、all-time
    symbol summary、symbol summary / top_symbols / 各 options 字典；
    因此走 ``_fetch_equity_curve_dataset`` 的轻量 Core 直查路径（段查询只 select
    曲线真正用到的 15 个列 + 4 张表的 join），过滤后再一次批量读取相关日线，
    避免 ORM 行反射、共享路径的额外聚合以及按段读取 K 线的 N+1 查询。
    """

    dataset = _fetch_equity_curve_dataset(
        days=days,
        signal_keys=signal_keys,
        market=market,
        symbol_pool=symbol_pool,
        closed=closed,
        start_year=start_year,
        end_year=end_year,
        start_date=start_date,
        end_date=end_date,
        direction=direction,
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
        load_daily_closes=True,
    )
    requested_resolution = str(resolution or "auto").strip().lower()
    curve_results = dataset.setdefault("curve_results", {})
    if requested_resolution in curve_results:
        return dict(curve_results[requested_resolution])
    items = list(dataset["items"])
    # 与读模型引入前一致：直接根据事实段和日线逐日盯市构造曲线。
    # 不使用 PostgreSQL 聚合函数，避免聚合表缺口或回填滞后改变页面金额与点位。
    points, open_positions = _build_signal_equity_curve(
        items,
        daily_closes_by_series=dict(dataset["daily_closes_by_series"]),
        daily_timeline=list(dataset.get("daily_timeline") or []),
    )
    # 按曲线时间跨度动态降采样：>3 年把逐日点分桶到 3 天 / 周；<=3 年保持逐日。
    # 无论哪种分辨率都对每桶事件明细截断（占响应体 ~98%），让响应体有界。
    bucket_days = 1
    if points:
        try:
            first_day = datetime.fromisoformat(str(points[0]["time"])).date()
            last_day = datetime.fromisoformat(str(points[-1]["time"])).date()
            span_days = (last_day - first_day).days
        except (ValueError, KeyError):
            span_days = 0
        bucket_days = {
            "daily": 1,
            "3d": 3,
            "weekly": 7,
            "monthly": 30,
        }.get(requested_resolution, _resolve_equity_point_bucket_days(span_days))
        points = _downsample_equity_points(
            points, bucket_days=bucket_days, sample_cap=_EQUITY_POINT_SAMPLE_CAP,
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
        "points": points,
        "point_resolution_days": bucket_days,
        "open_positions": open_positions,
    }
    curve_results[requested_resolution] = response
    return dict(response)
