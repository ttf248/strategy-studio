"""信号段纯统计、金额归因和序列化。"""
from __future__ import annotations

from strategy_studio.domains.signals.query_parameters import (
    _SIGNAL_SEGMENT_MARKET_CURRENCIES,
    _SIGNAL_SEGMENT_MARKET_LABELS,
    _resolve_recent_segment_currency,
    _resolve_recent_segment_market,
)
from strategy_studio.domains.signals.calculation import _jsonable_number, get_signal_definition
from datetime import date, datetime
from functools import cmp_to_key
import numpy as np
from strategy_studio.core.research_prices import RESEARCH_PRINCIPAL, RESEARCH_PRICE_BASIS
from strategy_studio.persistence.models import (
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalSegment,
)

def _segment_direction_return(segment: MarketDataSignalSegment) -> float | None:
    since_ret = _jsonable_number(segment.since_ret)
    if since_ret is None:
        return None
    return since_ret if int(segment.signal) == 1 else -since_ret

def _price_at_direction_return(
    *,
    signal: int,
    start_price: float | None,
    direction_return: float | None,
) -> float | None:
    """根据方向收益反推极值价，供原接口返回可核对的计算明细。"""

    if start_price is None or direction_return is None:
        return None
    multiplier = 1.0 if signal == 1 else -1.0
    return round(start_price * (1.0 + multiplier * direction_return), 8)

def _build_segment_calculation_details(
    *,
    segment: MarketDataSignalSegment,
    latest_bar: MarketDataBar | None,
    direction_return: float | None,
) -> dict[str, object]:
    signal = int(segment.signal)
    start_price = _jsonable_number(segment.start_price)
    end_price = _jsonable_number(segment.end_price)
    max_gain = _jsonable_number(segment.max_gain)
    max_drawdown = _jsonable_number(segment.max_drawdown)
    end_time = segment.end_time.isoformat(sep=" ") if segment.end_time else (
        latest_bar.bar_time.isoformat(sep=" ") if latest_bar else ""
    )
    price_basis = RESEARCH_PRICE_BASIS
    intraday_basis = "按 AdjClose / Close 比例复权的 High/Low"
    direction_multiplier = 1 if signal == 1 else -1
    return {
        "price_basis": price_basis,
        "intraday_price_basis": intraday_basis,
        "direction_multiplier": direction_multiplier,
        "interval_return": {
            "start_time": segment.start_time.isoformat(sep=" "),
            "end_time": end_time,
            "start_price": start_price,
            "end_price": end_price,
            "result": direction_return,
        },
        "max_gain": {
            "start_time": segment.start_time.isoformat(sep=" "),
            "extreme_time": segment.max_time.isoformat(sep=" ") if segment.max_time else "",
            "start_price": start_price,
            "extreme_price": _price_at_direction_return(
                signal=signal,
                start_price=start_price,
                direction_return=max_gain,
            ),
            "result": max_gain,
        },
        "max_drawdown": {
            "start_time": segment.start_time.isoformat(sep=" "),
            "extreme_time": segment.max_drawdown_time.isoformat(sep=" ") if segment.max_drawdown_time else "",
            "start_price": start_price,
            "extreme_price": _price_at_direction_return(
                signal=signal,
                start_price=start_price,
                direction_return=max_drawdown,
            ),
            "result": max_drawdown,
        },
    }

def _serialize_recent_signal_segment_row(
    *,
    segment: MarketDataSignalSegment,
    series: MarketDataSeries,
    instrument: Instrument,
    latest_bar: MarketDataBar | None,
    include_calc_details: bool = True,
) -> dict[str, object]:
    definition = get_signal_definition(str(segment.signal_key))
    market_code = _resolve_recent_segment_market(series, instrument)
    currency = _resolve_recent_segment_currency(series, market_code)
    direction_return = _segment_direction_return(segment)
    holding_days = None
    if segment.start_time and segment.end_time:
        holding_days = (segment.end_time.date() - segment.start_time.date()).days
    elif segment.start_time and latest_bar:
        holding_days = (latest_bar.bar_time.date() - segment.start_time.date()).days
    entry_event_type = definition.event_types[0] if int(segment.signal) == 1 else definition.event_types[1] if len(definition.event_types) > 1 else ""
    if include_calc_details:
        calculation_details = _build_segment_calculation_details(
            segment=segment,
            latest_bar=latest_bar,
            direction_return=direction_return,
        )
    else:
        calculation_details = None
    return {
        "segment_id": int(segment.id),
        "series_id": int(series.id),
        "symbol": instrument.symbol,
        "name": instrument.name or "",
        "market": market_code,
        "market_label": _SIGNAL_SEGMENT_MARKET_LABELS.get(market_code, market_code),
        "currency": currency,
        "interval": series.interval,
        "signal_key": segment.signal_key,
        "signal_label": definition.display_name,
        "parameter_hash": segment.parameter_hash,
        "signal": int(segment.signal),
        "direction": "buy" if int(segment.signal) == 1 else "sell",
        "direction_label": "做多" if int(segment.signal) == 1 else "做空/避险",
        "signal_status": int(segment.signal_status),
        "status_label": "进行中" if int(segment.signal_status) == 1 else "已闭环",
        "start_time": segment.start_time.isoformat(sep=" "),
        "end_time": segment.end_time.isoformat(sep=" ") if segment.end_time else "",
        "start_price": _jsonable_number(segment.start_price),
        "end_price": _jsonable_number(segment.end_price),
        "since_ret": _jsonable_number(segment.since_ret),
        "direction_return": direction_return,
        "is_win": direction_return is not None and direction_return > 0,
        "max_gain": _jsonable_number(segment.max_gain),
        "max_time": segment.max_time.isoformat(sep=" ") if segment.max_time else "",
        "max_drawdown": _jsonable_number(segment.max_drawdown),
        "max_drawdown_time": segment.max_drawdown_time.isoformat(sep=" ") if segment.max_drawdown_time else "",
        "holding_days": holding_days,
        "entry_event_type": entry_event_type,
        "latest_date": latest_bar.bar_time.date().isoformat() if latest_bar else "",
        "latest_close": _jsonable_number(latest_bar.adj_close if latest_bar.adj_close is not None else latest_bar.close) if latest_bar else None,
        "calculation_details": calculation_details,
        "values": {},
    }

def _sort_recent_signal_segments(
    items: list[dict[str, object]],
    *,
    sort_by: str,
    sort_order: str,
    symbol_summaries: dict[str, dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    summary_field = {
        "best_return": "best_direction_return",
        "worst_return": "worst_direction_return",
        "win_rate": "win_rate_pct",
        "expectancy": "expectancy",
        "profit_factor": "profit_factor",
        "asset_delta": "asset_delta_amount",
    }.get(sort_by)

    def value_of(item: dict[str, object]) -> object:
        if summary_field:
            summary = (symbol_summaries or {}).get(str(item.get("symbol") or ""), {})
            if sort_by == "asset_delta":
                return summary.get("asset_delta_amount")
            return summary.get(summary_field)
        return item.get(sort_by)

    def compare(left: dict[str, object], right: dict[str, object]) -> int:
        left_value, right_value = value_of(left), value_of(right)
        if left_value is None and right_value is not None:
            return 1
        if right_value is None and left_value is not None:
            return -1
        if left_value is not None and right_value is not None:
            if sort_by in {"start_time", "end_time"}:
                compared = (str(left_value) > str(right_value)) - (str(left_value) < str(right_value))
            else:
                compared = (float(left_value) > float(right_value)) - (float(left_value) < float(right_value))
            if compared:
                return -compared if sort_order == "desc" else compared
        return int(left.get("segment_id") or 0) - int(right.get("segment_id") or 0)

    return sorted(items, key=cmp_to_key(compare))

def _build_recent_signal_segment_group_summary(
    group_items: list[dict[str, object]],
    *,
    annualization_start_date: date | None = None,
    annualization_end_date: date | None = None,
    include_amounts: bool = True,
) -> dict[str, object]:
    group_evaluable = [item for item in group_items if item.get("direction_return") is not None]
    group_wins = [item for item in group_evaluable if item.get("is_win") is True]
    group_returns = [float(item["direction_return"]) for item in group_evaluable]
    group_positives = [value for value in group_returns if value > 0]
    group_negatives = [value for value in group_returns if value < 0]
    group_holding_days = [
        float(item["holding_days"])
        for item in group_items
        if item.get("holding_days") is not None and isinstance(item["holding_days"], (int, float))
    ]
    group_annualized_pairs = [
        (float(item["direction_return"]), float(item["holding_days"]))
        for item in group_evaluable
        if item.get("holding_days") is not None
        and isinstance(item["holding_days"], (int, float))
        and float(item["holding_days"]) > 0
    ]
    group_max_gains = [
        float(item["max_gain"])
        for item in group_items
        if item.get("max_gain") is not None and isinstance(item["max_gain"], (int, float))
    ]
    group_max_drawdowns = [
        float(item["max_drawdown"])
        for item in group_items
        if item.get("max_drawdown") is not None and isinstance(item["max_drawdown"], (int, float))
    ]
    sum_positive = round(sum(group_positives), 6) if group_returns else None
    sum_negative = round(sum(group_negatives), 6) if group_returns else None
    avg_win_return = round(sum(group_positives) / len(group_positives), 6) if group_positives else None
    avg_loss_return = round(sum(group_negatives) / len(group_negatives), 6) if group_negatives else None
    expectancy = round((sum(group_positives) + sum(group_negatives)) / len(group_returns), 6) if group_returns else None
    if avg_loss_return is None:
        profit_factor = None
    elif avg_win_return is None:
        profit_factor = 0.0
    else:
        profit_factor = round(avg_win_return / abs(avg_loss_return), 4)
    if include_amounts:
        asset_delta_by_currency, minimum_capital_by_currency = _build_long_trade_amount_summaries(
            group_items,
            annualization_start_date=annualization_start_date,
            annualization_end_date=annualization_end_date,
        )
    else:
        asset_delta_by_currency, minimum_capital_by_currency = {}, {}
    return {
        "segment_count": len(group_items),
        "closed_count": len([item for item in group_items if int(item.get("signal_status") or 0) == 0]),
        "open_count": len([item for item in group_items if int(item.get("signal_status") or 0) == 1]),
        "evaluable_count": len(group_evaluable),
        "win_count": len(group_wins),
        "loss_count": len(group_negatives),
        "win_rate_pct": round(len(group_wins) * 100 / len(group_evaluable), 2) if group_evaluable else None,
        "avg_direction_return": round(sum(group_returns) / len(group_returns), 6) if group_returns else None,
        "annualized_direction_return": _annualized_direction_return(group_annualized_pairs),
        "best_direction_return": max(group_returns) if group_returns else None,
        "worst_direction_return": min(group_returns) if group_returns else None,
        "sum_positive_return": sum_positive,
        "sum_negative_return": sum_negative,
        "avg_win_return": avg_win_return,
        "avg_loss_return": avg_loss_return,
        "expectancy": expectancy,
        "profit_factor": profit_factor,
        "asset_delta_by_currency": asset_delta_by_currency,
        "minimum_capital_by_currency": minimum_capital_by_currency,
        "avg_holding_days": round(sum(group_holding_days) / len(group_holding_days), 1) if group_holding_days else None,
        "avg_max_gain": round(sum(group_max_gains) / len(group_max_gains), 6) if group_max_gains else None,
        "avg_max_drawdown": round(sum(group_max_drawdowns) / len(group_max_drawdowns), 6) if group_max_drawdowns else None,
    }

def _build_recent_signal_segment_count_by_year(
    items: list[dict[str, object]],
) -> list[dict[str, int]]:
    """按信号段开始年份统计信号出现次数。"""
    counts: dict[int, int] = {}
    for item in items:
        start_time = item.get("start_time")
        if not start_time:
            continue
        try:
            year = datetime.fromisoformat(str(start_time).replace("Z", "+00:00")).year
        except ValueError:
            continue
        counts[year] = counts.get(year, 0) + 1
    return [{"year": year, "count": counts[year]} for year in sorted(counts)]

def _build_recent_signal_segment_symbol_summary(
    group_items: list[dict[str, object]],
    *,
    include_amounts: bool = True,
) -> dict[str, object]:
    group_summary = _build_recent_signal_segment_group_summary(
        group_items,
        include_amounts=include_amounts,
    )
    latest_item = max(group_items, key=lambda item: str(item.get("start_time") or ""))
    oldest_item = min(group_items, key=lambda item: str(item.get("start_time") or ""))
    evaluable_items = [item for item in group_items if item.get("direction_return") is not None]
    best_item = max(evaluable_items, key=lambda item: float(item.get("direction_return") or 0.0)) if evaluable_items else None
    worst_item = min(evaluable_items, key=lambda item: float(item.get("direction_return") or 0.0)) if evaluable_items else None
    return {
        "symbol": str(latest_item.get("symbol") or ""),
        "name": str(latest_item.get("name") or ""),
        "market": str(latest_item.get("market") or ""),
        "market_label": str(latest_item.get("market_label") or ""),
        **group_summary,
        "first_segment_start_time": str(oldest_item.get("start_time") or "") or None,
        "latest_segment_start_time": str(latest_item.get("start_time") or "") or None,
        "latest_segment_end_time": str(latest_item.get("end_time") or "") or None,
        "latest_signal_status": int(latest_item["signal_status"]) if latest_item.get("signal_status") is not None else None,
        "latest_direction": str(latest_item.get("direction") or "") or None,
        "latest_direction_label": str(latest_item.get("direction_label") or "") or None,
        "latest_entry_event_type": str(latest_item.get("entry_event_type") or "") or None,
        "best_segment": _build_recent_signal_segment_extremum_detail(best_item),
        "worst_segment": _build_recent_signal_segment_extremum_detail(worst_item),
    }

def _build_recent_signal_segment_extremum_detail(item: dict[str, object] | None) -> dict[str, object] | None:
    if not item:
        return None
    return {
        "segment_id": int(item["segment_id"]) if item.get("segment_id") is not None else None,
        "symbol": str(item.get("symbol") or ""),
        "name": str(item.get("name") or ""),
        "market": str(item.get("market") or ""),
        "market_label": str(item.get("market_label") or ""),
        "signal_key": str(item.get("signal_key") or ""),
        "signal_label": str(item.get("signal_label") or ""),
        "direction": str(item.get("direction") or "") or None,
        "direction_label": str(item.get("direction_label") or "") or None,
        "signal_status": int(item["signal_status"]) if item.get("signal_status") is not None else None,
        "status_label": str(item.get("status_label") or "") or None,
        "start_time": str(item.get("start_time") or "") or None,
        "end_time": str(item.get("end_time") or "") or None,
        "holding_days": int(item["holding_days"]) if item.get("holding_days") is not None else None,
        "direction_return": float(item["direction_return"]) if item.get("direction_return") is not None else None,
        "max_gain": float(item["max_gain"]) if item.get("max_gain") is not None else None,
        "max_time": str(item.get("max_time") or "") or None,
        "max_drawdown": float(item["max_drawdown"]) if item.get("max_drawdown") is not None else None,
        "max_drawdown_time": str(item.get("max_drawdown_time") or "") or None,
        "entry_event_type": str(item.get("entry_event_type") or "") or None,
    }

def _build_recent_signal_segment_symbol_summary_map(
    items: list[dict[str, object]],
    *,
    include_amounts: bool = True,
) -> dict[str, dict[str, object]]:
    by_symbol: dict[str, list[dict[str, object]]] = {}
    for item in items:
        key = str(item.get("symbol") or "未知")
        by_symbol.setdefault(key, []).append(item)
    return {
        key: _build_recent_signal_segment_symbol_summary(
            group_items,
            include_amounts=include_amounts,
        )
        for key, group_items in by_symbol.items()
    }

def _annualized_direction_return(pairs: list[tuple[float, float]]) -> float | None:
    """按持仓天数折算简单年化方向收益。

    信号段不是连续净值曲线，且可能包含做空方向收益；这里采用
    ``累计方向收益 / 累计持仓天数 * 365``，避免短持仓段被复利公式放大。
    """

    total_holding_days = sum(holding_days for _, holding_days in pairs if holding_days > 0)
    if total_holding_days <= 0:
        return None
    total_return = sum(direction_return for direction_return, holding_days in pairs if holding_days > 0)
    return round(total_return / total_holding_days * 365, 6)

def _long_trade_amount_inputs(item: dict[str, object]) -> tuple[str, float, float, str, str | None] | None:
    """提取 long-only 固定本金研究金额计算所需字段。"""

    if int(item.get("signal") or 0) != 1:
        return None
    start_price = item.get("start_price")
    end_price = item.get("end_price")
    if not isinstance(start_price, (int, float)) or not isinstance(end_price, (int, float)):
        return None
    if not np.isfinite(start_price) or not np.isfinite(end_price) or start_price <= 0 or end_price <= 0:
        return None
    currency = str(item.get("currency") or "").strip().upper()
    if not currency:
        currency = _SIGNAL_SEGMENT_MARKET_CURRENCIES.get(str(item.get("market") or "").strip().upper(), "")
    if not currency:
        return None
    start_time = str(item.get("start_time") or "")
    if not start_time:
        return None
    end_time = str(item.get("end_time") or "") or None
    return currency, float(start_price), float(end_price), start_time, end_time

def _amount_annualized_return(
    *,
    delta_amount: float,
    minimum_capital: float,
    window_days: int,
) -> float | None:
    """按金额变动、最低资金和筛选天数计算简单平均年化。"""

    if minimum_capital <= 0 or window_days <= 0:
        return None
    annualized_return = delta_amount / minimum_capital / window_days * 365
    return round(annualized_return, 6)

def _parse_item_start_date(item: dict[str, object]) -> date | None:
    raw = str(item.get("start_time") or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return None

def _build_long_trade_amount_summaries(
    group_items: list[dict[str, object]],
    *,
    annualization_start_date: date | None = None,
    annualization_end_date: date | None = None,
) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, object]]]:
    """按币种计算固定研究本金 long-only 金额变动、最低资金和筛选窗口年化。"""

    asset_delta_by_currency, minimum_capital_by_currency = (
        _build_long_trade_amount_summaries_without_annualization(group_items)
    )
    if (
        annualization_start_date is None
        or annualization_end_date is None
        or annualization_end_date < annualization_start_date
    ):
        return asset_delta_by_currency, minimum_capital_by_currency

    # 年度金额统计只按 segment 的 start_time 分组。旧实现会为每个币种、每个
    # 年份反复扫描完整 group_items 并递归计算一次资金曲线；十年窗口的 symbol
    # 汇总会因此变成 O(币种 × 年数 × 段数)。先一次分组，再让每年只计算一次
    # 全币种汇总，输出口径与原来逐年递归调用保持一致。
    year_items: dict[int, list[dict[str, object]]] = {}
    for item in group_items:
        item_start = _parse_item_start_date(item)
        if item_start is not None:
            year_items.setdefault(item_start.year, []).append(item)

    year_summaries = {
        year: _build_long_trade_amount_summaries_without_annualization(items)
        for year, items in year_items.items()
    }
    window_days = (annualization_end_date - annualization_start_date).days + 1
    for currency, bucket in minimum_capital_by_currency.items():
        bucket["annualization_days"] = window_days
        bucket["annualized_return_pct"] = _amount_annualized_return(
            delta_amount=float(asset_delta_by_currency.get(currency, {}).get("delta_amount", 0.0)),
            minimum_capital=float(bucket.get("minimum_capital", 0.0)),
            window_days=window_days,
        )
        annualized_by_year: list[dict[str, object]] = []
        for year in range(annualization_start_date.year, annualization_end_date.year + 1):
            year_start = max(annualization_start_date, date(year, 1, 1))
            year_end = min(annualization_end_date, date(year, 12, 31))
            year_days = (year_end - year_start).days + 1
            year_assets, year_capitals = year_summaries.get(year, ({}, {}))
            year_asset_bucket = year_assets.get(currency, {})
            year_capital_bucket = year_capitals.get(currency, {})
            year_delta = float(year_asset_bucket.get("delta_amount", 0.0))
            year_min_cap = float(year_capital_bucket.get("minimum_capital", 0.0))
            annualized_by_year.append({
                "year": year,
                "days": year_days,
                "segment_count": int(year_capital_bucket.get("segment_count", 0)),
                "delta_amount": round(year_delta, 2),
                "minimum_capital": round(year_min_cap, 2),
                "annualized_return_pct": _amount_annualized_return(
                    delta_amount=year_delta,
                    minimum_capital=year_min_cap,
                    window_days=year_days,
                ),
            })
        bucket["annualized_by_year"] = annualized_by_year
    return asset_delta_by_currency, minimum_capital_by_currency

def _build_long_trade_amount_summaries_without_annualization(
    group_items: list[dict[str, object]],
) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, object]]]:
    """计算金额与资金占用基础桶，不构建筛选窗口的年度年化明细。"""

    asset_buckets: dict[str, dict[str, float | int]] = {}
    capital_buckets: dict[str, dict[str, object]] = {}
    cash_events: dict[str, list[tuple[str, int, float]]] = {}

    for item in group_items:
        inputs = _long_trade_amount_inputs(item)
        if inputs is None:
            continue
        currency, start_price, end_price, start_time, end_time = inputs
        entry_amount = RESEARCH_PRINCIPAL
        exit_or_mark_amount = RESEARCH_PRINCIPAL * end_price / start_price
        delta_amount = exit_or_mark_amount - entry_amount

        asset_bucket = asset_buckets.setdefault(currency, {
            "segment_count": 0,
            "invested_amount": 0.0,
            "exit_or_mark_amount": 0.0,
            "delta_amount": 0.0,
        })
        asset_bucket["segment_count"] = int(asset_bucket["segment_count"]) + 1
        asset_bucket["invested_amount"] = float(asset_bucket["invested_amount"]) + entry_amount
        asset_bucket["exit_or_mark_amount"] = float(asset_bucket["exit_or_mark_amount"]) + exit_or_mark_amount
        asset_bucket["delta_amount"] = float(asset_bucket["delta_amount"]) + delta_amount

        capital_bucket = capital_buckets.setdefault(currency, {
            "segment_count": 0,
            "gross_buy_amount": 0.0,
            "gross_sell_amount": 0.0,
            "open_position_cost": 0.0,
        })
        capital_bucket["segment_count"] = int(capital_bucket["segment_count"]) + 1
        capital_bucket["gross_buy_amount"] = float(capital_bucket["gross_buy_amount"]) + entry_amount
        cash_events.setdefault(currency, []).append((start_time, 1, -entry_amount))
        if int(item.get("signal_status") or 0) == 0 and end_time:
            capital_bucket["gross_sell_amount"] = float(capital_bucket["gross_sell_amount"]) + exit_or_mark_amount
            cash_events.setdefault(currency, []).append((end_time, 0 if end_time > start_time else 2, exit_or_mark_amount))
        else:
            capital_bucket["open_position_cost"] = float(capital_bucket["open_position_cost"]) + entry_amount

    minimum_capital_by_currency: dict[str, dict[str, object]] = {}
    for currency, bucket in capital_buckets.items():
        cash_balance = 0.0
        minimum_balance = 0.0
        for _, _, cash_flow in sorted(cash_events.get(currency, []), key=lambda event: (event[0], event[1])):
            cash_balance += cash_flow
            minimum_balance = min(minimum_balance, cash_balance)

        min_cap = -minimum_balance
        delta = float(asset_buckets.get(currency, {}).get("delta_amount", 0.0))
        if min_cap > 0:
            return_pct = delta / min_cap
            return_pct_val = round(return_pct, 6)
        else:
            return_pct_val = None

        minimum_capital_by_currency[currency] = {
            "segment_count": int(bucket["segment_count"]),
            "minimum_capital": round(min_cap, 2),
            "gross_buy_amount": round(float(bucket["gross_buy_amount"]), 2),
            "gross_sell_amount": round(float(bucket["gross_sell_amount"]), 2),
            "open_position_cost": round(float(bucket["open_position_cost"]), 2),
            "return_pct": return_pct_val,
            "annualized_return_pct": None,
            "annualization_days": None,
            "annualized_by_year": [],
        }

    asset_delta_by_currency = {
        currency: {
            "segment_count": int(bucket["segment_count"]),
            "invested_amount": round(float(bucket["invested_amount"]), 2),
            "exit_or_mark_amount": round(float(bucket["exit_or_mark_amount"]), 2),
            "delta_amount": round(float(bucket["delta_amount"]), 2),
        }
        for currency, bucket in asset_buckets.items()
    }
    return asset_delta_by_currency, minimum_capital_by_currency

def _single_asset_delta_summary(
    asset_delta_by_currency: dict[str, dict[str, object]],
) -> dict[str, object]:
    """把单合约的金额分桶压平为单一金额字段。"""

    entries = sorted(asset_delta_by_currency.items())
    if not entries:
        return {"asset_delta_amount": None, "asset_delta_currency": None}
    currency, bucket = entries[0]
    return {
        "asset_delta_amount": bucket.get("delta_amount"),
        "asset_delta_currency": currency,
    }

def _build_symbol_asset_delta_map(items: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    """按合约拆分当前筛选结果的 long-only 金额变动。"""

    # 此处只消费 long-only delta，不需要最低资金（后者需要按时间排序现金流）。
    # 直接单遍聚合，避免为每个 symbol 构造并排序资金事件。
    by_symbol: dict[str, dict[str, dict[str, float | int]]] = {}
    for item in items:
        symbol = str(item.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        inputs = _long_trade_amount_inputs(item)
        if inputs is None:
            continue
        currency, start_price, end_price, _, _ = inputs
        bucket = by_symbol.setdefault(symbol, {}).setdefault(currency, {
            "segment_count": 0,
            "invested_amount": 0.0,
            "exit_or_mark_amount": 0.0,
            "delta_amount": 0.0,
        })
        entry_amount = RESEARCH_PRINCIPAL
        exit_or_mark_amount = RESEARCH_PRINCIPAL * end_price / start_price
        bucket["segment_count"] = int(bucket["segment_count"]) + 1
        bucket["invested_amount"] = float(bucket["invested_amount"]) + entry_amount
        bucket["exit_or_mark_amount"] = float(bucket["exit_or_mark_amount"]) + exit_or_mark_amount
        bucket["delta_amount"] = float(bucket["delta_amount"]) + exit_or_mark_amount - entry_amount
    return {
        symbol: _single_asset_delta_summary({
            currency: {
                "segment_count": int(bucket["segment_count"]),
                "invested_amount": round(float(bucket["invested_amount"]), 2),
                "exit_or_mark_amount": round(float(bucket["exit_or_mark_amount"]), 2),
                "delta_amount": round(float(bucket["delta_amount"]), 2),
            }
            for currency, bucket in currency_buckets.items()
        })
        for symbol, currency_buckets in by_symbol.items()
    }

def _build_recent_signal_segment_summary(
    items: list[dict[str, object]],
    *,
    include_by_symbol: bool = True,
    annualization_start_date: date | None = None,
    annualization_end_date: date | None = None,
) -> dict[str, object]:
    evaluable = [item for item in items if item.get("direction_return") is not None]
    closed_items = [item for item in items if int(item.get("signal_status") or 0) == 0]
    open_items = [item for item in items if int(item.get("signal_status") or 0) == 1]
    wins = [item for item in evaluable if item.get("is_win") is True]
    returns = [float(item["direction_return"]) for item in evaluable]
    positives = [value for value in returns if value > 0]
    negatives = [value for value in returns if value < 0]
    annualized_pairs = [
        (float(item["direction_return"]), float(item["holding_days"]))
        for item in evaluable
        if item.get("holding_days") is not None
        and isinstance(item["holding_days"], (int, float))
        and float(item["holding_days"]) > 0
    ]
    sum_positive = round(sum(positives), 6) if positives else 0.0
    sum_negative = round(sum(negatives), 6) if negatives else 0.0
    avg_win_return = round(sum(positives) / len(positives), 6) if positives else None
    avg_loss_return = round(sum(negatives) / len(negatives), 6) if negatives else None
    expectancy = round((sum_positive + sum_negative) / len(returns), 6) if returns else None
    if avg_loss_return is None:
        profit_factor = None
    elif avg_win_return is None:
        profit_factor = 0.0
    else:
        profit_factor = round(avg_win_return / abs(avg_loss_return), 4)

    holding_days_values = [
        item["holding_days"] for item in items
        if item.get("holding_days") is not None and isinstance(item["holding_days"], (int, float))
    ]
    avg_holding_days = round(sum(holding_days_values) / len(holding_days_values), 1) if holding_days_values else None

    by_signal_key = {}
    for item in items:
        key = str(item.get("signal_key") or "未知")
        by_signal_key.setdefault(key, []).append(item)
    by_market = {}
    for item in items:
        key = str(item.get("market") or "未知")
        by_market.setdefault(key, []).append(item)
    asset_delta_by_currency, minimum_capital_by_currency = _build_long_trade_amount_summaries(
        items,
        annualization_start_date=annualization_start_date,
        annualization_end_date=annualization_end_date,
    )
    payload = {
        "segment_count": len(items),
        "closed_count": len(closed_items),
        "open_count": len(open_items),
        "evaluable_count": len(evaluable),
        "win_count": len(wins),
        "loss_count": len(negatives),
        "win_rate_pct": round(len(wins) * 100 / len(evaluable), 2) if evaluable else None,
        "avg_direction_return": round(sum(returns) / len(returns), 6) if returns else None,
        "annualized_direction_return": _annualized_direction_return(annualized_pairs),
        "best_direction_return": max(returns) if returns else None,
        "worst_direction_return": min(returns) if returns else None,
        "sum_positive_return": sum_positive if returns else None,
        "sum_negative_return": sum_negative if returns else None,
        "avg_win_return": avg_win_return,
        "avg_loss_return": avg_loss_return,
        "expectancy": expectancy,
        "profit_factor": profit_factor,
        "asset_delta_by_currency": asset_delta_by_currency,
        "minimum_capital_by_currency": minimum_capital_by_currency,
        "avg_holding_days": avg_holding_days,
        "segment_count_by_year": _build_recent_signal_segment_count_by_year(items),
        "by_signal_key": {
            k: _build_recent_signal_segment_group_summary(
                v,
                annualization_start_date=annualization_start_date,
                annualization_end_date=annualization_end_date,
            )
            for k, v in by_signal_key.items()
        },
        "by_market": {
            k: _build_recent_signal_segment_group_summary(
                v,
                annualization_start_date=annualization_start_date,
                annualization_end_date=annualization_end_date,
            )
            for k, v in by_market.items()
        },
    }
    if include_by_symbol:
        payload["by_symbol"] = _build_recent_signal_segment_symbol_summary_map(items)
    return payload

def _delta_amount(item: dict[str, object]) -> float | None:
    """计算信号段按 每段 10,000 本币研究本金的金额变动。"""
    sp = item.get("start_price")
    ep = item.get("end_price")
    if not isinstance(sp, (int, float)) or not isinstance(ep, (int, float)):
        return None
    if float(sp) <= 0:
        return None
    amt = (float(ep) / float(sp) - 1) * RESEARCH_PRINCIPAL
    direction = str(item.get("direction") or "")
    if direction in ("sell", "short"):
        amt = -amt
    return round(amt, 2)

def _build_trade_records(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """从已闭合信号段构建成交记录列表，按 exit_time 升序排列。"""
    records: list[dict[str, object]] = []
    for item in items:
        status = int(item.get("signal_status") or 0)
        end_time = item.get("end_time")
        if status != 0 or not end_time:
            continue
        da = _delta_amount(item)
        records.append({
            "entry_time": str(item.get("start_time") or ""),
            "exit_time": str(end_time),
            "symbol": str(item.get("symbol") or ""),
            "name": str(item.get("name") or ""),
            "direction": str(item.get("direction") or ""),
            "direction_label": str(item.get("direction_label") or ""),
            "direction_return": float(item.get("direction_return") or 0),
            "delta_amount": float(da) if da is not None else 0.0,
            "currency": str(item.get("currency") or "").strip().upper() or _SIGNAL_SEGMENT_MARKET_CURRENCIES.get(
                str(item.get("market") or "").strip().upper(), ""),
        })
    records.sort(key=lambda r: (str(r["exit_time"]), str(r["entry_time"])))
    return records

def _filter_items_by_capital_limit(
    items: list[dict[str, object]],
    capital_limits: dict[str, float],
) -> tuple[list[dict[str, object]], int, dict[str, dict[str, object]]]:
    """按市场资金限制过滤做多信号段。

    对每个有限制的市场：按 start_time 依次处理做多段，模拟先买后卖的资金
    回滚（买入占资、卖出回款）。资金不足时跳过该段并记入排除统计。
    非做多段（short / 避险）始终保留。

    Returns:
        (filtered_items, excluded_count, excluded_by_currency)
        excluded_by_currency = {currency: {"excluded_count": N, "excluded_delta_amount": X}}
    """
    if not capital_limits:
        return items, 0, {}

    by_market: dict[str, list[dict[str, object]]] = {}
    for item in items:
        by_market.setdefault(str(item.get("market") or ""), []).append(item)

    excluded_by_currency: dict[str, dict[str, object]] = {}
    filtered: list[dict[str, object]] = []
    total_excluded = 0

    for market, market_items in by_market.items():
        limit = capital_limits.get(market)
        if limit is None or limit <= 0:
            filtered.extend(market_items)
            continue

        # 分离做多段（需资金）和非做多段（始终保留）
        long_entries: list[dict[str, object]] = []
        non_long: list[dict[str, object]] = []
        for item in market_items:
            inputs = _long_trade_amount_inputs(item)
            if inputs is None:
                non_long.append(item)
                continue
            currency, start_price, end_price, start_time, end_time = inputs
            entry_amount = RESEARCH_PRINCIPAL
            exit_or_mark_amount = RESEARCH_PRINCIPAL * end_price / start_price
            is_closed = int(item.get("signal_status") or 0) == 0 and bool(end_time)
            long_entries.append({
                "item": item,
                "currency": currency,
                "entry_amount": entry_amount,
                "exit_or_mark_amount": exit_or_mark_amount,
                "delta_amount": exit_or_mark_amount - entry_amount,
                "start_time": start_time,
                "end_time": end_time or "",
                "is_closed": is_closed,
                "idx": len(long_entries),
            })

        # 建事件列表并按时间排序
        events: list[tuple[str, int, float, int]] = []
        for e in long_entries:
            events.append((e["start_time"], 0, e["entry_amount"], e["idx"]))
            if e["is_closed"]:
                events.append((e["end_time"], 1, e["exit_or_mark_amount"], e["idx"]))
        events.sort(key=lambda x: (x[0], 0 if x[1] == 1 and x[0] > long_entries[x[3]]["start_time"] else 1, x[3], x[1]))

        available = float(limit)
        included: set[int] = set()
        for time_str, typ, amount, idx in events:
            if typ == 0:  # 买入
                if available >= amount:
                    available -= amount
                    included.add(idx)
                else:
                    e = long_entries[idx]
                    cur = str(e["currency"])
                    stat = excluded_by_currency.setdefault(cur, {"excluded_count": 0, "excluded_delta_amount": 0.0})
                    stat["excluded_count"] = int(stat["excluded_count"]) + 1
                    stat["excluded_delta_amount"] = float(stat["excluded_delta_amount"]) + float(e["delta_amount"])
                    total_excluded += 1
            else:  # 卖出
                if idx in included:
                    available += amount

        for e in long_entries:
            if e["idx"] in included:
                filtered.append(e["item"])
        filtered.extend(non_long)

    return filtered, total_excluded, excluded_by_currency


def _pick_recent_signal_segment_top_symbols(
    symbol_summaries: dict[str, dict[str, object]],
    *,
    limit: int = 6,
) -> list[dict[str, object]]:
    """按当前筛选结果挑选顶部合约摘要，供 signals 页摘要卡片使用。"""

    items = list(symbol_summaries.values())
    items.sort(
        key=lambda item: (
            int(item.get("segment_count") or 0),
            str(item.get("latest_segment_start_time") or ""),
        ),
        reverse=True,
    )
    return items[:max(int(limit), 0)]

