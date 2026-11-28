from __future__ import annotations

"""已落库行情信号的事件驱动回测执行器。"""

from dataclasses import asdict
import math
from math import sqrt
from typing import Iterable

import numpy as np
import pandas as pd

from strategy_studio.core.research_prices import adjusted_ohlcv_frame, RESEARCH_PRICE_BASIS
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.persistence.repositories.signals import list_signal_events
from strategy_studio.domains.signals.calculation import get_signal_definition, normalize_signal_parameters
from strategy_studio.core.settings import ExecutionConfig, PositionSizingKind


TOTAL_CAPITAL = 200000.0


def _compute_atr(price_frame: pd.DataFrame, period: int = 14) -> np.ndarray:
    """在尾随价格序列上计算 EMA 形式的 ATR。"""
    high = price_frame["High"].to_numpy(dtype=float, copy=False)
    low = price_frame["Low"].to_numpy(dtype=float, copy=False)
    close = price_frame["Close"].to_numpy(dtype=float, copy=False)
    prev_close = np.roll(close, 1)
    prev_close[0] = close[0]
    tr = np.maximum(high - low, np.abs(high - prev_close))
    tr = np.maximum(tr, np.abs(low - prev_close))
    atr = np.zeros_like(tr)
    atr[0] = tr[0]
    alpha = 2.0 / (period + 1)
    for i in range(1, len(tr)):
        atr[i] = alpha * tr[i] + (1 - alpha) * atr[i - 1]
    return atr


def _compute_position_size(
    cash: float,
    entry_price: float,
    execution_config: ExecutionConfig,
    *,
    atr: float | None = None,
    slippage_rate: float = 0.0,
    total_capital: float = TOTAL_CAPITAL,
    win_rate_est: float = 0.5,
    avg_win_loss_ratio: float = 1.5,
) -> int:
    """根据执行配置计算本次入场股数。
    - ``full``：延续 max_position_ratio 一把梭（当前默认行为）
    - ``fixed_fractional``：每笔风险 = 总资金 * risk_per_trade_pct，
      止损距离 = entry_price * stop_loss_pct，倒算股数
    - ``atr_based``：风险金额 / (ATR * atr_multiplier)，需要有效 ATR
    - ``kelly_fraction``：凯利公式 f* 乘以 kelly_fraction 系数
    """
    kind = _resolve_position_sizing_kind(execution_config)
    max_position_pct = max(0.0, min(1.0, execution_config.max_position_ratio))
    execution_price = entry_price * (1 + slippage_rate) * (1 + execution_config.commission_bps / 10000)
    if execution_price <= 0:
        return 0

    if kind == PositionSizingKind.FULL:
        budget = cash * max_position_pct
        return int(budget / execution_price)

    if kind == PositionSizingKind.FIXED_FRACTIONAL:
        stop_loss_pct = max(execution_config.stop_loss_pct, 0.005)
        risk_per_trade = total_capital * execution_config.risk_per_trade_pct / 100.0
        per_share_risk = entry_price * stop_loss_pct
        if per_share_risk <= 0:
            budget = cash * max_position_pct
            return int(budget / execution_price)
        quantity = int(risk_per_trade / per_share_risk)
        max_quantity = int(cash * max_position_pct / execution_price)
        return min(quantity, max_quantity)

    if kind == PositionSizingKind.ATR_BASED:
        if atr is None or atr <= 0:
            budget = cash * max_position_pct
            return int(budget / execution_price)
        risk_per_trade = total_capital * execution_config.risk_per_trade_pct / 100.0
        per_share_risk = atr * 2.0
        quantity = int(risk_per_trade / per_share_risk)
        max_quantity = int(cash * max_position_pct / execution_price)
        return min(quantity, max_quantity)

    if kind == PositionSizingKind.KELLY_FRACTION:
        win_rate = max(0.01, min(0.99, win_rate_est))
        r_ratio = max(0.01, avg_win_loss_ratio)
        kelly_f = max(0.0, win_rate - (1 - win_rate) / r_ratio)
        kelly_f = kelly_f * 0.25
        budget = cash * max_position_pct * min(1.0, kelly_f)
        return int(budget / execution_price)

    return 0


def _resolve_position_sizing_kind(config: ExecutionConfig) -> PositionSizingKind:
    try:
        return PositionSizingKind(config.position_sizing_kind)
    except ValueError:
        return PositionSizingKind.FULL


def _event_set(values: Iterable[str] | None) -> set[str]:
    return {str(item).strip() for item in values or [] if str(item).strip()}


def _normalize_price_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        raise ValueError("没有可用于信号回测的行情 K 线。")
    working = frame.copy()
    if "Date" not in working.columns:
        working = working.reset_index().rename(columns={working.index.name or "index": "Date"})
    working["Date"] = pd.to_datetime(working["Date"]).dt.tz_localize(None)
    for column in ("Open", "High", "Low", "Close", "Volume"):
        if column not in working.columns:
            raise ValueError(f"信号回测行情缺少必要列：{column}")
        working[column] = pd.to_numeric(working[column], errors="coerce")
    working = working.dropna(subset=["Date", "Close"]).sort_values("Date").reset_index(drop=True)
    if working.empty:
        raise ValueError("行情 K 线清洗后为空，无法执行信号回测。")
    adjusted = adjusted_ohlcv_frame(working)
    if (~np.isfinite(adjusted["Open"]) | (adjusted["Open"] <= 0)).any():
        raise ValueError("信号回测需要有效且大于零的复权开盘价。")
    return adjusted


def _events_by_time(event_rows: list[object]) -> dict[pd.Timestamp, list[object]]:
    grouped: dict[pd.Timestamp, list[object]] = {}
    for row in event_rows:
        event_time = pd.Timestamp(row.bar_time).tz_localize(None)
        grouped.setdefault(event_time, []).append(row)
    return grouped


def _annual_return_pct(net_return_pct: float, start: pd.Timestamp, end: pd.Timestamp) -> float:
    days = max(1.0, (end - start).total_seconds() / 86400)
    return (pow(1 + net_return_pct / 100, 365.0 / days) - 1) * 100


def _sharpe_ratio(equity_curve: pd.DataFrame) -> float:
    returns = pd.to_numeric(equity_curve["Equity"], errors="coerce").pct_change().dropna()
    if returns.empty or float(returns.std(ddof=0)) == 0:
        return 0.0
    return float((returns.mean() / returns.std(ddof=0)) * sqrt(252))


def _build_summary(
    *,
    symbol: str,
    interval: str,
    signal_key: str,
    signal_display_name: str,
    entry_events: list[str],
    exit_events: list[str],
    signal_parameters: dict[str, object],
    execution_config: ExecutionConfig,
    equity_curve: pd.DataFrame,
    trades: pd.DataFrame,
    total_fee: float,
    total_slippage: float,
    window_peak_equity: float | None = None,
    window_trough_equity: float | None = None,
    window_peak_bar_time: pd.Timestamp | None = None,
    window_trough_bar_time: pd.Timestamp | None = None,
    window_peak_return_pct: float | None = None,
    window_trough_return_pct: float | None = None,
) -> dict[str, object]:
    start = pd.Timestamp(equity_curve.index.min())
    end = pd.Timestamp(equity_curve.index.max())
    final_equity = float(equity_curve["Equity"].iloc[-1])
    net_return_pct = (final_equity / TOTAL_CAPITAL - 1) * 100
    first_equity = float(equity_curve["Equity"].iloc[0])
    buy_hold_return_pct = 0.0
    if "BenchmarkClose" in equity_curve.columns:
        first_close = float(equity_curve["BenchmarkClose"].iloc[0])
        last_close = float(equity_curve["BenchmarkClose"].iloc[-1])
        if first_close > 0:
            buy_hold_return_pct = (last_close / first_close - 1) * 100
    drawdown_pct = pd.to_numeric(equity_curve["DrawdownPct"], errors="coerce").fillna(0.0)
    max_drawdown_pct = abs(float(drawdown_pct.min() * 100))
    closed_trades = len(trades)
    pnl = pd.to_numeric(trades["PnL"], errors="coerce").dropna() if not trades.empty else pd.Series(dtype=float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    avg_win = float(wins.mean()) if not wins.empty else 0.0
    avg_loss = float(losses.mean()) if not losses.empty else 0.0
    return {
        "StrategyKind": "signal_event",
        "StrategyName": f"信号研究模拟：{signal_display_name}",
        "PriceBasis": RESEARCH_PRICE_BASIS,
        "ExecutionTiming": "next_bar_open",
        "AccountingModel": "adjusted_research_units",
        "BacktestMode": "signal",
        "SignalKey": signal_key,
        "SignalName": signal_display_name,
        "EntryEventTypes": entry_events,
        "ExitEventTypes": exit_events,
        "SignalParameters": signal_parameters,
        "ExecutionConfig": asdict(execution_config),
        "PositionSizingKind": execution_config.position_sizing_kind,
        "RiskPerTradePct": execution_config.risk_per_trade_pct,
        "StartDate": start.isoformat(sep=" "),
        "EndDate": end.isoformat(sep=" "),
        "TotalCapital": TOTAL_CAPITAL,
        "InitialEquity": first_equity,
        "FinalEquity": final_equity,
        "NetReturnPct": net_return_pct,
        "AnnualReturnPct": _annual_return_pct(net_return_pct, start, end),
        "BuyHoldReturnPct": buy_hold_return_pct,
        "StrategyVsBuyHold": net_return_pct - buy_hold_return_pct,
        "MaxDrawdownPct": max_drawdown_pct,
        "SharpeRatio": _sharpe_ratio(equity_curve),
        "ClosedTrades": closed_trades,
        "TradeCount": closed_trades,
        "WinRatePct": float((pnl > 0).mean() * 100) if not pnl.empty else 0.0,
        "AvgWinAmount": avg_win,
        "AvgLossAmount": avg_loss,
        "GrossProfit": float(wins.sum()) if not wins.empty else 0.0,
        "GrossLoss": float(losses.sum()) if not losses.empty else 0.0,
        "ProfitFactor": float(wins.sum() / abs(losses.sum())) if not losses.empty and abs(losses.sum()) > 0 else 0.0,
        "ProfitLossRatio": float(avg_win / abs(avg_loss)) if avg_loss < 0 else 0.0,
        "TransactionCost": total_fee,
        "SlippageCost": total_slippage,
        # 子任务 1：窗口级"持仓期峰值 / 谷值"过程指标。粒度是整段回测（多笔
        # 交易内），反映"如果中途止盈 / 止损能拿到的最优结果"以及"过程
        # 期间最差浮亏"。为空时（旧报告 / 全程空仓）保留 None，让下游
        # 渲染层自行判空。
        "PeakEquityInWindow": window_peak_equity,
        "TroughEquityInWindow": window_trough_equity,
        "PeakReturnPctInWindow": window_peak_return_pct,
        "TroughReturnPctInWindow": window_trough_return_pct,
        "PeakBarTimeInWindow": window_peak_bar_time.isoformat(sep=" ") if window_peak_bar_time is not None else None,
        "TroughBarTimeInWindow": window_trough_bar_time.isoformat(sep=" ") if window_trough_bar_time is not None else None,
    }


def run_signal_event_backtest(
    *,
    session,
    price_frame: pd.DataFrame,
    series_id: int | None,
    symbol: str,
    interval: str,
    signal_key: str,
    signal_parameters: dict[str, object] | None,
    entry_event_types: list[str],
    exit_event_types: list[str],
    execution_config: ExecutionConfig,
    preloaded_events: list[object] | None = None,
) -> dict[str, object]:
    """按已落库信号事件执行多头现货回测，返回兼容报告写入的 run_result。

    ``preloaded_events`` 命中时直接复用，跳过对 ``list_signal_events`` 的 DB 查询；
    主要给合约池内存快速通道使用，让同一个 series 在多个窗口下不重复打 DB。
    """

    if series_id is None and preloaded_events is None:
        raise ValueError("当前行情快照没有 series_id，无法读取已落库信号事件。")
    definition = get_signal_definition(signal_key)
    if interval not in definition.supported_intervals:
        supported = " / ".join(definition.supported_intervals)
        raise ValueError(f"{definition.display_name} 当前只支持 {supported} 周期。")
    parameters = normalize_signal_parameters(signal_key, signal_parameters)
    stable_hash = parameter_hash(parameters)
    normalized_prices = _normalize_price_frame(price_frame)
    if preloaded_events is not None:
        # 内存通道：根据当前窗口的起止时间在已经按时间排好序的事件里截取。
        start_ts = normalized_prices["Date"].min().to_pydatetime()
        end_ts = normalized_prices["Date"].max().to_pydatetime()
        signal_events = [
            event for event in preloaded_events
            if start_ts <= event.bar_time <= end_ts
        ]
    else:
        signal_events = list_signal_events(
            session,
            series_id=series_id,
            signal_key=definition.key,
            parameter_hash_value=stable_hash,
            start=normalized_prices["Date"].min().to_pydatetime(),
            end=normalized_prices["Date"].max().to_pydatetime(),
            limit=max(len(normalized_prices) * 4, 2000),
        )
    if not signal_events:
        raise ValueError("数据库中没有该信号的事件结果，请先执行指标/信号全量重算。")

    grouped_events = _events_by_time(signal_events)
    entry_set = _event_set(entry_event_types)
    exit_set = _event_set(exit_event_types)
    cash = TOTAL_CAPITAL
    position = 0
    entry_price = 0.0
    entry_execution_price = 0.0
    entry_fee = 0.0
    entry_slippage = 0.0
    entry_signal_time: pd.Timestamp | None = None
    entry_time: pd.Timestamp | None = None
    cooldown_remaining = 0
    total_fee = 0.0
    total_slippage = 0.0
    equity_rows: list[dict[str, object]] = []
    trade_rows: list[dict[str, object]] = []
    event_rows: list[dict[str, object]] = []
    slippage_rate = execution_config.slippage_bps / 10000
    commission_rate = execution_config.commission_bps / 10000

    # 子任务 1：过程指标累计器。两组共 13 个变量：
    # - window_* 6 个：整段回测的极值，**永不重置**。用于回填
    #   summary["extra"] 的窗口级 PeakReturnPctInWindow 等 6 字段，给
    #   前端窗口表 / 解读表展示"如果中途止盈 / 止损能拿到的最优结果"
    #   与"过程期间最差浮亏"。
    # - position_* 7 个：当前持仓段的极值，**每次 _sell 后重置**。用于
    #   回填 trade_rows 的 PeakEquityInPosition 等 7 字段，给 marker
    #   popover 展示"该笔交易期间的最高 / 最低净值"。
    window_peak_equity: float = 0.0
    window_trough_equity: float = float("inf")
    window_peak_return_pct: float = 0.0
    window_trough_return_pct: float = 0.0
    window_peak_bar_time: pd.Timestamp | None = None
    window_trough_bar_time: pd.Timestamp | None = None
    position_peak_equity: float = 0.0
    position_trough_equity: float = float("inf")
    position_peak_return_pct: float = 0.0
    position_trough_return_pct: float = 0.0
    position_peak_bar_time: pd.Timestamp | None = None
    position_trough_bar_time: pd.Timestamp | None = None
    position_peak_floating_pnl: float = 0.0

    def _record_event(date: pd.Timestamp, event_type: str, price: float, note: str, payload: dict[str, object]) -> None:
        event_rows.append({"Date": date, "EventType": event_type, "Price": price, "Note": note, **payload})

    # 快路径：用户没指定入场 / 出场事件类型、且没有停损条件时，
    # 等价于"全程空仓持有现金"。直接用 numpy 一次性构造权益曲线，
    # 跳过逐行 Python 循环；该路径把单样本耗时从 25ms 压到 < 1ms。
    # 这里同时检查 stop_loss_pct 严格 > 0 才视为有止损条件，
    # 避免默认的 0.2 误触发回退到慢路径。
    if (
        not entry_set
        and not exit_set
        and (execution_config.stop_loss_pct is None or execution_config.stop_loss_pct <= 0)
    ):
        close_prices = normalized_prices["Close"].to_numpy(dtype=float, copy=False)
        benchmark_close = close_prices
        equity_value = float(cash)
        equity_arr = np.full(len(normalized_prices), equity_value, dtype=float)
        # 用 Date 列作索引，方便下游 :func:`_build_in_memory_report_payload`
        # 通过 reset_index() 拿到带日期的曲线时间列。
        equity_curve = pd.DataFrame(
            {
                "Equity": equity_arr,
                "DrawdownPct": np.zeros(len(normalized_prices), dtype=float),
                "BenchmarkClose": benchmark_close,
            },
            index=pd.DatetimeIndex(normalized_prices["Date"], name="Date"),
        )
        trades = pd.DataFrame(columns=["EntryTime", "ExitTime", "Size", "EntryPrice", "ExitPrice", "Commission", "SlippageCost", "Tag", "PnL", "Note"])
        events = pd.DataFrame(columns=["Date", "EventType", "Price", "Note"])
        summary = _build_summary(
            symbol=symbol,
            interval=interval,
            signal_key=definition.key,
            signal_display_name=definition.display_name,
            entry_events=entry_event_types or [],
            exit_events=exit_event_types or [],
            signal_parameters=parameters,
            execution_config=execution_config,
            equity_curve=equity_curve,
            trades=trades,
            total_fee=total_fee,
            total_slippage=total_slippage,
        )
        return {
            "summary": summary,
            "equity_curve": equity_curve[["Equity", "DrawdownPct"]],
            "trades": trades,
            "events": events,
            "signal_event_count": len(signal_events),
            "signal_parameter_hash": stable_hash,
            "signal_definition": definition.to_dict(),
        }

    def _sell(date: pd.Timestamp, close_price: float, event_type: str, note: str, signal_time: pd.Timestamp | None = None) -> None:
        nonlocal cash, position, entry_price, entry_time, cooldown_remaining, total_fee, total_slippage
        nonlocal position_peak_equity, position_trough_equity, position_peak_return_pct
        nonlocal position_trough_return_pct, position_peak_bar_time, position_trough_bar_time
        nonlocal position_peak_floating_pnl
        if position <= 0:
            return
        # 先把"卖出前最后 K 线的权益"也纳入过程极值累计。_sell 触发后
        # position 会被清零，下面的更新分支不会再跑；这里在 _sell 内部
        # 用出场价算一次"卖出瞬间"权益，覆盖最后一根 K 线。
        pre_sell_equity = position * close_price
        if entry_price > 0:
            pre_sell_return_pct = (pre_sell_equity / entry_price - 1) * 100
            if pre_sell_equity > position_peak_equity:
                position_peak_equity = pre_sell_equity
                position_peak_bar_time = date
                position_peak_return_pct = pre_sell_return_pct
                position_peak_floating_pnl = pre_sell_equity - entry_price
            if pre_sell_equity < position_trough_equity:
                position_trough_equity = pre_sell_equity
                position_trough_bar_time = date
                position_trough_return_pct = pre_sell_return_pct
        raw_amount = position * close_price
        execution_price = close_price * (1 - slippage_rate)
        amount = position * execution_price
        fee = amount * commission_rate
        slippage_cost = raw_amount - amount
        proceeds = amount - fee
        pnl = proceeds - entry_price
        cash += proceeds
        total_fee += fee
        total_slippage += slippage_cost
        trade_rows.append(
            {
                "EntryTime": entry_time,
                "ExitTime": date,
                "Size": position,
                "EntryPrice": entry_execution_price,
                "EntrySignalTime": entry_signal_time,
                "ExitSignalTime": signal_time,
                "ExitPrice": execution_price,
                "Commission": entry_fee + fee,
                "SlippageCost": entry_slippage + slippage_cost,
                "Tag": event_type,
                "PnL": pnl,
                "Note": note,
                # 子任务 1：把"持仓期峰值 / 谷值"过程指标透传到 trade。
                # 仓位归 0 之后这些值会在下一笔买入时被重置；这里读的是
                # 卖出前最后一根 K 线的累计极值。
                "PeakEquityInPosition": position_peak_equity,
                "TroughEquityInPosition": position_trough_equity,
                "PeakReturnPctInPosition": position_peak_return_pct,
                "TroughReturnPctInPosition": position_trough_return_pct,
                "PeakBarTimeInPosition": position_peak_bar_time,
                "TroughBarTimeInPosition": position_trough_bar_time,
                "PeakFloatingPnl": position_peak_floating_pnl,
            }
        )
        _record_event(date, event_type, execution_price, note, {"Position": position, "PnL": pnl, "SignalTime": signal_time})
        position = 0
        entry_price = 0.0
        entry_time = None
        cooldown_remaining = max(0, int(execution_config.cooldown_bars or 0))
        # 重置下一笔的过程指标累计器。trough 用 +inf 占位让下一根 K 线
        # 立即更新为当前权益；peak 用 0 占位同理。
        position_peak_equity = 0.0
        position_trough_equity = float("inf")
        position_peak_return_pct = 0.0
        position_trough_return_pct = 0.0
        position_peak_bar_time = None
        position_trough_bar_time = None
        position_peak_floating_pnl = 0.0

    close_prices = normalized_prices["Close"].to_numpy(dtype=float, copy=False)
    open_prices = normalized_prices["Open"].to_numpy(dtype=float, copy=False)
    bar_dates = list(pd.DatetimeIndex(normalized_prices["Date"]))
    date_index = pd.DatetimeIndex(bar_dates)
    scheduled_events: dict[int, list[object]] = {}
    for signal_time, events_at_time in grouped_events.items():
        execution_index = int(date_index.searchsorted(signal_time, side="right"))
        if execution_index < len(bar_dates):
            scheduled_events.setdefault(execution_index, []).extend(events_at_time)
    atr_series = _compute_atr(normalized_prices, period=14) if execution_config.position_sizing_kind == "atr_based" else np.zeros(len(normalized_prices))
    pending_stop_time: pd.Timestamp | None = None

    for index, date in enumerate(bar_dates):
        close_price = float(close_prices[index])
        open_price = float(open_prices[index])
        events_at_open = scheduled_events.get(index, [])
        entry_event = next((event for event in events_at_open if str(event.event_type) in entry_set), None)
        exit_event = next((event for event in events_at_open if str(event.event_type) in exit_set), None)
        can_trade = math.isfinite(open_price) and open_price > 0
        exited = False
        if can_trade and position > 0:
            if pending_stop_time is not None:
                _sell(date, open_price, "signal_stop_loss", "前一交易日收盘触发止损，次日开盘模拟卖出", pending_stop_time)
                pending_stop_time = None
                exited = True
            elif exit_event is not None:
                _sell(date, open_price, str(exit_event.event_type), str(exit_event.label or "信号出场"), pd.Timestamp(exit_event.bar_time))
                exited = True

        if can_trade and not exited and position == 0 and cooldown_remaining <= 0 and entry_event is not None:
            execution_price = open_price * (1 + slippage_rate)
            bar_atr = float(atr_series[index - 1]) if index > 0 and execution_config.position_sizing_kind == "atr_based" else None
            quantity = _compute_position_size(
                cash=cash, entry_price=open_price, execution_config=execution_config,
                atr=bar_atr, slippage_rate=slippage_rate, total_capital=TOTAL_CAPITAL,
            )
            if quantity > 0:
                amount = quantity * execution_price
                fee = amount * commission_rate
                if amount + fee <= cash + 1e-8:
                    cash -= amount + fee
                    position = quantity
                    entry_price = amount + fee
                    entry_execution_price = execution_price
                    entry_fee = fee
                    entry_slippage = amount - quantity * open_price
                    entry_signal_time = pd.Timestamp(entry_event.bar_time)
                    entry_time = date
                    total_fee += fee
                    total_slippage += entry_slippage
                    _record_event(date, str(entry_event.event_type), execution_price,
                                  str(entry_event.label or "信号入场"),
                                  {"Position": quantity, "SignalTime": entry_signal_time, "SignalValues": {}})
        if cooldown_remaining > 0 and not exited:
            cooldown_remaining -= 1
        if position > 0 and execution_config.stop_loss_pct > 0 and close_price <= entry_execution_price * (1 - execution_config.stop_loss_pct):
            pending_stop_time = date

        equity = cash + position * close_price
        equity_rows.append({"Date": date, "Equity": equity, "BenchmarkClose": close_price})

        # 子任务 1：逐根 K 线更新过程指标。
        # 1. window_* 6 个：整段回测权益极值（永不重置），用于回填
        #    summary["extra"] 的窗口级字段。
        # 2. position_* 7 个：当前持仓段权益极值（_sell 后重置），
        #    用于回填 trade_rows 的"持仓期峰值"字段。
        if equity > window_peak_equity:
            window_peak_equity = equity
            window_peak_bar_time = date
            window_peak_return_pct = (equity / TOTAL_CAPITAL - 1) * 100
        if equity < window_trough_equity:
            window_trough_equity = equity
            window_trough_bar_time = date
            window_trough_return_pct = (equity / TOTAL_CAPITAL - 1) * 100
        if position > 0 and entry_price > 0:
            position_equity = position * close_price
            floating_pnl = position_equity - entry_price
            return_pct = (position_equity / entry_price - 1) * 100
            if position_equity > position_peak_equity:
                position_peak_equity = position_equity
                position_peak_bar_time = date
                position_peak_return_pct = return_pct
                position_peak_floating_pnl = floating_pnl
            if position_equity < position_trough_equity:
                position_trough_equity = position_equity
                position_trough_bar_time = date
                position_trough_return_pct = return_pct

    if position > 0:
        last_row = normalized_prices.iloc[-1]
        _sell(pd.Timestamp(last_row["Date"]).tz_localize(None), float(last_row["Close"]), "signal_force_exit", "样本结束强制平仓")
        equity_rows[-1]["Equity"] = cash

    if cash < window_trough_equity:
        window_trough_equity = cash
        window_trough_bar_time = bar_dates[-1]
        window_trough_return_pct = (cash / TOTAL_CAPITAL - 1) * 100
    equity_curve = pd.DataFrame(equity_rows).set_index("Date")
    equity_curve["DrawdownPct"] = equity_curve["Equity"] / equity_curve["Equity"].cummax().clip(lower=TOTAL_CAPITAL) - 1
    trades = pd.DataFrame(trade_rows)
    events = pd.DataFrame(event_rows)
    summary = _build_summary(
        symbol=symbol,
        interval=interval,
        signal_key=definition.key,
        signal_display_name=definition.display_name,
        entry_events=entry_event_types,
        exit_events=exit_event_types,
        signal_parameters=parameters,
        execution_config=execution_config,
        equity_curve=equity_curve,
        trades=trades,
        total_fee=total_fee,
        total_slippage=total_slippage,
        # 子任务 1：把整段窗口极值（永不重置的 window_*）传进
        # summary。若整段回测从未出现权益变动（快路径空仓），window_*
        # 仍是初值 0 / +inf；为避免向 DB 写入"伪极值"，这种情况下
        # 用 None 透出，summary 字段也对应为 None。
        window_peak_equity=window_peak_equity if window_peak_equity > 0 else None,
        window_trough_equity=window_trough_equity if window_trough_equity != float("inf") else None,
        window_peak_bar_time=window_peak_bar_time,
        window_trough_bar_time=window_trough_bar_time,
        window_peak_return_pct=window_peak_return_pct if window_peak_equity > 0 else None,
        window_trough_return_pct=window_trough_return_pct if window_trough_equity != float("inf") else None,
    )
    return {
        "summary": summary,
        "equity_curve": equity_curve[["Equity", "DrawdownPct"]],
        "trades": trades,
        "events": events,
        "signal_event_count": len(signal_events),
        "signal_parameter_hash": stable_hash,
        "signal_definition": definition.to_dict(),
    }
