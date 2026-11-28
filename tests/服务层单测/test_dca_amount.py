"""三种投入模式的资金、份额和自动补资账目回归。"""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from strategy_studio.domains.dca.engine import (
    DcaSettings, calculate_dca_details, compare_dca, simulate_dca_position, DcaOpeningPosition,
)
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("CN", 100, 100, 1_000_000, "test", "")
DAYS = [date(2026, 1, d) for d in (6, 7, 9, 14)]
PRICES = list(zip(DAYS, (3, 3, 6, 3)))
SETTINGS = DcaSettings(DAYS[1], DAYS[-1], base_amount=600)


def test_default_amount_preserves_inverse_price_weight_and_cashflow():
    data = calculate_dca_details(PRICES, [], SETTINGS, "fixed", order_rule=RULE)
    assert SETTINGS.investment_mode == "amount"
    assert [t["units"] for t in data["transactions"]] == [200, 100, 200]
    assert [t["contribution"] for t in data["transactions"]] == [600] * 3
    assert data["result"]["invested_amount"] == 1800
    assert data["result"]["final_value"] == 1500
    assert data["result"]["supplemental_contributions"] == 0
    quantity = calculate_dca_details(PRICES, [], replace(SETTINGS, investment_mode="quantity", base_quantity=100), "fixed", order_rule=RULE)
    assert [t["units"] for t in quantity["transactions"]] == [100] * 3
    assert [t["contribution"] for t in quantity["transactions"]] == [300, 600, 300]
    assert quantity["result"]["return_pct"] == -25


def test_amount_fee_and_unfilled_budget_carry_without_double_deposit():
    data = calculate_dca_details(PRICES, [], replace(SETTINGS, minimum_fee=5), "fixed", order_rule=RULE,
                                 trading_volumes={DAYS[1]: 0, DAYS[2]: 10000, DAYS[3]: 10000})
    rows = data["transactions"]
    assert [t["units"] for t in rows] == [0, 100, 300]
    assert [t["budget_cash"] for t in rows] == [600, 595, 290]
    assert data["result"]["invested_amount"] == 1800
    assert data["result"]["purchase_amount"] == 1500
    assert data["result"]["fees"] == 10
    assert data["result"]["final_value"] == 1490
    assert rows[0]["reason_code"] == "no_volume"


def test_cost_strategy_supplements_full_amount_and_tracks_gross_extra():
    prices = list(zip(DAYS, (6, 6, 3, 3)))
    data = calculate_dca_details(prices, [], SETTINGS, "alipay_change", order_rule=RULE)
    rows = data["transactions"]
    assert [t["planned_amount"] for t in rows] == [600, 600, 1200]
    assert [t["supplemental_contribution"] for t in rows] == [0, 0, 600]
    assert [t["units"] for t in rows] == [100, 200, 400]
    assert data["result"]["base_contributions"] == 1800
    assert data["result"]["supplemental_contributions"] == 600
    assert data["result"]["invested_amount"] == 2400


@pytest.mark.parametrize("strategy", ["fixed", "alipay", "alipay_change", "danjuan"])
@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_cash_ledger_reconciles_with_dividends_and_summary(strategy, mode):
    config = replace(SETTINGS, investment_mode=mode, base_quantity=100, minimum_fee=5)
    reference = [(DAYS[0] - timedelta(days=i), 100) for i in range(300)]
    kwargs = dict(order_rule=RULE, corporate_actions=[(DAYS[2], "dividend", .1)])
    data = calculate_dca_details(PRICES, reference, config, strategy, **kwargs)
    result = data["result"]
    assert result == next(r for r in compare_dca(PRICES, reference, config, **kwargs)["strategies"] if r["strategy"] == strategy)
    assert sum(t["base_contribution"] for t in data["transactions"]) == pytest.approx(result["base_contributions"])
    assert sum(t["supplemental_contribution"] for t in data["transactions"]) == pytest.approx(result["supplemental_contributions"])
    assert result["invested_amount"] == pytest.approx(result["base_contributions"] + result["supplemental_contributions"])
    assert result["invested_amount"] + result["dividend_income"] == pytest.approx(result["purchase_amount"] + result["fees"] + result["cash_balance"])
    assert result["final_value"] == pytest.approx(result["market_value"] + result["cash_balance"])
    if strategy == "alipay_change":
        assert data["transactions"][1]["reason_code"] == "dividend_pause"
        assert data["transactions"][1]["contribution"] == 0


def test_auto_amount_is_fixed_at_initial_lot_cost_and_does_not_follow_later_prices():
    data = calculate_dca_details(PRICES, [], replace(SETTINGS, base_amount=None, minimum_fee=5), "fixed", order_rule=RULE)
    assert data["parameters"]["base_amount"] == 305
    assert [t["contribution"] for t in data["transactions"]] == [305] * 3
    assert [t["units"] for t in data["transactions"]] == [100, 0, 200]
    assert data["transactions"][1]["reason_code"] == "budget_remainder"


def test_opening_position_is_not_counted_as_new_base_or_supplemental_contribution():
    opening = DcaOpeningPosition(DAYS[0], Decimal(100), Decimal(600), Decimal(3))
    data = simulate_dca_position(PRICES, [], SETTINGS, opening=opening, order_rule=RULE,
                                 strategies=("alipay_change",), include_details=True)
    result = data["strategies"][0]
    assert result["additional_contributions"] == result["base_contributions"] + result["supplemental_contributions"]
    assert result["invested_amount"] == 300 + result["additional_contributions"]


def test_explicit_amount_needs_no_first_day_calibration():
    data = calculate_dca_details(PRICES[1:], [], SETTINGS, "fixed", order_rule=RULE)
    assert len(data["transactions"]) == 3
    assert data["quantity_reference"]["calibration_only"] is False
    automatic = calculate_dca_details(PRICES[1:], [], replace(SETTINGS, base_amount=None), "fixed", order_rule=RULE)
    assert len(automatic["transactions"]) == 2
    assert automatic["quantity_reference"]["calibration_only"] is True


def test_bounded_amount_missing_reference_keeps_budget_and_correct_reason():
    data = calculate_dca_details(PRICES[1:], [], replace(SETTINGS, execution_mode="bounded_close"), "fixed",
                                 order_rule=RULE, trading_volumes=dict.fromkeys(DAYS, 10000))
    assert data["transactions"][0]["reason_code"] == "missing_reference"
    assert data["transactions"][0]["budget_cash"] == 600
    assert data["transactions"][0]["contribution"] == 600


def test_ideal_fixed_fully_invests_fractional_shares_without_execution_constraints():
    config = replace(SETTINGS, investment_mode="ideal_amount", base_amount=1,
                     fee_rate_bps=10, minimum_fee=5, slippage_bps=100,
                     execution_mode="bounded_close", price_limit_bps=0, volume_participation_pct=.01)
    rule = BuyOrderRule("CN", 100, 100, 100, "test", "")
    data = calculate_dca_details(PRICES, [], config, "fixed", order_rule=rule,
                                 trading_volumes={DAYS[1]: 0, DAYS[2]: None})
    rows, result = data["transactions"], data["result"]
    assert [t["units"] for t in rows] == pytest.approx([1/3, 1/6, 1/3])
    assert result["units"] == pytest.approx(5/6)
    assert result["invested_amount"] == result["purchase_amount"] == 3
    assert result["final_value"] == pytest.approx(2.5)
    assert result["return_pct"] == pytest.approx(-100/6)
    assert result["fees"] == result["budget_cash"] == result["skip_count"] == 0
    assert all(t["amount"] == 1 and t["price_limit"] is None and t["reason_code"] is None for t in rows)
    assert data["parameters"]["minimum_fee"] == data["parameters"]["slippage_bps"] == 0
    assert data["parameters"]["execution_mode"] == "close"
    large = calculate_dca_details(PRICES, [], replace(config, base_amount=6000), "fixed", order_rule=rule)
    assert large["transactions"][0]["units"] == 2000


@pytest.mark.parametrize("strategy", ["fixed", "alipay", "alipay_change", "danjuan"])
def test_ideal_algorithms_spend_every_planned_amount_and_keep_fractional_split_holdings(strategy):
    reference = [(DAYS[0] - timedelta(days=i), 100) for i in range(300)]
    config = replace(SETTINGS, investment_mode="ideal_amount", base_amount=1)
    data = calculate_dca_details(PRICES, reference, config, strategy, order_rule=RULE,
                                 corporate_actions=[(DAYS[2], "split", 2)], trading_volumes=dict.fromkeys(DAYS, 0))
    rows, result = data["transactions"], data["result"]
    assert all(t["amount"] == t["contribution"] == t["planned_amount"] for t in rows)
    assert all(t["budget_cash"] == 0 and t["fee"] == 0 for t in rows)
    assert all(t["units"] == pytest.approx(t["amount"] / t["price"]) for t in rows)
    assert result["units"] == pytest.approx(rows[0]["units"] * 2 + sum(t["units"] for t in rows[1:]))
    assert result["invested_amount"] == pytest.approx(result["base_contributions"] + result["supplemental_contributions"])
