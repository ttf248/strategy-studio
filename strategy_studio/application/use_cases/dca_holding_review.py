"""以本机资产台账为起点的 ETF 对照回测。"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time
from math import isfinite
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.domains.dca.holding_review import (
    ReviewHistory, ReviewHolding, compare_holding_review, holding_review_curve, shift_month,
)
from strategy_studio.domains.symbols.quote_currency import resolve_quote_currency
from strategy_studio.persistence.models import MarketDataBar
from strategy_studio.persistence.repositories.macro_data import list_macro_points
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol
from strategy_studio.persistence.session import read_only_session


ETF_BY_CODE = {
    "000051": "510330.SS", "021142": "513910.SS", "018387": "513530.SS",
    "006327": "513050.SS", "006328": "513050.SS", "008163": "515450.SS",
    "017641": "SPY", "019305": "SPY", "006098": "512000.SS",
    "539001": "QQQ", "012752": "QQQ", "008401": "RSP", "096001": "RSP",
}
ETF_BY_PENSION_NAME = {
    "华夏沪深300ETF联接Y": "510330.SS",
    "华夏中证A500ETF联接Y": "512050.SS",
}
POSITION_FILE = "03_支付宝基金持仓与盈亏表.csv"
TRADE_FILE = "04_支付宝基金交易流水全表.csv"
PENSION_FILE = "02_证券与养老金及银行持仓表.csv"


@dataclass
class LedgerPosition:
    value: float = 0
    cost: float = 0
    names: list[str] = field(default_factory=list)
    orders: dict[int, float] = field(default_factory=lambda: defaultdict(float))
    order_count: int = 0

    def add(self, name: str, value: float, cost: float) -> None:
        self.names.append(name)
        self.value += value
        self.cost += cost


def _rows(directory: Path, filename: str) -> list[dict[str, str]]:
    try:
        with (directory / filename).open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"无法读取台账 {filename}。") from exc


def _number(row: dict[str, str], field_name: str) -> float:
    raw = (row.get(field_name) or "").strip()
    value = float(raw)
    if not isfinite(value):
        raise ValueError(f"台账字段 {field_name} 含无效数值。")
    return value


def _read_holdings(directory: Path):
    rows = _rows(directory, POSITION_FILE)
    snapshot = max((date.fromisoformat(row["快照日期"]) for row in rows), default=None)
    if snapshot is None:
        raise ValueError("持仓台账没有可用快照。")
    positions: dict[str, LedgerPosition] = {}
    active_codes = set()
    excluded = []
    for row in rows:
        if row["快照日期"] != snapshot.isoformat() or _number(row, "总份额") <= 0:
            continue
        code = row["基金代码"]
        name = row["基金名称"]
        if code not in ETF_BY_CODE:
            excluded.append({"name": name, "reason": "缺少已核对的对应上市基金"})
            continue
        symbol = ETF_BY_CODE[code]
        active_codes.add(code)
        positions.setdefault(symbol, LedgerPosition()).add(
            name, _number(row, "当前市值_元"), _number(row, "含底仓估算总成本_元"),
        )
    pension_rows = _rows(directory, PENSION_FILE) if (directory / PENSION_FILE).is_file() else []
    for row in pension_rows:
        if row["快照日期"] != snapshot.isoformat():
            continue
        name = row["标的名称"]
        symbol = ETF_BY_PENSION_NAME.get(name)
        if not symbol:
            continue
        value = _number(row, "折合人民币市值_元")
        positions.setdefault(symbol, LedgerPosition()).add(name, value, value - _number(row, "浮动盈亏_元"))
    if not positions:
        raise ValueError("最新持仓快照没有可映射到上市基金的正份额持仓。")
    return snapshot, positions, active_codes, excluded


def _read_orders(directory: Path, snapshot: date, positions: dict[str, LedgerPosition], active_codes: set[str]):
    end = shift_month(snapshot, 0)
    start = shift_month(end, -3)
    seen = set()
    for row in _rows(directory, TRADE_FILE):
        code = row["基金代码"]
        if code not in active_codes or row["交易类型"] != "定投买入":
            continue
        order_id = row["订单号"]
        if not order_id or order_id in seen:
            continue
        confirmed = date.fromisoformat(row["确认日期"])
        if not start <= confirmed < end:
            continue
        amount = _number(row, "确认金额_元") + _number(row, "手续费_元")
        if amount <= 0:
            continue
        seen.add(order_id)
        position = positions[ETF_BY_CODE[code]]
        position.orders[confirmed.day] += amount / 3
        position.order_count += 1
    return start, end


def _histories(session: Session, holdings: list[ReviewHolding]) -> tuple[list[ReviewHistory], dict[str, str]]:
    fx = list_macro_points(session, series_key="usd_cny", limit=20000)
    fx_dates = [datetime.fromisoformat(point["data_date"]).date() for point in fx]
    fx_rates = [float(point["value"]) for point in fx]
    result = []
    missing = {}
    for holding in holdings:
        series = get_active_market_data_series_for_symbol(session, symbol=holding.symbol, interval="1d")
        if series is None:
            missing[holding.symbol] = "缺少本地日线"
            continue
        currency, _ = resolve_quote_currency(holding.symbol, series.currency, series.instrument.asset_type)
        if currency not in {"CNY", "USD"}:
            missing[holding.symbol] = "缺少可用的人民币转换口径"
            continue
        rows = session.execute(
            select(MarketDataBar.bar_time, MarketDataBar.adj_close)
            .where(MarketDataBar.series_id == series.id, MarketDataBar.adj_close > 0,
                   MarketDataBar.bar_time <= datetime.combine(date.today(), time.max))
            .order_by(MarketDataBar.bar_time)
        )
        closes = []
        for bar_time, adjusted in rows:
            day = bar_time.date()
            rate = 1.0
            if currency == "USD":
                index = bisect_right(fx_dates, day) - 1
                if index < 0 or (day - fx_dates[index]).days > 7:
                    continue
                rate = fx_rates[index]
            price = float(adjusted) * rate
            if isfinite(price) and price > 0:
                closes.append((day, price))
        if closes:
            result.append(ReviewHistory(holding, closes))
        else:
            missing[holding.symbol] = "缺少复权收盘价或同期美元兑人民币汇率"
    return result, missing


def _read_review_ledger(directory: Path):
    try:
        snapshot, positions, active_codes, excluded = _read_holdings(directory)
        start, end = _read_orders(directory, snapshot, positions, active_codes)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("无法计算，请核对台账的持仓成本、确认日期和交易金额字段。") from exc
    return snapshot, start, end, positions, excluded


def _load_histories(positions: dict[str, LedgerPosition]):
    holdings = [ReviewHolding(symbol, position.value, position.cost, position.orders)
                for symbol, position in positions.items() if position.value > 0 and position.cost > 0]
    with read_only_session() as session:
        return _histories(session, holdings)


def run_holding_review(directory: Path, *, horizon: int, fee_bps: int) -> dict[str, object]:
    snapshot, start, end, positions, excluded = _read_review_ledger(directory)
    histories, missing = _load_histories(positions)
    history_by_symbol = {history.holding.symbol: history for history in histories}
    rows = []
    for symbol, position in positions.items():
        history = history_by_symbol.get(symbol)
        comparison = compare_holding_review([history] if history else [], horizon, fee_bps)
        rows.append({
            "symbol": symbol,
            "names": position.names,
            "opening_pnl_pct": round((position.value / position.cost - 1) * 100, 2) if position.cost > 0 else None,
            "monthly_budget": round(sum(position.orders.values()), 2),
            "order_count": position.order_count,
            "data_start": history.closes[0][0] if history else None,
            "data_end": history.closes[-1][0] if history else None,
            "reason": (None if comparison["sample_count"] else
                       missing.get(symbol, "持仓成本或市值无效" if not history else "日线不足以覆盖所选窗口")),
            **comparison,
        })
    dca_symbols = [symbol for symbol, position in positions.items() if position.order_count]
    dca_histories = [history_by_symbol[symbol] for symbol in dca_symbols if symbol in history_by_symbol]
    portfolio = compare_holding_review(
        dca_histories if len(dca_histories) == len(dca_symbols) else [], horizon, fee_bps,
    )
    return {
        "snapshot_date": snapshot,
        "orders_start": start,
        "orders_end": end,
        "excluded": excluded,
        "rows": rows,
        "portfolio": {
            "symbols": dca_symbols,
            "monthly_budget": round(sum(sum(positions[symbol].orders.values()) for symbol in dca_symbols), 2),
            **portfolio,
        },
    }


def run_holding_review_curve(
    directory: Path, *, start_date: date, horizon: int, fee_bps: int, alternative: str, symbol: str | None,
) -> dict[str, object]:
    _, _, _, positions, _ = _read_review_ledger(directory)
    selected = {code: position for code, position in positions.items()
                if position.order_count and (symbol is None or code == symbol.strip().upper())}
    if not selected:
        raise ValueError("所选范围没有可用于对照的定投流水。")
    histories, _ = _load_histories(selected)
    if len(histories) != len(selected):
        raise ValueError("所选范围缺少有效的持仓成本或行情。")
    return holding_review_curve(histories, start_date, horizon, fee_bps, alternative)
