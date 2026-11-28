"""最近自然日信号事件与按合约聚合的轻量回测收益。

首页 / 报告库的"近期信号"轻量回测收益预览。事件与匹配逻辑与
``domains.signals.query_cache`` 共用同一份 signal_definitions 数据。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import aliased

from strategy_studio.domains.dashboard.page_summary import infer_market_code
from strategy_studio.domains.signals.query_cache import list_signal_definitions
from strategy_studio.persistence.models import (
    BacktestReport,
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalEvent,
)
from strategy_studio.persistence.session import open_session


_RECENT_SIGNAL_MARKET_LABELS = {
    "US": "美股",
    "HK": "港股",
    "CN": "A股",
    "JP": "日股",
}
_RECENT_SIGNAL_SORT_FIELDS = {"direction_return_pct", "signal_date"}
_RECENT_SIGNAL_SORT_ORDERS = {"asc", "desc"}

def _now() -> datetime:
    return datetime.now(UTC)


def _build_recent_signal_catalog(
    signal_definitions: list[dict[str, object]],
) -> tuple[dict[str, dict[str, object]], set[str], set[str]]:
    """整理信号目录，供最近信号列表统一做筛选和买卖方向判断。"""
    catalog: dict[str, dict[str, object]] = {}
    buy_types: set[str] = set()
    sell_types: set[str] = set()
    for item in signal_definitions:
        signal_key = str(item.get("key") or "").strip().lower()
        if not signal_key:
            continue
        event_types = [str(value).strip() for value in item.get("event_types") or [] if str(value).strip()]
        label = str(item.get("display_name") or signal_key)
        catalog[signal_key] = {
            "key": signal_key,
            "label": label,
            "event_types": event_types,
        }
        if event_types:
            buy_types.add(event_types[0])
        if len(event_types) > 1:
            sell_types.add(event_types[1])
    return catalog, buy_types, sell_types


def _normalize_recent_signal_keys(
    signal_keys: list[str] | None,
    *,
    catalog: dict[str, dict[str, object]],
) -> list[str]:
    """标准化筛选条件；显式传入未知信号时直接报错。"""
    normalized: list[str] = []
    for raw_key in signal_keys or []:
        signal_key = str(raw_key or "").strip().lower()
        if not signal_key:
            continue
        if signal_key not in catalog:
            raise ValueError(f"不支持的行情信号：{raw_key}")
        if signal_key not in normalized:
            normalized.append(signal_key)
    return normalized


def _compute_recent_signal_return_pct(
    *,
    event_type: str,
    event_price: float | None,
    latest_close: float | None,
    sell_types: set[str],
) -> float | None:
    """首页混排列表按方向展示收益率：买入为正，卖出为负。"""
    if event_price is None or latest_close is None or event_price <= 0 or latest_close <= 0:
        return None
    move_pct = abs(latest_close / event_price - 1) * 100
    direction = -1.0 if event_type in sell_types else 1.0
    return round(move_pct * direction, 4)


def _compute_recent_signal_direction_return_pct(
    *,
    event_type: str,
    event_price: float | None,
    latest_close: float | None,
    sell_types: set[str],
) -> float | None:
    """按信号方向计算收益：买入看上涨，卖出看下跌，正值表示方向正确。"""
    if event_price is None or latest_close is None or event_price <= 0 or latest_close <= 0:
        return None
    raw_return_pct = (latest_close / event_price - 1) * 100
    if event_type in sell_types:
        return round(raw_return_pct * -1, 4)
    return round(raw_return_pct, 4)


def _normalize_recent_signal_sort(sort_by: str | None, sort_order: str | None) -> tuple[str, str]:
    normalized_sort_by = str(sort_by or "direction_return_pct").strip().lower()
    normalized_sort_order = str(sort_order or "desc").strip().lower()
    if normalized_sort_by not in _RECENT_SIGNAL_SORT_FIELDS:
        raise ValueError(f"不支持的信号排序字段：{sort_by}")
    if normalized_sort_order not in _RECENT_SIGNAL_SORT_ORDERS:
        raise ValueError(f"不支持的信号排序方向：{sort_order}")
    return normalized_sort_by, normalized_sort_order


def _normalize_recent_signal_market(market: str | None) -> str:
    normalized = str(market or "").strip().upper()
    if not normalized:
        return ""
    if normalized in {"SH", "SZ", "BJ", "CN"}:
        return "CN"
    if normalized == "T":
        return "JP"
    if normalized not in _RECENT_SIGNAL_MARKET_LABELS:
        raise ValueError(f"不支持的市场筛选：{market}")
    return normalized


def _resolve_recent_signal_market(exchange: object, symbol: object) -> str:
    inferred = infer_market_code(exchange, symbol)
    normalized = str(inferred or "").strip().upper()
    if normalized in {"SH", "SZ", "BJ", "CN"}:
        return "CN"
    if normalized == "T":
        return "JP"
    return normalized


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _build_recent_signal_item_payload(
    *,
    event_id: int,
    symbol: object,
    name: object,
    exchange: object,
    signal_key: str,
    event_type: object,
    event_label: object,
    event_bar_time: datetime,
    event_price: float | None,
    latest_bar_time: datetime | None,
    latest_close: float | None,
    instrument_id: int,
    parameter_hash: object,
    report_by_scope: dict[tuple[int, str, str], int],
    catalog: dict[str, dict[str, object]],
    sell_types: set[str],
) -> dict[str, object]:
    item_catalog = catalog.get(signal_key)
    is_sell = str(event_type) in sell_types
    market_code = _resolve_recent_signal_market(exchange, symbol)
    direction_return_pct = _compute_recent_signal_direction_return_pct(
        event_type=str(event_type),
        event_price=event_price,
        latest_close=latest_close,
        sell_types=sell_types,
    )
    return {
        "event_id": int(event_id),
        "symbol": str(symbol),
        "name": str(name or ""),
        "market": market_code,
        "market_label": _RECENT_SIGNAL_MARKET_LABELS.get(market_code, market_code),
        "signal_key": signal_key,
        "signal_label": str(item_catalog["label"]) if item_catalog else (str(event_label or signal_key)),
        "event_type": str(event_type),
        "signal_date": event_bar_time.date().isoformat(),
        "event_price": event_price,
        "latest_date": latest_bar_time.date().isoformat() if latest_bar_time else "",
        "latest_close": latest_close,
        "return_pct": _compute_recent_signal_return_pct(
            event_type=str(event_type),
            event_price=event_price,
            latest_close=latest_close,
            sell_types=sell_types,
        ),
        "direction_return_pct": direction_return_pct,
        "is_direction_win": direction_return_pct is not None and direction_return_pct > 0,
        "direction": "sell" if is_sell else "buy",
        "direction_label": "卖出" if is_sell else "买入",
        "report_id": report_by_scope.get(
            (int(instrument_id), signal_key, str(parameter_hash))
        ),
    }


def _build_recent_signal_contract_items_from_query_rows(
    *,
    rows: list[Mapping[str, object]],
    report_by_scope: dict[tuple[int, str, str], int],
    catalog: dict[str, dict[str, object]],
    buy_types: set[str],
    sell_types: set[str],
) -> list[dict[str, object]]:
    """按合约聚合窗口内多次买卖事件，并计算轻量回测收益。

    近期机会表只需要窗口内事件级收益预览，不读取完整 K 线历史。这里采用
    与正式信号回测一致的多头现货方向：买入事件满仓入场，卖出事件平仓；
    窗口结束仍持仓时，用最新日线收盘价做标记收益。
    """

    grouped: dict[tuple[int, int, str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in rows:
        signal_key = str(row["signal_key"] or "").strip().lower()
        parameter_hash = str(row["parameter_hash"] or "")
        grouped[
            (
                int(row["series_id"]),
                int(row["instrument_id"]),
                signal_key,
                parameter_hash,
            )
        ].append(row)

    items: list[dict[str, object]] = []
    for (_, instrument_id, signal_key, parameter_hash), group_rows in grouped.items():
        ordered_rows = sorted(
            group_rows,
            key=lambda row: (
                row["event_bar_time"],
                int(row["event_id"]),
            ),
        )
        first_row = ordered_rows[0]
        latest_row = ordered_rows[-1]
        item_catalog = catalog.get(signal_key)
        latest_event_type = str(latest_row["event_type"])
        latest_is_sell = latest_event_type in sell_types
        market_code = _resolve_recent_signal_market(latest_row["exchange"], latest_row["symbol"])
        latest_close = _optional_float(latest_row["latest_close"])
        latest_bar_time = latest_row["latest_bar_time"]  # type: ignore[assignment]

        equity = 1.0
        position_units = 0.0
        entry_count = 0
        closed_trade_count = 0
        first_entry_price: float | None = None
        last_exit_price: float | None = None
        compact_events: list[dict[str, object]] = []

        for row in ordered_rows:
            event_type = str(row["event_type"])
            event_price = _optional_float(row["event_price"])
            event_bar_time = row["event_bar_time"]  # type: ignore[assignment]
            compact_events.append(
                {
                    "event_id": int(row["event_id"]),
                    "event_type": event_type,
                    "signal_date": event_bar_time.date().isoformat(),  # type: ignore[union-attr]
                    "price": event_price,
                    "direction": "sell" if event_type in sell_types else "buy",
                }
            )
            if event_price is None or event_price <= 0:
                continue
            if event_type in buy_types:
                if position_units <= 0:
                    position_units = equity / event_price
                    entry_count += 1
                    if first_entry_price is None:
                        first_entry_price = event_price
            elif event_type in sell_types and position_units > 0:
                equity = position_units * event_price
                position_units = 0.0
                closed_trade_count += 1
                last_exit_price = event_price

        open_position = position_units > 0
        final_equity = position_units * latest_close if open_position and latest_close is not None else equity
        aggregate_return_pct = round((final_equity - 1.0) * 100, 4) if entry_count > 0 else None
        trade_count = closed_trade_count + (1 if open_position else 0)

        items.append(
            {
                "event_id": int(latest_row["event_id"]),
                "series_id": int(first_row["series_id"]),
                "symbol": str(latest_row["symbol"]),
                "name": str(latest_row["name"] or ""),
                "market": market_code,
                "market_label": _RECENT_SIGNAL_MARKET_LABELS.get(market_code, market_code),
                "signal_key": signal_key,
                "signal_label": str(item_catalog["label"]) if item_catalog else str(latest_row["event_label"] or signal_key),
                "event_type": latest_event_type,
                "signal_date": latest_row["event_bar_time"].date().isoformat(),  # type: ignore[union-attr]
                "first_signal_date": first_row["event_bar_time"].date().isoformat(),  # type: ignore[union-attr]
                "last_signal_date": latest_row["event_bar_time"].date().isoformat(),  # type: ignore[union-attr]
                "event_price": _optional_float(latest_row["event_price"]),
                "first_entry_price": first_entry_price,
                "last_exit_price": last_exit_price,
                "latest_date": latest_bar_time.date().isoformat() if latest_bar_time else "",
                "latest_close": latest_close,
                "return_pct": aggregate_return_pct,
                "direction_return_pct": aggregate_return_pct,
                "is_direction_win": aggregate_return_pct is not None and aggregate_return_pct > 0,
                "direction": "sell" if latest_is_sell else "buy",
                "direction_label": "卖出" if latest_is_sell else "买入",
                "event_count": len(ordered_rows),
                "trade_count": trade_count,
                "closed_trade_count": closed_trade_count,
                "open_position": open_position,
                "events": compact_events,
                "report_id": report_by_scope.get(
                    (instrument_id, signal_key, parameter_hash)
                ),
            }
        )
    return items


def _sort_recent_signal_items(
    items: list[dict[str, object]],
    *,
    sort_by: str,
    sort_order: str,
) -> list[dict[str, object]]:
    reverse = sort_order == "desc"
    if sort_by == "signal_date":
        return sorted(items, key=lambda item: str(item.get("signal_date") or ""), reverse=reverse)
    empty_value = float("-inf") if reverse else float("inf")
    return sorted(
        items,
        key=lambda item: float(item["direction_return_pct"]) if item.get("direction_return_pct") is not None else empty_value,
        reverse=reverse,
    )


def _build_recent_signal_summary(items: list[dict[str, object]]) -> dict[str, object]:
    buy_items = [item for item in items if item.get("direction") == "buy"]
    sell_items = [item for item in items if item.get("direction") == "sell"]
    trade_count = sum(int(item.get("trade_count") or 0) for item in items)
    event_count = sum(int(item.get("event_count") or 0) for item in items)
    win_count = sum(1 for item in items if item.get("is_direction_win") is True)
    evaluable_count = sum(1 for item in items if item.get("direction_return_pct") is not None)

    def win_payload(scope_items: list[dict[str, object]]) -> tuple[int, int, float | None]:
        count = len(scope_items)
        win_count = sum(1 for item in scope_items if item.get("is_direction_win") is True)
        return count, win_count, round(win_count * 100 / count, 2) if count else None

    buy_count, buy_win_count, buy_win_rate = win_payload(buy_items)
    sell_count, sell_win_count, sell_win_rate = win_payload(sell_items)
    return {
        "buy_count": buy_count,
        "buy_win_count": buy_win_count,
        "buy_win_rate_pct": buy_win_rate,
        "sell_count": sell_count,
        "sell_win_count": sell_win_count,
        "sell_win_rate_pct": sell_win_rate,
        "contract_count": len(items),
        "event_count": event_count,
        "trade_count": trade_count,
        "win_count": win_count,
        "win_rate_pct": round(win_count * 100 / evaluable_count, 2) if evaluable_count else None,
    }


def fetch_recent_signal_events(
    days: int = 20,
    signal_keys: list[str] | None = None,
    market: str | None = None,
    sort_by: str | None = "direction_return_pct",
    sort_order: str | None = "desc",
) -> dict[str, object]:
    """查询最近自然日信号事件，并按首页选定口径排序。"""
    safe_days = min(max(int(days), 1), 120)
    cutoff = datetime.combine(date.today() - timedelta(days=safe_days - 1), datetime.min.time())
    signal_definitions = list_signal_definitions()
    catalog, buy_types, sell_types = _build_recent_signal_catalog(signal_definitions)
    normalized_signal_keys = _normalize_recent_signal_keys(signal_keys, catalog=catalog)
    normalized_market = _normalize_recent_signal_market(market)
    normalized_sort_by, normalized_sort_order = _normalize_recent_signal_sort(sort_by, sort_order)
    selected_catalog_items = [
        catalog[signal_key]
        for signal_key in normalized_signal_keys
    ] if normalized_signal_keys else list(catalog.values())
    target_event_types = {
        str(event_type)
        for item in selected_catalog_items
        for event_type in item.get("event_types", [])
        if str(event_type)
    }
    with open_session() as session:
        latest_bar = aliased(MarketDataBar)
        event_statement = (
            select(
                MarketDataSignalEvent.id.label("event_id"),
                MarketDataSignalEvent.signal_key.label("signal_key"),
                MarketDataSignalEvent.parameter_hash.label("parameter_hash"),
                MarketDataSignalEvent.series_id.label("series_id"),
                MarketDataSignalEvent.bar_time.label("event_bar_time"),
                MarketDataSignalEvent.event_type.label("event_type"),
                MarketDataSignalEvent.label.label("event_label"),
                MarketDataSignalEvent.price.label("event_price"),
                Instrument.id.label("instrument_id"),
                Instrument.symbol.label("symbol"),
                Instrument.name.label("name"),
                Instrument.exchange.label("exchange"),
                latest_bar.bar_time.label("latest_bar_time"),
                func.coalesce(latest_bar.adj_close, latest_bar.close).label("latest_close"),
            )
            .join(MarketDataSeries, MarketDataSeries.id == MarketDataSignalEvent.series_id)
            .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
            .outerjoin(
                latest_bar,
                (latest_bar.series_id == MarketDataSeries.id)
                & (latest_bar.bar_time == MarketDataSeries.last_bar_time),
            )
            .where(
                MarketDataSeries.interval == "1d",
                MarketDataSignalEvent.bar_time >= cutoff,
                MarketDataSignalEvent.event_type.in_(target_event_types),
            )
            .order_by(MarketDataSignalEvent.bar_time.desc())
        )
        if normalized_signal_keys:
            event_statement = event_statement.where(MarketDataSignalEvent.signal_key.in_(normalized_signal_keys))
        rows = list(session.execute(event_statement).mappings().all())

        report_scopes = {
            (int(row["instrument_id"]), str(row["signal_key"]), str(row["parameter_hash"]))
            for row in rows
        }
        report_by_scope: dict[tuple[int, str, str], int] = {}
        if report_scopes:
            report_rows = session.execute(
                select(
                    BacktestReport.id,
                    BacktestReport.instrument_id,
                    BacktestReport.signal_key,
                    BacktestReport.signal_parameter_hash,
                )
                .where(
                    BacktestReport.backtest_mode == "signal",
                    tuple_(
                        BacktestReport.instrument_id,
                        BacktestReport.signal_key,
                        BacktestReport.signal_parameter_hash,
                    ).in_(report_scopes),
                )
                .order_by(BacktestReport.created_at.desc())
            ).all()
            for report_id, instrument_id, signal_key, signal_parameter_hash in report_rows:
                report_by_scope.setdefault(
                    (int(instrument_id), str(signal_key), str(signal_parameter_hash)),
                    int(report_id),
                )

        items = _build_recent_signal_contract_items_from_query_rows(
            rows=rows,
            report_by_scope=report_by_scope,
            catalog=catalog,
            buy_types=buy_types,
            sell_types=sell_types,
        )
    market_options = [
        {"key": market_code, "label": _RECENT_SIGNAL_MARKET_LABELS.get(market_code, market_code)}
        for market_code in sorted({str(item.get("market") or "").strip().upper() for item in items if str(item.get("market") or "").strip()})
    ]
    if normalized_market:
        items = [item for item in items if str(item.get("market") or "").strip().upper() == normalized_market]
    summary = _build_recent_signal_summary(items)
    items = _sort_recent_signal_items(items, sort_by=normalized_sort_by, sort_order=normalized_sort_order)
    signal_options = [
        {"key": str(item["key"]), "label": str(item["label"])}
        for item in sorted(catalog.values(), key=lambda value: str(value["label"]))
    ]
    payload = {
        "days": safe_days,
        "items": items,
        "count": len(items),
        "event_count": sum(int(item.get("event_count") or 0) for item in items),
        "summary": summary,
        "sort_by": normalized_sort_by,
        "sort_order": normalized_sort_order,
        "signal_options": signal_options,
        "market_options": market_options,
    }
    return payload


def fetch_recent_buy_signals(
    days: int = 20,
    signal_keys: list[str] | None = None,
    market: str | None = None,
    sort_by: str | None = "direction_return_pct",
    sort_order: str | None = "desc",
) -> dict[str, object]:
    """兼容旧调用名；当前首页已扩展为买卖信号统一列表。"""
    return fetch_recent_signal_events(
        days=days,
        signal_keys=signal_keys,
        market=market,
        sort_by=sort_by,
        sort_order=sort_order,
    )


__all__ = [
    "fetch_recent_signal_events",
    "fetch_recent_buy_signals",
]
