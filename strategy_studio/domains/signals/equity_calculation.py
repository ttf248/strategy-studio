"""研究收益曲线、持仓与下采样计算。"""
from __future__ import annotations

from strategy_studio.domains.signals.segment_statistics import (
    _build_long_trade_amount_summaries_without_annualization,
    _delta_amount,
    _long_trade_amount_inputs,
)
from strategy_studio.domains.signals.query_parameters import _SIGNAL_SEGMENT_MARKET_CURRENCIES
from strategy_studio.domains.signals.calculation import _jsonable_number
from datetime import datetime
import numpy as np
from strategy_studio.core.research_prices import RESEARCH_PRINCIPAL

def _long_trade_delta_amount(item: dict[str, object]) -> tuple[str, float] | None:
    """计算 KPI 口径的 long-only 金额变动。"""
    inputs = _long_trade_amount_inputs(item)
    if inputs is None:
        return None
    currency, start_price, end_price, _, _ = inputs
    delta_amount = round((end_price / start_price - 1) * RESEARCH_PRINCIPAL, 2)
    return currency, delta_amount

def _signal_equity_mark_time(item: dict[str, object]) -> str | None:
    """为进行中做多段选择盯市时间，确保金额曲线终值与 KPI 对齐。"""
    for candidate in (
        item.get("end_time"),
        item.get("latest_date"),
        item.get("max_time"),
        item.get("start_time"),
    ):
        value = str(candidate or "").strip()
        if value:
            return value if len(value) > 10 else f"{value} 00:00:00"
    return None

def _attach_research_curve_returns(points: list[dict[str, object]], items: list[dict[str, object]]) -> None:
    """各币种独立计算百分数；不相加信号收益率，也不混合币种。"""
    _, capital = _build_long_trade_amount_summaries_without_annualization(items)
    for point in points:
        amounts = point.get("equity_amounts", {})
        point["equity_returns"] = {
            currency: round(float(amounts.get(currency, 0.0)) / float(bucket["minimum_capital"]) * 100, 6)
            for currency, bucket in capital.items() if float(bucket["minimum_capital"]) > 0
        }

def _build_signal_equity_curve(
    items: list[dict[str, object]],
    daily_closes_by_series: dict[int, list[tuple[datetime, float]]] | None = None,
    *,
    daily_timeline: list[datetime] | None = None,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """按每日收盘价构建已实现盈亏 + 持仓浮盈曲线。

    ``equity_amounts`` 与 KPI 保持相同的 long-only、每段 10,000 本币研究本金口径，但不再等到
    卖出或最后盯市日才确认整段收益：持仓期间每天按该序列的收盘价计算浮盈，平仓
    后转为已实现盈亏并继续保留在曲线上。``equity_returns`` 按各币种盈亏除以最低资金计算。

    日线由调用方一次批量读取；本函数只做线性时间扫描，不产生数据库 N+1 查询。
    单测或无日线场景可以省略 ``daily_closes_by_series``，此时用入场、出场和最终
    盯市价合成最小事件曲线。
    """
    if not items:
        return [], []

    entries_by_time: dict[datetime, list[dict[str, object]]] = {}
    exits_by_time: dict[datetime, list[dict[str, object]]] = {}
    closes_by_time: dict[datetime, dict[object, float]] = {}
    timeline: set[datetime] = set(daily_timeline or [])

    for series_id, bars in (daily_closes_by_series or {}).items():
        for bar_time, close in bars:
            if close is None:
                continue
            closes_by_time.setdefault(bar_time, {})[series_id] = float(close)
            timeline.add(bar_time)

    for item in items:
        sid = item.get("segment_id")
        start_time_text = str(item.get("start_time") or "")
        if not start_time_text:
            continue
        try:
            start_time = datetime.fromisoformat(start_time_text)
        except ValueError:
            continue
        end_time = item.get("end_time")
        direction_return = item.get("direction_return")
        dr_val = float(direction_return) if direction_return is not None else None
        symbol = str(item.get("symbol") or "")
        name = str(item.get("name") or "")
        direction = str(item.get("direction") or "")
        direction_label = str(item.get("direction_label") or "")
        currency = str(item.get("currency") or "").strip().upper()
        if not currency:
            currency = _SIGNAL_SEGMENT_MARKET_CURRENCIES.get(
                str(item.get("market") or "").strip().upper(), currency)
        status = int(item.get("signal_status") or 0)
        is_closed = status == 0 and bool(end_time)
        tooltip_delta_amount = _delta_amount(item) if is_closed else None
        long_trade_delta = _long_trade_delta_amount(item)
        # segment 元数据：start_price / end_price / since_ret / holding_days /
        # latest_close 用于 active_here 盯市快照；信号方向 / 持仓天数 让前端 tooltip
        # 直接展示完整合约详情。
        start_price_val = _jsonable_number(item.get("start_price"))
        end_price_val = _jsonable_number(item.get("end_price"))
        since_ret_val = _jsonable_number(item.get("since_ret"))
        holding_days_val = _equity_segment_holding_days(item)
        latest_date_val = str(item.get("latest_date") or "")
        latest_close_val = _jsonable_number(item.get("latest_close"))
        raw_long_delta = (
            (float(end_price_val) / float(start_price_val) - 1) * RESEARCH_PRINCIPAL
            if direction == "buy" and start_price_val is not None and start_price_val > 0 and end_price_val is not None
            else None
        )
        series_id_value = item.get("series_id")
        price_key: object = int(series_id_value) if series_id_value is not None else f"segment:{sid}"
        entry_event = {
            "time": start_time.isoformat(sep=" "),
            "sort_key": start_time.isoformat(sep=" "),
            "segment_id": sid,
            "price_key": price_key,
            "symbol": symbol,
            "name": name,
            "direction": direction,
            "direction_label": direction_label,
            "start_time": start_time.isoformat(sep=" "),
            "end_time": str(end_time) if end_time else "",
            "start_price": start_price_val,
            "end_price": end_price_val,
            "since_ret": since_ret_val,
            "holding_days": holding_days_val,
            "latest_date": latest_date_val,
            "latest_close": latest_close_val,
            "currency": currency,
            "direction_return": dr_val,
        }
        entries_by_time.setdefault(start_time, []).append(entry_event)
        timeline.add(start_time)

        # 入场日以信号段记录的 start_price 为准；数据库日线缺失时也能从 0 浮盈起画。
        if start_price_val is not None:
            closes_by_time.setdefault(start_time, {}).setdefault(price_key, float(start_price_val))

        if is_closed and dr_val is not None and end_time and tooltip_delta_amount is not None:
            try:
                exit_time = datetime.fromisoformat(str(end_time))
            except ValueError:
                exit_time = start_time
            exit_event = dict(entry_event)
            exit_event.update({
                "time": exit_time.isoformat(sep=" "),
                "sort_key": exit_time.isoformat(sep=" "),
                "direction_return": dr_val,
                "delta_amount": tooltip_delta_amount,
                "amount_curve_delta": raw_long_delta,
                "amount_curve_currency": long_trade_delta[0] if long_trade_delta is not None else None,
            })
            exits_by_time.setdefault(exit_time, []).append(exit_event)
            timeline.add(exit_time)
            if end_price_val is not None:
                closes_by_time.setdefault(exit_time, {})[price_key] = float(end_price_val)
        elif is_closed and end_time and long_trade_delta is not None:
            try:
                exit_time = datetime.fromisoformat(str(end_time))
            except ValueError:
                exit_time = start_time
            exit_event = dict(entry_event)
            exit_event.update({
                "time": exit_time.isoformat(sep=" "),
                "sort_key": exit_time.isoformat(sep=" "),
                "direction_return": dr_val,
                "delta_amount": None,
                "amount_curve_delta": raw_long_delta,
                "amount_curve_currency": long_trade_delta[0],
            })
            exits_by_time.setdefault(exit_time, []).append(exit_event)
            timeline.add(exit_time)
            if end_price_val is not None:
                closes_by_time.setdefault(exit_time, {})[price_key] = float(end_price_val)
        elif not is_closed:
            mark_time_text = _signal_equity_mark_time(item)
            if mark_time_text:
                try:
                    mark_time = datetime.fromisoformat(mark_time_text)
                except ValueError:
                    mark_time = start_time
                mark_price = end_price_val if end_price_val is not None else latest_close_val
                if mark_price is not None:
                    closes_by_time.setdefault(mark_time, {})[price_key] = float(mark_price)
                    timeline.add(mark_time)

    if not timeline:
        return [], []

    realized_amounts: dict[str, float] = {}
    latest_prices: dict[object, float] = {}
    points: list[dict[str, object]] = []
    active: dict[int | str, dict[str, object]] = {}
    for point_time in sorted(timeline):
        latest_prices.update(closes_by_time.get(point_time, {}))

        entries_here: list[dict[str, object]] = []
        for event in entries_by_time.get(point_time, []):
            active[event["segment_id"]] = event
            # 只回前端 equity-chart 真正消费的字段（symbol/name/direction/
            # direction_label/start_price/currency）；segment_id / start_time /
            # holding_days / since_ret 前端未用，长区间下这些冗余字段会让响应体
            # 膨胀数十 MB，故不再下发。
            entries_here.append({
                "symbol": event["symbol"], "name": event["name"],
                "direction": event["direction"], "direction_label": event["direction_label"],
                "start_price": event["start_price"], "currency": event["currency"],
            })

        exits_here: list[dict[str, object]] = []
        for event in exits_by_time.get(point_time, []):
            amount_delta = event.get("amount_curve_delta")
            amount_currency = str(event.get("amount_curve_currency") or "")
            if amount_delta is not None and amount_currency:
                realized_amounts[amount_currency] = realized_amounts.get(amount_currency, 0.0) + float(amount_delta)
            active.pop(event["segment_id"], None)
            tooltip_delta = event.get("delta_amount")
            # 同 entries_here：只回前端消费字段。exit 前端用 symbol/name/
            # direction/direction_label/start_price/end_price/holding_days/
            # direction_return/delta_amount/currency；segment_id / start_time /
            # end_time / since_ret 未用，删除以缩小长区间响应体。
            exits_here.append({
                "symbol": event["symbol"], "name": event["name"],
                "direction": event["direction"], "direction_label": event["direction_label"],
                "start_price": event["start_price"], "end_price": event["end_price"],
                "holding_days": event["holding_days"],
                "direction_return": event["direction_return"],
                "delta_amount": float(tooltip_delta) if tooltip_delta is not None else 0.0,
                "currency": event["currency"],
            })

        marked_amounts = dict(realized_amounts)
        for event in active.values():
            start_price = event.get("start_price")
            mark_price = latest_prices.get(event["price_key"])
            if start_price is None or mark_price is None or float(start_price) <= 0:
                continue
            if event["direction"] == "buy":
                currency_key = str(event.get("currency") or "")
                if currency_key:
                    # 内部保留原始精度，汇总后统一按分取整，与 KPI 的 SQL sum 口径一致。
                    marked_amounts[currency_key] = marked_amounts.get(currency_key, 0.0) + (
                        float(mark_price) / float(start_price) - 1
                    ) * RESEARCH_PRINCIPAL

        points.append({
            "time": point_time.isoformat(sep=" "),
            "equity_amounts": {k: round(v, 2) for k, v in marked_amounts.items()},
            "exits_here": exits_here,
            "entries_here": entries_here,
        })

    # 终态：所有仍持仓合约 → top N（按 start_time 倒序，最近入仓优先）。
    # 输出最近 N 条；如果全量 < N 则全部输出。响应体积有界。
    open_positions = _build_open_positions_summary(active, top_n=10)
    _attach_research_curve_returns(points, items)
    return points, open_positions

def _downsample_equity_points(
    points: list[dict[str, object]],
    *,
    bucket_days: int,
    sample_cap: int,
) -> list[dict[str, object]]:
    """把逐日曲线点按 ``bucket_days`` 分桶降采样。

    每个桶输出一个点：``equity_returns`` / ``equity_amounts`` 取桶内最后一天的累计值
    （曲线口径不变，仅时间分辨率变粗）；``entries_here`` / ``exits_here`` 聚合桶内
    全部事件后按顺序截断到 ``sample_cap``，并补 ``entries_count`` / ``exits_count``
    与热力图口径的 ``buy_count`` / ``sell_count``，让前端计数精确、tooltip 能提示
    「另有 N 笔」。

    ``bucket_days == 1`` 时保持逐日分辨率（曲线点不合并），但仍对单日事件明细
    截断——单日成交明细本就无法在 tooltip 全部展开，截断可让任意区间的响应体有界。
    """
    if not points:
        return points

    buckets: dict[int, list[dict[str, object]]] = {}
    order: list[int] = []
    for point in points:
        try:
            day_ordinal = datetime.fromisoformat(str(point.get("time") or "")).date().toordinal()
        except ValueError:
            day_ordinal = 0
        key = day_ordinal // bucket_days if bucket_days > 1 else day_ordinal
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(point)

    result: list[dict[str, object]] = []
    for key in order:
        group = buckets[key]
        last = group[-1]
        entries: list[dict[str, object]] = []
        exits: list[dict[str, object]] = []
        for point in group:
            entries.extend(point.get("entries_here") or [])  # type: ignore[arg-type]
            exits.extend(point.get("exits_here") or [])  # type: ignore[arg-type]
        # 热力图口径：entry 做多→买入行、做空→卖出行；exit 平多→卖出行、平空→买入行。
        buy_count = 0
        sell_count = 0
        for ev in entries:
            if str(ev.get("direction")) == "sell":
                sell_count += 1
            else:
                buy_count += 1
        for ev in exits:
            if str(ev.get("direction")) == "sell":
                buy_count += 1
            else:
                sell_count += 1
        result.append({
            "time": last.get("time"),
            "equity_returns": last.get("equity_returns", {}),
            "equity_amounts": last.get("equity_amounts"),
            "entries_here": entries[:sample_cap],
            "exits_here": exits[:sample_cap],
            "entries_count": len(entries),
            "exits_count": len(exits),
            "buy_count": buy_count,
            "sell_count": sell_count,
        })
    return result

def _build_open_positions_summary(
    active: dict[int | str, dict[str, object]],
    *,
    top_n: int,
) -> list[dict[str, object]]:
    """把 end-of-curve 仍持仓的合约按最近入仓排序，输出 top N 完整合约详情。

    每条含 segment_id / symbol / name / direction / start_time / latest_date /
    holding_days / start_price / mark_price / mark_source / since_ret /
    unrealized_amount / currency。前端 tooltip「曲线右侧还在跑的权益」展示用。
    """
    if not active:
        return []
    # 最近入仓优先：用 sort_key（与 event 流同序）倒序取前 N。
    sorted_active = sorted(
        active.values(),
        key=lambda e: str(e.get("sort_key") or e.get("start_time") or ""),
        reverse=True,
    )
    snapshot: list[dict[str, object]] = []
    for entry_event in sorted_active[:top_n]:
        mark_price = entry_event.get("end_price")
        mark_source = "end_price"
        if not mark_price:
            latest_close = _jsonable_number(entry_event.get("latest_close"))
            if latest_close is not None:
                mark_price = latest_close
                mark_source = "latest_close"
        unrealized_amount = _equity_unrealized_amount(
            entry_event,
            mark_price=mark_price if mark_price is not None else None,
        )
        snapshot.append({
            "segment_id": entry_event["segment_id"],
            "symbol": entry_event["symbol"],
            "name": entry_event["name"],
            "direction": entry_event["direction"],
            "direction_label": entry_event["direction_label"],
            "start_time": entry_event["start_time"],
            "latest_date": entry_event["latest_date"],
            "holding_days": entry_event["holding_days"],
            "start_price": entry_event["start_price"],
            "mark_price": mark_price,
            "mark_source": mark_source,
            "since_ret": entry_event["since_ret"],
            "unrealized_amount": unrealized_amount,
            "currency": entry_event["currency"],
        })
    return snapshot

def _equity_segment_holding_days(item: dict[str, object]) -> int | None:
    """持仓天数（按 end_time 与 start_time 的日期差）。无 end_time 则按 latest_date。"""
    start_time = item.get("start_time")
    if not start_time:
        return None
    try:
        start_date = datetime.fromisoformat(str(start_time).split(" ")[0]).date()
    except ValueError:
        return None
    end_time = item.get("end_time")
    if end_time:
        try:
            end_date = datetime.fromisoformat(str(end_time).split(" ")[0]).date()
        except ValueError:
            return None
        return (end_date - start_date).days
    latest_date = item.get("latest_date")
    if latest_date:
        try:
            latest_d = datetime.fromisoformat(str(latest_date)).date()
        except ValueError:
            return None
        return (latest_d - start_date).days
    return None

def _equity_unrealized_amount(
    active_event: dict[str, object],
    *,
    mark_price: float | None,
) -> float | None:
    """进行中持仓的盯市盈亏金额（与 KPI 累计盈亏口径一致：仅做多）。"""
    if mark_price is None:
        return None
    direction = str(active_event.get("direction") or "")
    if direction != "buy":
        # 卖空 / 避险暂不纳入盯市金额累计（与 KPI 一致）；返回 None 让前端隐藏。
        return None
    start_price = active_event.get("start_price")
    if start_price is None:
        return None
    try:
        start_p = float(start_price)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(start_p) or start_p <= 0 or not np.isfinite(mark_price):
        return None
    delta = (mark_price / start_p - 1) * RESEARCH_PRINCIPAL
    return round(delta, 2)
