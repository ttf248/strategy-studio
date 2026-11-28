"""缩小价格范围后仍保留跨市场日期轴和开仓盯市。"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from strategy_studio.domains.signals.equity_queries import _fetch_equity_curve_price_history
from strategy_studio.domains.signals.equity_calculation import _build_signal_equity_curve
from tests.服务层单测.test_research_price_accounting import segment


@pytest.mark.parametrize("open_position", [False, True])
@pytest.mark.parametrize("direction", ["buy", "sell"])
def test_scoped_prices_equal_full_history_with_flat_calendar_gaps(open_position, direction):
    engine = create_engine("sqlite://")
    day = datetime(2026, 1, 1)
    items = [
        segment(1, "2026-01-01 00:00:00", "2026-01-02 00:00:00"),
        segment(2, "2026-01-08 00:00:00", "2026-01-10 00:00:00"),
    ]
    items[0].update(direction=direction, signal=1 if direction == "buy" else 0)
    if open_position:
        # 旧观察日之后仍有行情时，也必须保留后续全局盯市。
        items[0].update(signal_status=1, end_time="", latest_date="2026-01-02", end_price=None)
    original = {1: [], 2: []}
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE market_data_bars (series_id INTEGER, bar_time DATETIME, close FLOAT, adj_close FLOAT)"))
        for sid in [1, 2]:
            for offset in range(10):
                # 第五天仅已平仓的序列 1 有行情：不能从日期轴删除。
                if sid == 2 and offset == 4:
                    continue
                stamp = day + timedelta(days=offset)
                price = 100 + sid * offset
                original[sid].append((stamp, float(price)))
                conn.execute(text("INSERT INTO market_data_bars VALUES (:sid, :stamp, :close, :adj)"), {"sid": sid, "stamp": stamp.strftime("%Y-%m-%d %H:%M:%S.%f"), "close": price*2, "adj": price})
    with Session(engine) as session:
        prices, timeline = _fetch_equity_curve_price_history(session, items)
        assert _fetch_equity_curve_price_history(session, []) == ({}, [])
    assert len(timeline) == 10
    if not open_position:
        assert sum(map(len, prices.values())) == 5
    expected = _build_signal_equity_curve(items, original)
    assert _build_signal_equity_curve(items, prices, daily_timeline=timeline) == expected
    engine.dispose()
