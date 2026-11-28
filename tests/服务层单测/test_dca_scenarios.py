from datetime import date, timedelta
from decimal import Decimal
from dataclasses import replace
import math

import pytest

from strategy_studio.domains.dca.engine import DcaSettings, DcaOpeningPosition, simulate_dca_position
from strategy_studio.domains.dca.scenarios import scenario_context, generate_path, simulate_scenarios, iterate_scenarios, future_dates
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("US", 1, 1, None, "test", "")
ASSUMPTIONS = [{"return_pct": r, "volatility_multiplier": v, "half_life_days": 20}
               for r, v in ((-40, 1), (0, .35), (40, 1), (0, 1.5))]


@pytest.fixture
def market():
    days = [date(2023, 1, 1) + timedelta(days=i) for i in range(900)]
    rows = [(day, 100 * math.exp(.04 * math.sin(i / 8))) for i, day in enumerate(days) if day.weekday() < 5]
    prices = {"target": rows, "adjusted": rows[-254:], "reference": rows,
              "volumes": dict.fromkeys([day for day, _ in rows], 100000), "currency": "USD",
              "currency_source": "test", "corporate_actions": [], "asset_type": "equity"}
    context = scenario_context("SPY", prices, RULE, 180)
    return context, prices


@pytest.mark.parametrize("cost", [800, 1200])
def test_opening_cost_and_profit_are_separate(cost):
    start = date(2026, 1, 5)
    opening = DcaOpeningPosition(start - timedelta(days=1), Decimal("10.5"), Decimal(cost), Decimal(100))
    settings = DcaSettings(start, start + timedelta(days=7), investment_mode="quantity", base_quantity=10, weekdays=(1,), minimum_fee=2)
    data = simulate_dca_position([(opening.valuation_date, 100), (start, 100), (start + timedelta(days=7), 110)], [],
                                settings, opening=opening, order_rule=RULE, include_details=True,
                                strategies=("fixed", "alipay_change", "danjuan"))
    for row in data["strategies"]:
        assert row["status"] == "ok"
        assert row["total_profit"] - row["profit"] == pytest.approx(1050 - cost)
        assert row["fees"] == 4
        assert row["units"] > 10.5
        assert row["equity_curve"][0]["daily_profit"] == -2
        assert row["equity_curve"][0]["unit_nav"] < 1
        for point in row["equity_curve"]:
            assert point["total_assets"] == pytest.approx(point["market_value"] + point["cash_balance"])
    change = data["strategies"][1]["transactions"][0]
    assert change["decision"]["average_cost"] == pytest.approx(cost / 10.5)
    egg = data["strategies"][2]["transactions"][0]
    assert egg["decision"]["target_value"] == 2050
    assert egg["planned_units"] == 10


def test_paths_reproducible_and_same_symbol_shares_returns(market):
    context, _ = market
    kwargs = dict(months=3, seed=42, scenario_index=0, path_id=3, same_reference=True)
    first = generate_path(context, ASSUMPTIONS[0], **kwargs)
    assert first == generate_path(context, ASSUMPTIONS[0], **kwargs)
    assert first != generate_path(context, ASSUMPTIONS[0], **{**kwargs, "seed": 43})
    for (_, price), (_, reference) in zip(*first):
        assert price / context["price"] == pytest.approx(reference / context["reference_price"])
    assert all(day.weekday() < 5 and price > 0 for day, price in first[0])


def test_old_fractional_holding_new_board_lot_fees_and_skipped_budget():
    as_of, first, second = date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 12)
    opening = DcaOpeningPosition(as_of, Decimal("150.5"), Decimal(2000), Decimal(10))
    settings = DcaSettings(first, second, investment_mode="quantity", base_quantity=200, weekdays=(1,), minimum_fee=5)
    rule = BuyOrderRule("HK", 200, 200, 600000, "test", "")
    data = simulate_dca_position([(as_of, 10), (first, 10), (second, 12)], [], settings,
        opening=opening, order_rule=rule, strategies=("fixed",), include_details=True)
    result = data["strategies"][0]
    buy, skip = result["transactions"]
    assert buy["units"] == 200
    assert buy["fee"] == 5
    assert buy["total_units"] == 350.5  # 旧碎股保留，新买入遵守整手限制。
    assert skip["status"] == "filled"
    assert skip["units"] == 200
    assert skip["contribution"] == 2405
    assert result["profit"] == 691
    assert result["total_profit"] == 196
    assert result["additional_contributions"] == 4410
    assert result["fees"] == 10
    assert result["equity_curve"][0]["daily_profit"] == -5


def test_first_future_decision_uses_valuation_price_before_price_jump():
    as_of, day = date(2026, 1, 2), date(2026, 1, 5)
    opening = DcaOpeningPosition(as_of, Decimal(10), Decimal(1200), Decimal(100))
    settings = DcaSettings(day, day, investment_mode="quantity", base_quantity=100, weekdays=(1,))
    data = simulate_dca_position([(as_of, 100), (day, 200)], [], settings,
        opening=opening, order_rule=RULE, strategies=("alipay_change", "danjuan"), include_details=True)
    change, egg = [row["transactions"][0] for row in data["strategies"]]
    assert change["decision"]["reference_price"] == 100
    assert change["decision"]["multiplier"] == 1.9
    assert change["decision"]["average_cost"] == 120
    assert egg["decision"]["target_value"] == 11000
    assert egg["decision"]["position_value"] == 1000
    assert egg["planned_units"] == 100


@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_summary_representative_details_reconcile(market, mode):
    context, prices = market
    settings = DcaSettings(date(2025, 1, 1), date(2025, 2, 1), investment_mode=mode, base_amount=20000, base_quantity=200, reference_symbol="SPY", ma_window=180)
    kwargs = dict(cost=1200, units=10, months=3, seed=42, assumptions=ASSUMPTIONS, path_count=3)
    data = simulate_scenarios(context, prices, RULE, settings, **kwargs)
    assert len(data["scenarios"]) == 4
    for scenario in data["scenarios"]:
        for result in scenario["strategies"]:
            assert result["status"] == "ok"
            metrics = result["metrics"]
            assert metrics["profit"]["p10"] <= metrics["profit"]["p50"] <= metrics["profit"]["p90"]
            assert result["profit_curve"]["p50"][0] == 0
            detail = simulate_scenarios(context, prices, RULE, settings, **kwargs,
                selected_scenario=scenario["key"], path_id=result["representatives"]["p50"], strategy=result["strategy"])
            last = detail["details"]["equity_curve"][-1]
            bars = detail["price_bars"]
            assert len(bars) == len(detail["details"]["equity_curve"])
            assert bars[0]["open"] == context["price"]
            assert bars[-1]["close"] == last["price"]
            assert all(bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["open"], bar["close"]) <= bar["high"] for bar in bars)
            assert all(bar["source"] == "dca-scenario" for bar in bars)
            assert detail["details"]["result"]["profit"] == pytest.approx(metrics["profit"]["p50"])
            assert last["total_profit"] - last["profit"] == pytest.approx(data["opening"]["profit"])
            assert last["profit"] == detail["details"]["result"]["profit"]
            if result["strategy"] == "fixed":
                assert metrics["excess_fixed"] == dict.fromkeys(("p10", "p50", "p90"), 0)


def test_missing_calibration_and_volume_are_explicit(market):
    context, prices = market
    short = {**prices, "adjusted": prices["adjusted"][-20:], "reference": []}
    context = scenario_context("SPY", short, RULE, 180)
    assert context["annual_volatility_pct"] is None
    assert context["reference_error"]
    with pytest.raises(ValueError, match="人工年化波动率"):
        generate_path(context, ASSUMPTIONS[0], months=3, seed=42, scenario_index=0, path_id=0)
    assert generate_path(context, ASSUMPTIONS[0], months=3, seed=42, scenario_index=0, path_id=0, manual_volatility=30)
    assert scenario_context("SPY", {**prices, "volumes": {}}, RULE, 180)["assumed_volume"] is None


def test_ideal_scenario_can_run_without_volume(market):
    _, prices = market
    prices = {**prices, "volumes": {}}
    context = scenario_context("SPY", prices, RULE, 180)
    settings = DcaSettings(date(2025, 1, 1), date(2025, 2, 1), investment_mode="ideal_amount",
                           base_amount=1, reference_symbol="SPY", ma_window=180)
    data = simulate_scenarios(context, prices, RULE, settings, cost=1200, units=10,
                              months=3, seed=42, assumptions=ASSUMPTIONS, path_count=1)
    assert all(r["status"] == "ok" for scenario in data["scenarios"] for r in scenario["strategies"])


def test_zero_volatility_center_and_end_of_month(market):
    context, _ = market
    target, _ = generate_path(context, ASSUMPTIONS[2], months=12, seed=42, scenario_index=2, path_id=0, manual_volatility=0)
    assert target[-1][1] == pytest.approx(context["price"] * 1.4)
    assert future_dates(date(2024, 2, 29), 12)[-1] == date(2025, 2, 28)


@pytest.mark.parametrize("cost", [30040, 80000])
def test_latest_close_anchors_simulation_after_historical_gap(market, cost):
    _, prices = market
    rows = [(date(2026, 10, 19), 30.04), (date(2026, 10, 20), 45.57), (date(2026, 10, 23), 45.88)]
    prices = {**prices, "target": rows, "adjusted": rows,
              "reference": [(day, 4.18) for day, _ in rows], "volumes": dict.fromkeys([day for day, _ in rows], 100000)}
    context = scenario_context("BRZE", prices, RULE, 250)
    assert context["valuation_date"] == "2026-10-23"
    assert context["price"] == 45.88
    settings = DcaSettings(date(2026, 10, 23), date(2027, 10, 23), investment_mode="quantity", base_quantity=200)
    detail = simulate_scenarios(context, prices, RULE, settings, cost=cost, units=1000,
        months=12, seed=42, assumptions=ASSUMPTIONS, manual_volatility=0,
        selected_scenario="fall", path_id=0, strategy="fixed")
    bars = detail["price_bars"]
    assert bars[0]["bar_time"] == "2026-10-26 00:00:00"
    assert bars[0]["open"] == 45.88
    assert bars[0]["close"] == pytest.approx(45.88 * .6 ** (1 / len(bars)))
    assert all(right["open"] == left["close"] for left, right in zip(bars, bars[1:]))
    assert detail["opening"]["market_value"] == 45880
    assert detail["opening"]["profit"] == 45880 - cost


def test_snapshot_changes_with_prices_volume_or_order_rule(market):
    context, prices = market
    assert scenario_context("SPY", prices, RULE, 180)["fingerprint"] == context["fingerprint"]
    assert scenario_context("SPY", prices, replace(RULE, minimum_quantity=2), 180)["fingerprint"] != context["fingerprint"]
    assert scenario_context("SPY", {**prices, "volumes": {}}, RULE, 180)["fingerprint"] != context["fingerprint"]


def test_progress_is_incremental_and_closing_iterator_stops_work(market):
    from unittest.mock import patch
    context, prices = market
    settings = DcaSettings(date(2025, 1, 1), date(2025, 2, 1), investment_mode="quantity", base_quantity=200, reference_symbol="SPY", ma_window=180)
    kwargs = dict(cost=1200, units=10, months=3, seed=42, assumptions=ASSUMPTIONS, path_count=2)
    with patch("strategy_studio.domains.dca.scenarios.simulate_dca_position", wraps=simulate_dca_position) as compute:
        events = iterate_scenarios(context, prices, RULE, settings, **kwargs)
        assert next(events)["completed"] == 0
        assert compute.call_count == 0
        assert next(events)["completed"] == 1
        assert compute.call_count == 1
        events.close()
        assert list(events) == []
        assert compute.call_count == 1
    messages = list(iterate_scenarios(context, prices, RULE, settings, **kwargs))
    completed = [event["completed"] for event in messages if event["type"] == "progress"]
    assert completed == [*range(9), 8]
    assert messages[-1]["type"] == "result"
    assert messages[-2]["stage"] == "汇总收益分布"
