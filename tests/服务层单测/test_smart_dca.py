from datetime import date, datetime, timedelta


from decimal import Decimal


from types import SimpleNamespace


from unittest.mock import MagicMock, patch


import pytest


from sqlalchemy.dialects import postgresql


from strategy_studio.domains.dca.engine import (
    DcaSettings, alipay_change_multiplier, alipay_multiplier, build_schedule, calculate_dca_details,
    compare_dca, danjuan_quantity, round_buy_quantity,
    simulate_buy,
)


from strategy_studio.domains.dca.cashflows import calculate_xirr


from strategy_studio.persistence.repositories.smart_dca import load_dca_prices, restore_yahoo_execution_prices, restore_yahoo_trading_volumes


from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule, resolve_buy_order_rule


from strategy_studio.domains.symbols.quote_currency import resolve_quote_currency


def settings(start="2026-01-07", end="2026-01-16", **kwargs):
    kwargs.setdefault("base_quantity", 500)
    kwargs.setdefault("investment_mode", "quantity")
    return DcaSettings(date.fromisoformat(start), date.fromisoformat(end), **kwargs)


def reference_rows(end="2026-01-16", count=600):
    last = date.fromisoformat(end)
    return [(last - timedelta(days=count - i), 100) for i in range(count + 1)]


def result(payload, key):
    return next(item for item in payload["strategies"] if item["strategy"] == key)


@pytest.mark.parametrize(("price", "expected"), [(100, ".9"), (114.99, ".9"), (115, ".8"),
                                                  (150, ".7"), (200, ".6"), (300, ".6")])
def test_alipay_above_mean_boundaries(price, expected):
    p = Decimal(str(price))
    prices = [100 + (100 - p) / 10] * 10 + [Decimal(100)] * 169 + [p]
    assert alipay_multiplier(prices, 180) == Decimal(expected)


@pytest.mark.parametrize(("price", "tier"), [(99, 0), (95, 1), (90, 2), (80, 3), (70, 4), (60, 5), (50, 5)])
@pytest.mark.parametrize("volatile", [False, True])
def test_alipay_below_mean_tiers(price, tier, volatile):
    p = Decimal(price)
    prices = [200 - p] * 10 + [Decimal(100)] * 160 + [p] * 10
    if volatile:
        # 官方只有振幅大于 5% 才减扣，同时保持均线为 100。
        prices[-2] = p * Decimal("1.050001")
        prices[0] -= p * Decimal("0.050001")
    assert alipay_multiplier(prices, 180) == Decimal("0.6" if volatile else "1.6") + Decimal("0.1") * tier


@pytest.mark.parametrize("amplitude,expected", [(".049999", "1.7"), (".05", "1.7"), (".050001", ".7")])
def test_alipay_official_amplitude_boundary(amplitude, expected):
    # 最后 10 日最低 95，均线恰为 100；分别位于振幅阈值两侧及端点。
    p, a = Decimal(95), Decimal(amplitude)
    prices = [Decimal(105)] * 10 + [Decimal(100)] * 160 + [p] * 10
    prices[-2] += p * a
    prices[0] -= p * a
    assert alipay_multiplier(prices, 180) == Decimal(expected)


def test_schedule_waits_rolls_and_merges_without_spilling():
    config = settings("2026-01-05", "2026-01-12")
    days = [date(2026, 1, d) for d in (5, 6, 8, 12, 13)]
    assert build_schedule(days, config) == [date(2026, 1, 8), date(2026, 1, 12)]
    # 周三、周五同时休市，次周一仅补一笔。
    assert build_schedule([date(2026, 1, 12)], config) == [date(2026, 1, 12)]
    assert build_schedule([date(2026, 1, 13)], config) == []
    assert build_schedule([date(2026, 1, 5), date(2026, 1, 6)], config) == []
    assert build_schedule([date(2026, 1, 2)], settings("2025-12-31", "2026-01-02")) == [date(2026, 1, 2)]


def test_monthly_schedule_clamps_short_month_and_rolls_across_year():
    config = settings("2025-12-30", "2026-03-03", frequency="monthly", month_day=31)
    days = [date(2026, 1, 2), date(2026, 1, 30), date(2026, 2, 2), date(2026, 2, 27), date(2026, 3, 2)]
    assert build_schedule(days, config) == [days[0], days[2], days[4]]


@pytest.mark.parametrize(("threshold", "positive_before", "positive_at", "negative_before", "negative_at"), [
    (".025", "1", ".9", "1", "1.2"), (".05", ".9", ".8", "1.2", "1.4"),
    (".075", ".8", ".7", "1.4", "1.6"), (".10", ".7", ".6", "1.6", "1.8"),
    (".15", ".6", ".55", "1.8", "1.9"), (".20", ".55", ".525", "1.9", "1.95"),
    (".25", ".525", ".5", "1.95", "2"),
])
def test_alipay_change_all_tier_boundaries(threshold, positive_before, positive_at, negative_before, negative_at):
    edge, epsilon = Decimal(threshold), Decimal(".00000001")
    for sign, before, at in ((1, positive_before, positive_at), (-1, negative_before, negative_at)):
        assert alipay_change_multiplier(sign * (edge - epsilon)) == Decimal(before)
        assert alipay_change_multiplier(sign * edge) == Decimal(at)
        assert alipay_change_multiplier(sign * (edge + epsilon)) == Decimal(at)
    assert alipay_change_multiplier(Decimal(0)) == 1
    assert alipay_change_multiplier(Decimal(10)) == Decimal(".5")
    assert alipay_change_multiplier(Decimal("-.99")) == 2


@pytest.mark.parametrize(("symbol", "recorded", "asset", "expected"), [
    ("1810.HK", "", "equity", "HKD"), ("89988.HK", "", "equity", "CNY"),
    ("900901.SS", "", "equity", "USD"), ("200002.SZ", "", "equity", "HKD"),
    ("510300.SS", "", "etf", "CNY"), ("7203.T", "", "equity", "JPY"),
    ("SPY", "", "etf", "USD"), ("BRK-B", "", "equity", "USD"),
    ("9188.HK", "USD", "etf", "USD"), ("9188.HK", "", "etf", ""),
])
def test_currency_metadata_and_counter_specific_fallback(symbol, recorded, asset, expected):
    assert resolve_quote_currency(symbol, recorded, asset)[0] == expected


def test_yahoo_split_adjustment_is_undone_including_splits_after_visible_end():
    rows = [(date(2020, 1, 1), 25), (date(2021, 1, 1), 30)]
    actions = [(date(2021, 1, 1), "split", 2), (date(2022, 1, 1), "split", 2),
               (date(2020, 1, 1), "dividend", .25)]
    restored, events = restore_yahoo_execution_prices(rows, actions)
    assert restored == [(date(2020, 1, 1), 100), (date(2021, 1, 1), 60)]
    assert events[-1] == (date(2020, 1, 1), "dividend", 1)
    assert restore_yahoo_trading_volumes([(day, 4000) for day, _ in rows], actions) == {
        date(2020, 1, 1): 1000, date(2021, 1, 1): 2000}


def test_repository_uses_close_for_orders_adj_close_for_reference_and_full_window():
    config = settings("2010-01-01", "2026-01-16")
    rows = [SimpleNamespace(bar_time=datetime(2010, 1, 1) + timedelta(days=i), close=100, adj_close=90, volume=1000) for i in range(3000)]
    session = MagicMock()
    session.execute.side_effect = [SimpleNamespace(all=lambda: []), SimpleNamespace(all=lambda: rows), SimpleNamespace(all=lambda: [])]
    series = SimpleNamespace(id=123, currency="CNY", instrument=SimpleNamespace(asset_type="etf"))
    with patch("strategy_studio.persistence.repositories.smart_dca.get_active_market_data_series_for_symbol", return_value=series) as resolve:
        data = load_dca_prices(session, "510300.SS", config)
    assert resolve.call_count == 1
    assert len(data["target"]) == 3000
    assert data["target"][0][1] == 100
    assert data["reference"][0][1] == 90
    assert data["asset_type"] == "etf"
    queries = [str(call.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})) for call in session.execute.call_args_list]
    assert "LIMIT 250" in queries[0]
    assert "LIMIT" not in queries[1]
    assert "market_data_bars.close" in queries[1]
    assert "2026-01-16 23:59:59.999999" in queries[1]


@pytest.mark.parametrize(("symbol", "asset", "minimum", "step", "maximum"), [
    ("SPY", "etf", 1, 1, None), ("BRK-B", "equity", 1, 1, None),
    ("510300.SS", "etf", 100, 100, 1000000), ("000001.SZ", "equity", 100, 100, 1000000),
    ("688001.SS", "equity", 200, 1, 100000), ("300750.SZ", "equity", 100, 100, 300000),
    ("920001.BJ", "equity", 100, 1, 1000000), ("7203.T", "equity", 100, 100, None),
])
def test_market_order_rules(symbol, asset, minimum, step, maximum):
    rule = resolve_buy_order_rule(symbol, asset)
    assert (rule.minimum_quantity, rule.quantity_step, rule.maximum_quantity) == (minimum, step, maximum)


def test_hk_uses_instrument_board_lot_and_refuses_missing_rules():
    with patch("strategy_studio.domains.symbols.buy_order_rules.resolve_lot_size_rule", return_value=SimpleNamespace(lot_size=200, source="test")):
        assert resolve_buy_order_rule("1810.HK", "equity").minimum_quantity == 200
    with patch("strategy_studio.domains.symbols.buy_order_rules.resolve_lot_size_rule", side_effect=ValueError("missing")):
        with pytest.raises(ValueError, match="无法确认"):
            resolve_buy_order_rule("1810.HK", "equity")
    for symbol, kind in (("^HSI", "index"), ("000300.SS", "equity"), ("1306.T", "etf"), ("BTC-USD", "crypto")):
        with pytest.raises(ValueError):
            resolve_buy_order_rule(symbol, kind)
