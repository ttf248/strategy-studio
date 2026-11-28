from __future__ import annotations

"""基准策略回测：买持（Buy & Hold）与定投（DCA 周/月）。

每个函数接收与 ``run_signal_event_backtest`` 相同的行情帧和执行配置，
返回兼容同一套报告写入的 ``{summary, equity_curve, trades, events}`` 结构。
"""

from dataclasses import asdict
import math
from math import sqrt

import numpy as np
import pandas as pd

from strategy_studio.core.research_prices import adjusted_ohlcv_frame, RESEARCH_PRICE_BASIS
from strategy_studio.domains.signals.backtest import TOTAL_CAPITAL
from strategy_studio.core.settings import ExecutionConfig


def _annual_return_pct(net_return_pct: float, start: pd.Timestamp, end: pd.Timestamp) -> float:
    days = max(1.0, (end - start).total_seconds() / 86400)
    return (pow(1 + net_return_pct / 100, 365.0 / days) - 1) * 100


def _sharpe_ratio(equity_curve: pd.DataFrame) -> float:
    returns = pd.to_numeric(equity_curve["Equity"], errors="coerce").pct_change().dropna()
    if returns.empty or float(returns.std(ddof=0)) == 0:
        return 0.0
    return float((returns.mean() / returns.std(ddof=0)) * sqrt(252))


def _build_benchmark_summary(
    *,
    label: str,
    equity_curve: pd.DataFrame,
    trades: pd.DataFrame,
    total_fee: float,
    total_slippage: float,
    execution_config: ExecutionConfig,
    total_capital: float = TOTAL_CAPITAL,
    entry_price: float = 0.0,
    exit_price: float = 0.0,
) -> dict[str, object]:
    start = pd.Timestamp(equity_curve.index.min())
    end = pd.Timestamp(equity_curve.index.max())
    final_equity = float(equity_curve["Equity"].iloc[-1])
    net_return_pct = (final_equity / total_capital - 1) * 100
    drawdown_pct = pd.to_numeric(equity_curve["DrawdownPct"], errors="coerce").fillna(0.0)
    max_drawdown_pct = abs(float(drawdown_pct.min() * 100))
    closed_trades = len(trades)
    pnl = pd.to_numeric(trades["PnL"], errors="coerce").dropna() if not trades.empty else pd.Series(dtype=float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    avg_win = float(wins.mean()) if not wins.empty else 0.0
    avg_loss = float(losses.mean()) if not losses.empty else 0.0
    return {
        "StrategyKind": "benchmark",
        "StrategyName": label,
        "BacktestMode": "benchmark",
        "PriceBasis": RESEARCH_PRICE_BASIS,
        "AccountingModel": "adjusted_research_units",
        "SignalKey": "",
        "SignalName": label,
        "EntryEventTypes": [],
        "ExitEventTypes": [],
        "SignalParameters": {},
        "ExecutionConfig": asdict(execution_config),
        "StartDate": start.isoformat(sep=" "),
        "EndDate": end.isoformat(sep=" "),
        "TotalCapital": total_capital,
        "InitialEquity": total_capital,
        "FinalEquity": final_equity,
        "NetReturnPct": net_return_pct,
        "AnnualReturnPct": _annual_return_pct(net_return_pct, start, end),
        "BuyHoldReturnPct": 0.0,
        "StrategyVsBuyHold": 0.0,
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
        "PositionSizingKind": "full",
        "RiskPerTradePct": 0.0,
    }


def run_buy_hold_benchmark(
    price_frame: pd.DataFrame,
    *,
    total_capital: float = TOTAL_CAPITAL,
    execution_config: ExecutionConfig | None = None,
) -> dict[str, object]:
    """买持基准：第一根 K 线收盘价全仓买入，最后一根 K 线收盘价卖出。

    不依赖入场/出场信号，全程只有两笔交易。
    """
    if execution_config is None:
        execution_config = ExecutionConfig()
    working = adjusted_ohlcv_frame(price_frame)
    if "Date" not in working.columns:
        working = working.reset_index().rename(columns={working.index.name or "index": "Date"})
    working["Date"] = pd.to_datetime(working["Date"]).dt.tz_localize(None)
    for col in ("Close",):
        working[col] = pd.to_numeric(working[col], errors="coerce")
    working = working.dropna(subset=["Date", "Close"]).sort_values("Date").reset_index(drop=True)
    if working.empty:
        raise ValueError("买持基准：行情 K 线数据为空。")

    slippage_rate = execution_config.slippage_bps / 10000.0
    commission_rate = execution_config.commission_bps / 10000.0

    first_close = float(working["Close"].iloc[0])
    last_close = float(working["Close"].iloc[-1])
    entry_time = pd.Timestamp(working["Date"].iloc[0]).tz_localize(None)
    exit_time = pd.Timestamp(working["Date"].iloc[-1]).tz_localize(None)

    buy_price = first_close * (1 + slippage_rate)
    quantity = max(0, int(total_capital * execution_config.max_position_ratio / (buy_price * (1 + commission_rate)))) if buy_price > 0 else 0

    buy_amount = quantity * buy_price
    buy_fee = buy_amount * commission_rate
    buy_slippage = quantity * first_close - buy_amount

    sell_price = last_close * (1 - slippage_rate)
    sell_amount = quantity * sell_price
    sell_fee = sell_amount * commission_rate
    sell_slippage = quantity * last_close - sell_amount

    total_fee = buy_fee + sell_fee
    total_slippage = abs(buy_slippage) + abs(sell_slippage)
    buy_cost = buy_amount + buy_fee
    sell_proceeds = sell_amount - sell_fee
    pnl = sell_proceeds - buy_cost

    trades = pd.DataFrame(
        [
            {
                "EntryTime": entry_time,
                "ExitTime": exit_time,
                "Size": quantity,
                "EntryPrice": buy_price,
                "ExitPrice": sell_price,
                "Commission": total_fee,
                "SlippageCost": total_slippage,
                "Tag": "buy_hold",
                "PnL": pnl,
                "Note": "买入持有至窗口结束",
            }
        ]
    )

    cash_after_buy = total_capital - buy_cost
    close_prices = working["Close"].to_numpy(dtype=float, copy=False)
    equity_arr = np.full(len(working), cash_after_buy, dtype=float)
    for i in range(len(working)):
        equity_arr[i] = cash_after_buy + quantity * float(close_prices[i])

    equity_arr[-1] = cash_after_buy + sell_proceeds
    if quantity == 0:
        trades = trades.iloc[:0]
    equity_curve = pd.DataFrame(
        {"Equity": equity_arr},
        index=pd.DatetimeIndex(working["Date"], name="Date"),
    )
    equity_curve["DrawdownPct"] = equity_curve["Equity"] / equity_curve["Equity"].cummax().clip(lower=total_capital) - 1

    events = pd.DataFrame(columns=["Date", "EventType", "Price", "Note"])
    summary = _build_benchmark_summary(
        label="买入持有 (Buy & Hold)",
        equity_curve=equity_curve,
        trades=trades,
        total_fee=total_fee,
        total_slippage=total_slippage,
        execution_config=execution_config,
        total_capital=total_capital,
        entry_price=buy_price,
        exit_price=sell_price,
    )
    return {
        "summary": summary,
        "equity_curve": equity_curve[["Equity", "DrawdownPct"]],
        "trades": trades,
        "events": events,
    }


def run_dca_benchmark(
    price_frame: pd.DataFrame,
    *,
    frequency: str = "weekly",
    total_capital: float = TOTAL_CAPITAL,
    execution_config: ExecutionConfig | None = None,
) -> dict[str, object]:
    """定投基准：按周/月定期买入，窗口结束时强制卖出所有持仓。

    ``frequency`` 取值 ``"weekly"`` 或 ``"monthly"``。
    每期投入金额 = total_capital / 窗口内期数，确保资金在窗口内均匀部署。
    """
    if execution_config is None:
        execution_config = ExecutionConfig()
    working = adjusted_ohlcv_frame(price_frame)
    if "Date" not in working.columns:
        working = working.reset_index().rename(columns={working.index.name or "index": "Date"})
    working["Date"] = pd.to_datetime(working["Date"]).dt.tz_localize(None)
    for col in ("Close",):
        working[col] = pd.to_numeric(working[col], errors="coerce")
    working = working.dropna(subset=["Date", "Close"]).sort_values("Date").reset_index(drop=True)
    if working.empty:
        raise ValueError("定投基准：行情 K 线数据为空。")

    slippage_rate = execution_config.slippage_bps / 10000.0
    commission_rate = execution_config.commission_bps / 10000.0

    close_prices = working["Close"].to_numpy(dtype=float, copy=False)
    dates = [pd.Timestamp(v).tz_localize(None) for v in working["Date"].to_numpy()]

    if frequency == "weekly":
        def _period_key(ts: pd.Timestamp) -> int:
            return int(ts.strftime("%Y%W"))
        freq_label = "定投(周)"
    elif frequency == "monthly":
        def _period_key(ts: pd.Timestamp) -> int:
            return ts.year * 100 + ts.month
        freq_label = "定投(月)"
    else:
        raise ValueError(f"frequency 仅支持 weekly / monthly，收到 {frequency!r}")

    periods = sorted({_period_key(d) for d in dates})
    period_count = max(len(periods), 1)
    amount_per_period = total_capital / period_count

    cash = total_capital
    position = 0
    total_fee = 0.0
    total_slippage = 0.0
    equity_rows: list[dict[str, object]] = []
    trade_rows: list[dict[str, object]] = []

    prev_period_key = _period_key(dates[0])

    for i in range(len(working)):
        date = dates[i]
        close = float(close_prices[i])
        period_key = _period_key(date)

        if i == 0 or period_key != prev_period_key:
            buy_price = close * (1 + slippage_rate)
            quantity = int(min(cash, amount_per_period * execution_config.max_position_ratio) / (buy_price * (1 + commission_rate))) if buy_price > 0 else 0
            if quantity > 0:
                raw_amount = quantity * close
                amount = quantity * buy_price
                fee = amount * commission_rate
                if amount + fee <= cash:
                    cash -= amount + fee
                    position += quantity
                    total_fee += fee
                    total_slippage += amount - raw_amount
                    trade_rows.append(
                        {
                            "EntryTime": date,
                            "ExitTime": None,
                            "Size": quantity,
                            "EntryPrice": buy_price,
                            "ExitPrice": 0.0,
                            "Commission": fee,
                            "SlippageCost": amount - raw_amount,
                            "Tag": f"dca_{frequency}",
                            "PnL": 0.0,
                            "Note": f"{freq_label} 第 {period_key} 期买入",
                        }
                    )
            prev_period_key = period_key

        equity = cash + position * close
        equity_rows.append({"Date": date, "Equity": equity, "BenchmarkClose": close})

    last_date = dates[-1]
    last_close = float(close_prices[-1])
    if position > 0:
        sell_price = last_close * (1 - slippage_rate)
        raw_amount = position * last_close
        amount = position * sell_price
        fee = amount * commission_rate
        slippage = raw_amount - amount
        proceeds = amount - fee
        cash += proceeds
        total_fee += fee
        total_slippage += abs(slippage)

        for trade in trade_rows:
            exit_fee = float(trade["Size"]) * sell_price * commission_rate
            trade["ExitTime"] = last_date
            trade["ExitPrice"] = sell_price
            trade["PnL"] = trade["Size"] * (sell_price - trade["EntryPrice"]) - trade["Commission"] - exit_fee
            trade["Commission"] += exit_fee
            trade["SlippageCost"] += trade["Size"] * (last_close - sell_price)

        equity_rows[-1]["Equity"] = cash

    equity_curve = pd.DataFrame(equity_rows).set_index("Date")
    equity_curve["DrawdownPct"] = equity_curve["Equity"] / equity_curve["Equity"].cummax().clip(lower=total_capital) - 1
    trades = pd.DataFrame(trade_rows)
    events = pd.DataFrame(columns=["Date", "EventType", "Price", "Note"])
    summary = _build_benchmark_summary(
        label=freq_label,
        equity_curve=equity_curve,
        trades=trades,
        total_fee=total_fee,
        total_slippage=total_slippage,
        execution_config=execution_config,
        total_capital=total_capital,
    )
    return {
        "summary": summary,
        "equity_curve": equity_curve[["Equity", "DrawdownPct"]],
        "trades": trades,
        "events": events,
    }


def run_all_benchmarks(
    price_frame: pd.DataFrame,
    *,
    total_capital: float = TOTAL_CAPITAL,
    execution_config: ExecutionConfig | None = None,
    benchmark_keys: tuple[str, ...] | list[str] | None = None,
) -> dict[str, dict[str, object]]:
    """按 ``benchmark_keys`` 顺序跑指定基准，返回按 key 索引的结果字典。

    可选 key：``"buy_hold"`` / ``"dca_weekly"`` / ``"dca_monthly"``。
    传入空列表或 ``None`` 时走 ``execution_config.benchmarks``；
    两者都没有时退回到默认全部 3 组基准（保持向后兼容）。
    """
    if execution_config is None:
        execution_config = ExecutionConfig()
    if benchmark_keys is None:
        benchmark_keys = tuple(execution_config.benchmarks) if execution_config.benchmarks else (
            "buy_hold",
            "dca_weekly",
            "dca_monthly",
        )
    results: dict[str, dict[str, object]] = {}
    for bm_key in benchmark_keys:
        if bm_key == "buy_hold":
            try:
                results[bm_key] = run_buy_hold_benchmark(
                    price_frame, total_capital=total_capital, execution_config=execution_config
                )
            except Exception as exc:
                results[bm_key] = {"error": str(exc)}
        elif bm_key == "dca_weekly":
            try:
                results[bm_key] = run_dca_benchmark(
                    price_frame,
                    frequency="weekly",
                    total_capital=total_capital,
                    execution_config=execution_config,
                )
            except Exception as exc:
                results[bm_key] = {"error": str(exc)}
        elif bm_key == "dca_monthly":
            try:
                results[bm_key] = run_dca_benchmark(
                    price_frame,
                    frequency="monthly",
                    total_capital=total_capital,
                    execution_config=execution_config,
                )
            except Exception as exc:
                results[bm_key] = {"error": str(exc)}
        else:
            # 未知 key 不抛错，写一条 error 让调用方知道。
            results[bm_key] = {"error": f"未知基准 key：{bm_key!r}"}
    return results
