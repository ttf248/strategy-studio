"""显式启用的信号读模型查询；页面继续默认读取事实表。"""
from __future__ import annotations

from strategy_studio.domains.signals.segment_statistics import _pick_recent_signal_segment_top_symbols

from strategy_studio.domains.signals.equity_calculation import _attach_research_curve_returns
from strategy_studio.domains.signals.segment_statistics import (
    _build_long_trade_amount_summaries,
    _build_recent_signal_segment_extremum_detail,
    _price_at_direction_return,
    _single_asset_delta_summary,
)
from strategy_studio.domains.signals.query_parameters import (
    _SIGNAL_SEGMENT_MARKET_LABELS,
    _normalize_recent_segment_direction,
    _normalize_recent_segment_market,
    _normalize_recent_segment_sort,
    _normalize_recent_segment_symbol_pool,
    _resolve_recent_segment_time_window,
)
from strategy_studio.domains.signals.calculation import _jsonable_number, get_signal_definition
from datetime import date
from sqlalchemy import case, select, exists, and_, func, or_, text, values, column
from sqlalchemy.exc import SQLAlchemyError
from strategy_studio.core.research_prices import RESEARCH_PRICE_BASIS
from strategy_studio.persistence.models import (
    SignalSegmentPoolMembership,
    SignalSegmentDailyPnl,
    SignalSegmentReadModel,
)
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.signal_read_models import aggregate_daily_pnl_for_segments
from strategy_studio.domains.symbols.service import ensure_fixed_symbol_pools
from strategy_studio.domains.signals.definitions import SIGNAL_DEFINITIONS


def _read_model_group_summary(row: object) -> dict[str, object]:
    """把 SQL 聚合行转换为 Signals KPI 与旧路径相同的基础字段。"""

    values = row._mapping if hasattr(row, "_mapping") else row
    get = values.get
    evaluable_count = int(get("evaluable_count") or 0)
    win_count = int(get("win_count") or 0)
    loss_count = int(get("loss_count") or 0)
    positive_sum = float(get("sum_positive_return") or 0.0)
    negative_sum = float(get("sum_negative_return") or 0.0)
    positive_count = int(get("positive_count") or 0)
    negative_count = int(get("negative_count") or 0)
    avg_win = positive_sum / positive_count if positive_count else None
    avg_loss = negative_sum / negative_count if negative_count else None
    return {
        "segment_count": int(get("segment_count") or 0),
        "closed_count": int(get("closed_count") or 0),
        "open_count": int(get("open_count") or 0),
        "evaluable_count": evaluable_count,
        "win_count": win_count,
        "loss_count": loss_count,
        "win_rate_pct": round(win_count * 100 / evaluable_count, 2) if evaluable_count else None,
        "avg_direction_return": float(get("avg_direction_return")) if get("avg_direction_return") is not None else None,
        "annualized_direction_return": (
            round(float(get("sum_direction_return")) / float(get("sum_holding_days")) * 365, 6)
            if get("sum_holding_days") not in {None, 0} else None
        ),
        "best_direction_return": float(get("best_direction_return")) if get("best_direction_return") is not None else None,
        "worst_direction_return": float(get("worst_direction_return")) if get("worst_direction_return") is not None else None,
        "sum_positive_return": round(positive_sum, 6) if evaluable_count else None,
        "sum_negative_return": round(negative_sum, 6) if evaluable_count else None,
        "avg_win_return": round(avg_win, 6) if avg_win is not None else None,
        "avg_loss_return": round(avg_loss, 6) if avg_loss is not None else None,
        "expectancy": (
            round((positive_sum + negative_sum) / evaluable_count, 6) if evaluable_count else None
        ),
        "profit_factor": (
            None if avg_loss is None else (0.0 if avg_win is None else round(avg_win / abs(avg_loss), 4))
        ),
        "avg_holding_days": float(get("avg_holding_days")) if get("avg_holding_days") is not None else None,
        "avg_max_gain": float(get("avg_max_gain")) if get("avg_max_gain") is not None else None,
        "avg_max_drawdown": float(get("avg_max_drawdown")) if get("avg_max_drawdown") is not None else None,
        # 资金占用需要按时间模拟买卖回款，仍由 capital_limits 的精确慢路径处理。
        "asset_delta_by_currency": {},
        "minimum_capital_by_currency": {},
    }

def _read_model_summary_statement(source, *group_columns):
    """构造可用于 overall / signal / market / symbol 的纯 SQL KPI 聚合。"""

    direction_return = source.c.direction_return
    return (
        select(
            *group_columns,
            func.count().label("segment_count"),
            func.count().filter(source.c.signal_status == 0).label("closed_count"),
            func.count().filter(source.c.signal_status == 1).label("open_count"),
            func.count(direction_return).label("evaluable_count"),
            func.count().filter(direction_return > 0).label("win_count"),
            func.count().filter(direction_return < 0).label("loss_count"),
            func.avg(direction_return).label("avg_direction_return"),
            func.max(direction_return).label("best_direction_return"),
            func.min(direction_return).label("worst_direction_return"),
            func.sum(case((direction_return > 0, direction_return), else_=0.0)).label("sum_positive_return"),
            func.sum(case((direction_return < 0, direction_return), else_=0.0)).label("sum_negative_return"),
            func.count().filter(direction_return > 0).label("positive_count"),
            func.count().filter(direction_return < 0).label("negative_count"),
            func.sum(direction_return).label("sum_direction_return"),
            func.sum(case((source.c.holding_days > 0, source.c.holding_days), else_=0)).label("sum_holding_days"),
            func.avg(source.c.holding_days).label("avg_holding_days"),
            func.avg(source.c.max_gain).label("avg_max_gain"),
            func.avg(source.c.max_drawdown).label("avg_max_drawdown"),
        )
        .select_from(source)
        .group_by(*group_columns)
    )

def _read_model_item(row: object) -> dict[str, object]:
    """将窄读模型行适配为页面既有的 segment 响应结构。"""

    values = row._mapping if hasattr(row, "_mapping") else row
    get = values.get
    signal_key = str(get("signal_key") or "")
    definition = SIGNAL_DEFINITIONS.get(signal_key)
    signal = int(get("signal") or 0)
    start_date = get("start_date")
    end_date = get("end_date")
    start_time = f"{start_date.isoformat()} 00:00:00" if start_date else ""
    end_time = f"{end_date.isoformat()} 00:00:00" if end_date else ""
    start_price = _jsonable_number(get("start_price"))
    end_price = _jsonable_number(get("end_price"))
    direction_return = _jsonable_number(get("direction_return"))
    max_gain = _jsonable_number(get("max_gain"))
    max_drawdown = _jsonable_number(get("max_drawdown"))
    multiplier = 1 if signal == 1 else -1
    return {
        "segment_id": int(get("segment_id")),
        "series_id": int(get("series_id")),
        "symbol": str(get("symbol") or ""),
        "name": str(get("instrument_name") or ""),
        "market": str(get("market") or ""),
        "market_label": _SIGNAL_SEGMENT_MARKET_LABELS.get(str(get("market") or ""), str(get("market") or "")),
        "currency": str(get("currency") or ""),
        "interval": "1d",
        "signal_key": signal_key,
        "signal_label": definition.display_name if definition else signal_key,
        "parameter_hash": str(get("parameter_hash") or ""),
        "signal": signal,
        "direction": "buy" if signal == 1 else "sell",
        "direction_label": "做多" if signal == 1 else "做空/避险",
        "signal_status": int(get("signal_status") or 0),
        "status_label": "进行中" if int(get("signal_status") or 0) == 1 else "已闭环",
        "start_time": start_time,
        "end_time": end_time,
        "start_price": start_price,
        "end_price": end_price,
        "since_ret": direction_return if signal == 1 else (-direction_return if direction_return is not None else None),
        "direction_return": direction_return,
        "is_win": bool(get("is_win")) if get("is_win") is not None else False,
        "max_gain": max_gain,
        "max_time": "",
        "max_drawdown": max_drawdown,
        "max_drawdown_time": "",
        "holding_days": int(get("holding_days")) if get("holding_days") is not None else None,
        "entry_event_type": (
            definition.event_types[0] if definition and signal == 1 and definition.event_types
            else (definition.event_types[1] if definition and signal != 1 and len(definition.event_types) > 1 else "")
        ),
        "latest_date": "",
        "latest_close": None,
        "calculation_details": {
            "price_basis": RESEARCH_PRICE_BASIS,
            "intraday_price_basis": "按 AdjClose / Close 比例复权的 High/Low",
            "direction_multiplier": multiplier,
            "interval_return": {"start_time": start_time, "end_time": end_time, "start_price": start_price, "end_price": end_price, "result": direction_return},
            "max_gain": {"start_time": start_time, "extreme_time": "", "start_price": start_price, "extreme_price": _price_at_direction_return(signal=signal, start_price=start_price, direction_return=max_gain), "result": max_gain},
            "max_drawdown": {"start_time": start_time, "extreme_time": "", "start_price": start_price, "extreme_price": _price_at_direction_return(signal=signal, start_price=start_price, direction_return=max_drawdown), "result": max_drawdown},
        },
        "values": {},
    }

def _read_model_asset_delta_input(row_values) -> dict[str, object]:
    """把极轻量（asset_delta 计算用）的段行规整为 ``_build_long_trade_amount_summaries`` 输入。"""

    start_date = row_values.get("start_date")
    end_date = row_values.get("end_date")
    return {
        "symbol": str(row_values.get("symbol") or ""),
        "market": str(row_values.get("market") or ""),
        "currency": str(row_values.get("currency") or ""),
        "signal": int(row_values.get("signal") or 0),
        "signal_status": int(row_values.get("signal_status") or 0),
        "start_price": _jsonable_number(row_values.get("start_price")),
        "end_price": _jsonable_number(row_values.get("end_price")),
        "start_time": f"{start_date.isoformat()} 00:00:00" if start_date else "",
        "end_time": f"{end_date.isoformat()} 00:00:00" if end_date else None,
    }

def fetch_signal_segment_search_read_model(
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
    return_all_items: bool = False,
    return_equity_scope: bool = False,
) -> dict[str, object] | None:
    """Search 的 PostgreSQL 快路径；读模型未就绪或资金模拟时返回 ``None`` 回退。"""

    # 资金限制是按事件顺序变更可用资金的状态机，不能用普通窗口函数等价替换。
    if capital_limits:
        return None
    safe_days = min(max(int(days), 1), 3650)
    safe_page = max(int(page), 1)
    safe_page_size = min(max(int(page_size), 1), 100)
    time_window = _resolve_recent_segment_time_window(
        days=safe_days, start_year=start_year, end_year=end_year, start_date=start_date, end_date=end_date,
    )
    normalized_market = _normalize_recent_segment_market(market)
    normalized_direction = _normalize_recent_segment_direction(direction)
    # 基础面筛选已移除，保留空值仅兼容旧调用签名。
    normalized_sectors: list[str] = []
    normalized_market_cap_bucket = ""
    normalized_pe_bucket = ""
    normalized_sort_by, normalized_sort_order = _normalize_recent_segment_sort(sort_by, sort_order)
    # 下列排序依赖 benchmark / 全历史 symbol 汇总，保留旧路径以保持口径。
    if normalized_sort_by not in {"since_ret", "direction_return", "max_gain", "max_drawdown", "start_time", "end_time", "holding_days", "win_rate"}:
        return None

    try:
        with open_session() as session:
            if session.get_bind().dialect.name != "postgresql":
                return None
            ensure_fixed_symbol_pools()
            normalized_pool = _normalize_recent_segment_symbol_pool(session, symbol_pool)
            filters = [SignalSegmentReadModel.start_date >= time_window["cutoff_start"].date()]
            if time_window["cutoff_end"] is not None:
                filters.append(SignalSegmentReadModel.start_date < time_window["cutoff_end"].date())
            normalized_keys = [get_signal_definition(str(key)).key for key in signal_keys or [] if str(key).strip()]
            if normalized_keys:
                filters.append(SignalSegmentReadModel.signal_key.in_(normalized_keys))
            if normalized_market:
                filters.append(SignalSegmentReadModel.market == normalized_market)
            if normalized_pool:
                filters.append(exists(select(SignalSegmentPoolMembership.segment_id).where(
                    SignalSegmentPoolMembership.segment_id == SignalSegmentReadModel.segment_id,
                    SignalSegmentPoolMembership.pool_key == normalized_pool,
                )))
            if closed is not None:
                filters.append(SignalSegmentReadModel.signal_status == (0 if closed else 1))
            if normalized_direction != "all":
                filters.append(SignalSegmentReadModel.signal == (1 if normalized_direction == "buy" else 0))
            if symbol:
                filters.append(SignalSegmentReadModel.symbol == str(symbol).strip().upper())
            if min_holding_days is not None:
                filters.append(SignalSegmentReadModel.holding_days >= int(min_holding_days))
            if max_holding_days is not None:
                filters.append(SignalSegmentReadModel.holding_days <= int(max_holding_days))
            if min_direction_return is not None:
                filters.append(SignalSegmentReadModel.direction_return >= float(min_direction_return))
            if max_direction_return is not None:
                filters.append(SignalSegmentReadModel.direction_return <= float(max_direction_return))
            if event_type:
                pairs = []
                for key, definition in SIGNAL_DEFINITIONS.items():
                    for signal_value, event in enumerate(definition.event_types[:2]):
                        if str(event) == str(event_type).strip():
                            pairs.append(and_(SignalSegmentReadModel.signal_key == key, SignalSegmentReadModel.signal == (1 if signal_value == 0 else 0)))
                filters.append(or_(*pairs) if pairs else False)

            base = select(SignalSegmentReadModel).where(*filters).subquery("signal_search_base")
            stats = select(
                base,
                func.count().over(partition_by=base.c.symbol).label("symbol_segment_count"),
                func.count(base.c.direction_return).over(partition_by=base.c.symbol).label("symbol_evaluable_count"),
                func.count().filter(base.c.direction_return > 0).over(partition_by=base.c.symbol).label("symbol_win_count"),
            ).subquery("signal_search_stats")
            eligible_filters = []
            if min_signal_count is not None:
                eligible_filters.append(stats.c.symbol_segment_count >= int(min_signal_count))
            if min_win_rate is not None:
                eligible_filters.extend((stats.c.symbol_evaluable_count > 0, stats.c.symbol_win_count * 100.0 / stats.c.symbol_evaluable_count >= float(min_win_rate)))
            filtered = select(stats).where(*eligible_filters).subquery("signal_search_filtered")
            total = int(session.scalar(select(func.count()).select_from(filtered)) or 0)
            if return_equity_scope:
                # 曲线 PnL 聚合只需要 segment_id；切勿把数万个段转换成页面对象。
                # 进行中持仓的右侧摘要本来只展示 10 条，因此单独限量读取。
                segment_ids = list(session.scalars(select(filtered.c.segment_id)))
                open_rows = session.execute(
                    select(filtered)
                    .where(filtered.c.signal_status == 1)
                    .order_by(filtered.c.start_date.desc(), filtered.c.segment_id.desc())
                    .limit(10)
                ).all()
                return {
                    "days": safe_days,
                    "start_year": time_window["label"].get("start_year"), "end_year": time_window["label"].get("end_year"),
                    "start_date": time_window["label"].get("start_date"), "end_date": time_window["label"].get("end_date"),
                    "window_mode": time_window["mode"], "direction": normalized_direction,
                    "segment_ids": segment_ids, "open_items": [_read_model_item(row) for row in open_rows],
                    "count": total, "capital_excluded_count": 0, "capital_excluded_by_currency": {},
                }
            if return_all_items:
                rows = session.execute(
                    select(filtered).order_by(filtered.c.start_date.desc(), filtered.c.segment_id.desc())
                ).all()
                return {
                    "days": safe_days,
                    "start_year": time_window["label"].get("start_year"), "end_year": time_window["label"].get("end_year"),
                    "start_date": time_window["label"].get("start_date"), "end_date": time_window["label"].get("end_date"),
                    "window_mode": time_window["mode"], "direction": normalized_direction,
                    "items": [_read_model_item(row) for row in rows], "count": total,
                    "capital_excluded_count": 0, "capital_excluded_by_currency": {},
                }
            sort_columns = {
                "since_ret": case((filtered.c.signal == 1, filtered.c.direction_return), else_=-filtered.c.direction_return),
                "direction_return": filtered.c.direction_return,
                "max_gain": filtered.c.max_gain,
                "max_drawdown": filtered.c.max_drawdown,
                "start_time": filtered.c.start_date,
                "end_time": filtered.c.end_date,
                "holding_days": filtered.c.holding_days,
                "win_rate": case((filtered.c.symbol_evaluable_count > 0, filtered.c.symbol_win_count * 100.0 / filtered.c.symbol_evaluable_count), else_=None),
            }
            sort_column = sort_columns[normalized_sort_by]
            sort_order_clause = sort_column.desc().nulls_last() if normalized_sort_order == "desc" else sort_column.asc().nulls_last()
            page_rows = session.execute(
                select(filtered)
                .order_by(sort_order_clause, filtered.c.start_date.desc(), filtered.c.segment_id.desc())
                .limit(safe_page_size).offset((safe_page - 1) * safe_page_size)
            ).all()
            summary_row = session.execute(_read_model_summary_statement(filtered)).one()
            summary = _read_model_group_summary(summary_row)
            summary["segment_count_by_year"] = [
                {"year": int(row.year), "count": int(row.count)}
                for row in session.execute(
                    select(func.extract("year", filtered.c.start_date).label("year"), func.count().label("count"))
                    .group_by(func.extract("year", filtered.c.start_date)).order_by(func.extract("year", filtered.c.start_date))
                )
            ]
            for key, column in (("by_signal_key", filtered.c.signal_key), ("by_market", filtered.c.market)):
                summary[key] = {
                    str(row[0]): _read_model_group_summary(row)
                    for row in session.execute(_read_model_summary_statement(filtered, column))
                }
            symbol_rows = session.execute(
                _read_model_summary_statement(filtered, filtered.c.symbol, filtered.c.instrument_name, filtered.c.market)
                .order_by(func.count().desc()).limit(2000)
            ).all()
            # 极值段 / 首末段定位：单次 ``DISTINCT ON (symbol)`` 即可拿到每个 symbol
            # 的最新 / 最早 / 最大 / 最小收益对应的 closed 段。PG 计划在 (symbol) + 少量
            # ORDER BY column 上能命中 ``ix_signal_segment_read_search_*_cover``。
            def _select_distinct_symbol_rows(order_columns):
                stmt = (
                    select(filtered)
                    .distinct(filtered.c.symbol)
                    .order_by(filtered.c.symbol, *order_columns)
                )
                return session.execute(stmt).all()

            oldest_rows = _select_distinct_symbol_rows([filtered.c.start_date.asc()])
            latest_rows = _select_distinct_symbol_rows([filtered.c.start_date.desc()])
            best_rows = _select_distinct_symbol_rows([filtered.c.direction_return.desc().nulls_last()])
            worst_rows = _select_distinct_symbol_rows([filtered.c.direction_return.asc().nulls_last()])

            def _rows_by_symbol(rows):
                return {str(row._mapping["symbol"]): _read_model_item(row) for row in rows}

            oldest_by_symbol = _rows_by_symbol(oldest_rows)
            latest_by_symbol = _rows_by_symbol(latest_rows)
            best_by_symbol = _rows_by_symbol(best_rows)
            worst_by_symbol = _rows_by_symbol(worst_rows)

            # 合约金额变动 (long-only 固定研究本金) 仍需基于全量段逐段计算：
            # 拉一份当前筛选下的轻量列（start/end 价、币种、方向），按 symbol 分组后
            # 走 ``_build_long_trade_amount_summaries``，与 legacy 路径口径完全一致。
            asset_inputs_rows = session.execute(
                select(
                    filtered.c.segment_id,
                    filtered.c.symbol,
                    filtered.c.market,
                    filtered.c.currency,
                    filtered.c.signal,
                    filtered.c.signal_status,
                    filtered.c.start_price,
                    filtered.c.end_price,
                    filtered.c.start_date,
                    filtered.c.end_date,
                )
            ).all()
            items_for_asset_delta = [_read_model_asset_delta_input(row._mapping) for row in asset_inputs_rows]
            asset_inputs_grouped: dict[str, list[dict[str, object]]] = {}
            for item in items_for_asset_delta:
                asset_inputs_grouped.setdefault(str(item.get("symbol") or ""), []).append(item)
            asset_delta_by_symbol: dict[str, dict[str, object]] = {}
            for symbol_key, group_items in asset_inputs_grouped.items():
                asset_buckets, _ = _build_long_trade_amount_summaries(group_items)
                asset_delta_by_symbol[symbol_key] = _single_asset_delta_summary(asset_buckets)

            by_symbol: dict[str, dict[str, object]] = {}
            for row in symbol_rows:
                row_values = row._mapping
                symbol_key = str(row_values["symbol"])
                latest = latest_by_symbol.get(symbol_key)
                oldest = oldest_by_symbol.get(symbol_key)
                best = best_by_symbol.get(symbol_key)
                worst = worst_by_symbol.get(symbol_key)
                asset_delta = asset_delta_by_symbol.get(symbol_key) or {}
                by_symbol[symbol_key] = {
                    "symbol": symbol_key,
                    "name": str(row_values["instrument_name"] or ""),
                    "market": str(row_values["market"] or ""),
                    "market_label": _SIGNAL_SEGMENT_MARKET_LABELS.get(str(row_values["market"] or ""), str(row_values["market"] or "")),
                    **_read_model_group_summary(row),
                    "first_segment_start_time": oldest.get("start_time") if oldest else None,
                    "latest_segment_start_time": latest.get("start_time") if latest else None,
                    "latest_segment_end_time": latest.get("end_time") if latest else None,
                    "latest_signal_status": latest.get("signal_status") if latest else None,
                    "latest_direction": latest.get("direction") if latest else None,
                    "latest_direction_label": latest.get("direction_label") if latest else None,
                    "latest_entry_event_type": latest.get("entry_event_type") if latest else None,
                    "best_segment": _build_recent_signal_segment_extremum_detail(best),
                    "worst_segment": _build_recent_signal_segment_extremum_detail(worst),
                    "asset_delta_amount": asset_delta.get("asset_delta_amount"),
                    "asset_delta_currency": asset_delta.get("asset_delta_currency"),
                }
            summary["by_symbol"] = by_symbol
            items = [_read_model_item(row) for row in page_rows]
            pages = (total + safe_page_size - 1) // safe_page_size if total else 0
            return {
                "days": safe_days,
                "start_year": time_window["label"].get("start_year"), "end_year": time_window["label"].get("end_year"),
                "start_date": time_window["label"].get("start_date"), "end_date": time_window["label"].get("end_date"),
                "window_mode": time_window["mode"], "direction": normalized_direction,
                "items": items, "count": total, "total": total, "page": safe_page, "page_size": safe_page_size, "pages": pages,
                "sort_by": normalized_sort_by, "sort_order": normalized_sort_order,
                "summary": summary, "top_symbols": _pick_recent_signal_segment_top_symbols(by_symbol),
                "page_symbol_summaries": {item["symbol"]: by_symbol[item["symbol"]] for item in items if item["symbol"] in by_symbol},
                "all_time_symbol_summaries": {}, "capital_excluded_count": 0, "capital_excluded_by_currency": {},
            }
    except SQLAlchemyError:
        # 兼容滚动发布、读模型尚未回填和 PostgreSQL 计划异常；准确性优先于快路径。
        return None

def _equity_rollup_bucket_kind(
    items: list[dict[str, object]],
    *,
    resolution: str,
    fallback_span_days: int | None = None,
) -> str:
    """只在周/月桶真正减少聚合量时切换，3d 仍保留日线精度后再下采样。"""

    requested = str(resolution or "auto").strip().lower()
    if requested == "weekly":
        return "weekly"
    if requested == "monthly":
        return "monthly"
    if requested in {"daily", "3d"}:
        return "daily"
    # 即使窗口较短，数千段同时持仓也会使日 PnL 聚合扫描数百万行。
    # auto 以周桶优先保证交互响应；用户仍可显式 resolution=daily 获取逐日精度。
    if len(items) > 2_000:
        return "weekly"
    dates: list[date] = []
    for item in items:
        for key in ("start_time", "end_time", "latest_date"):
            raw = str(item.get(key) or "")[:10]
            try:
                dates.append(date.fromisoformat(raw))
            except ValueError:
                continue
    span_days = (max(dates) - min(dates)).days if len(dates) >= 2 else int(fallback_span_days or 0)
    if span_days > 3650:
        return "monthly"
    if span_days > 1826:
        return "weekly"
    return "daily"

def _aggregate_equity_pnl_via_pg_function(
    segment_ids: list[int],
    *,
    bucket_kind: str,
) -> list[dict[str, object]] | None:
    """调用迁移创建的 SQL function，并在桶覆盖不完整时拒绝混用数据。"""

    unique_ids = sorted(set(segment_ids))
    if not unique_ids:
        return []
    try:
        with open_session() as session:
            if session.get_bind().dialect.name != "postgresql":
                return None
            if bucket_kind == "daily":
                covered = int(session.scalar(
                    select(func.count(func.distinct(SignalSegmentDailyPnl.segment_id)))
                    .where(SignalSegmentDailyPnl.segment_id.in_(unique_ids))
                ) or 0)
            else:
                covered = int(session.scalar(text("""
                    SELECT count(DISTINCT segment_id)
                    FROM signal_segment_pnl_rollups
                    WHERE bucket_kind = :bucket_kind AND segment_id = ANY(:segment_ids)
                """), {"bucket_kind": bucket_kind, "segment_ids": unique_ids}) or 0)
            if covered != len(unique_ids):
                return None
            rows = session.execute(text("""
                SELECT bucket_date AS trade_date, currency, pnl_delta, return_delta,
                       entry_count, exit_count, buy_count, sell_count
                FROM aggregate_signal_segment_pnl(:segment_ids, :bucket_kind)
            """), {"segment_ids": unique_ids, "bucket_kind": bucket_kind}).mappings()
            return [dict(row) for row in rows]
    except SQLAlchemyError:
        return None

def _build_equity_curve_from_daily_pnl(
    items: list[dict[str, object]],
    *,
    bucket_kind: str = "daily",
) -> list[dict[str, object]] | None:
    """优先从 PostgreSQL 日/周/月增量表构造曲线；覆盖不完整时回退 K 线。"""

    segment_ids = [int(item["segment_id"]) for item in items if item.get("segment_id") is not None]
    if not segment_ids:
        return []
    rows = _aggregate_equity_pnl_via_pg_function(segment_ids, bucket_kind=bucket_kind)
    if rows is None and bucket_kind == "daily":
        # 新函数尚未部署、SQLite 测试或滚动发布窗口复用旧的完整覆盖检查。
        try:
            with open_session() as session:
                rows = aggregate_daily_pnl_for_segments(session, segment_ids=segment_ids)
        except Exception:
            return None
    if rows is None:
        return None

    equity_amounts: dict[str, float] = {}
    points: list[dict[str, object]] = []
    current_date: object | None = None
    date_counts = {"entries": 0, "exits": 0, "buy": 0, "sell": 0}

    def append_point() -> None:
        if current_date is None:
            return
        points.append({
            "time": f"{current_date.isoformat()} 00:00:00",
            "equity_amounts": {key: round(value, 2) for key, value in equity_amounts.items()},
            "entries_here": [],
            "exits_here": [],
            "entries_count": date_counts["entries"],
            "exits_count": date_counts["exits"],
            "buy_count": date_counts["buy"],
            "sell_count": date_counts["sell"],
        })

    for row in rows:
        trade_date = row["trade_date"]
        if current_date is not None and trade_date != current_date:
            append_point()
            date_counts = {"entries": 0, "exits": 0, "buy": 0, "sell": 0}
        current_date = trade_date
        currency = str(row["currency"] or "")
        if currency:
            equity_amounts[currency] = equity_amounts.get(currency, 0.0) + float(row["pnl_delta"])
        date_counts["entries"] += int(row["entry_count"])
        date_counts["exits"] += int(row["exit_count"])
        date_counts["buy"] += int(row["buy_count"])
        date_counts["sell"] += int(row["sell_count"])
    append_point()
    _attach_research_curve_returns(points, items)
    return points
