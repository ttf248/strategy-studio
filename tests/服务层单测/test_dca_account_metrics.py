from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from strategy_studio.domains.dca.engine import (
    DcaSettings, DcaCheckpointEvaluator, calculate_dca_details, compare_dca, simulate_amount_buy,
)
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("US", 1, 1, None, "test", "")
DAYS = [date(2026, 1, d) for d in (6, 7, 8, 9, 12, 14)]
PRICES = list(zip(DAYS, (10, 10, 5, 10, 5, 5)))
SETTINGS = DcaSettings(DAYS[1], DAYS[-1], investment_mode="ideal_amount", base_amount=100)


def test_daily_loss_episodes_funding_integral_and_account_cost_have_independent_answers():
    data = calculate_dca_details(PRICES, [], SETTINGS, "fixed", order_rule=RULE)
    result, history = data["result"], data["account_history"]
    m = result["account_metrics"]
    assert result["invested_amount"] == 300
    assert result["units"] == 40
    assert m["average_cost"] == m["break_even_price"] == 7.5
    assert m["max_loss_amount"] == 100
    assert m["max_loss_pct"] == 50
    assert m["capital_days"] == 1200
    assert m["funding_days"] == 7
    assert m["observed_days"] == 8
    assert (m["profit_days"], m["flat_days"], m["loss_days"]) == (0, 4, 4)
    assert m["average_invested_amount"] == pytest.approx(1200 / 7)
    assert m["first_recovery_date"] == "2026-01-09"
    assert m["first_recovery_days"] == 1
    assert m["longest_loss_days"] == m["current_loss_days"] == 3
    assert m["sustained_recovery_date"] is None
    assert history["loss_periods"] == [
        dict(start_date="2026-01-08", recovery_date="2026-01-09", days=1, ongoing=False),
        dict(start_date="2026-01-12", recovery_date=None, days=3, ongoing=True)]
    assert history["monthly_contributions"] == [dict(month="2026-01", contribution=300, base_contribution=300,
        supplemental_contribution=0, saved_contribution=0)]
    assert result == compare_dca(PRICES, [], SETTINGS, order_rule=RULE)["strategies"][0]


@pytest.mark.parametrize("prices,has_loss,recovered", [((10, 10, 10, 10), False, False),
    ((10, 10, 5, 4), True, False), ((10, 10, 5, 10), True, True), ((10, 10, 12, 14), False, False)])
def test_recovery_does_not_count_initial_zero_or_censor_unrecovered_as_recovered(prices, has_loss, recovered):
    settings = replace(SETTINGS, end_date=DAYS[3])
    data = calculate_dca_details(list(zip(DAYS[:4], prices)), [], settings, "fixed", order_rule=RULE)
    m = data["result"]["account_metrics"]
    assert m["has_loss"] == has_loss
    assert (m["first_recovery_days"] is not None) == recovered
    assert (m["sustained_recovery_date"] is not None) == recovered
    assert m["recovery_count"] == int(recovered)


def test_checkpoint_risk_observes_non_purchase_days_and_all_prefixes():
    engine = DcaCheckpointEvaluator(PRICES, [], SETTINGS, order_rule=RULE)
    result = engine.calculate(SETTINGS.start_date, frozenset(DAYS[2:]))
    for point in result["curves"][0]["points"]:
        end = date.fromisoformat(point["date"])
        daily = compare_dca(PRICES, [], replace(SETTINGS, end_date=end), order_rule=RULE)["strategies"][0]
        assert point["max_drawdown_pct"] == daily["max_drawdown_pct"] == 50
        for key, value in point["account_metrics"].items():
            assert value == daily["account_metrics"][key], (end, key)


def test_amount_reports_budget_quantity_before_single_order_limit():
    rule = BuyOrderRule("CN", 100, 100, 100, "test", "")
    config = replace(SETTINGS, investment_mode="amount", base_amount=6000)
    row = simulate_amount_buy(Decimal(6000), Decimal(3), Decimal(3), 100000, rule, config)
    assert row["requested_units"] == 2000
    assert row["units"] == 100
    assert row["partial_fill"] is True
    assert row["reason_code"] == "order_limit"
    assert row["amount"] == 300


@pytest.mark.parametrize("value,reason", [(None, "missing_volume"), (0, "no_volume")])
def test_missing_volume_and_zero_volume_preserve_budget_but_have_distinct_reasons(value, reason):
    config = replace(SETTINGS, investment_mode="amount", end_date=DAYS[1])
    data = calculate_dca_details(PRICES, [], config, "fixed", order_rule=RULE, trading_volumes={DAYS[1]: value})
    assert data["transactions"][0]["reason_code"] == reason
    assert data["result"]["budget_cash"] == 100
    ideal = calculate_dca_details(PRICES, [], replace(config, investment_mode="ideal_amount"), "fixed",
        order_rule=RULE, trading_volumes={DAYS[1]: value})
    assert ideal["result"]["budget_cash"] == 0
    assert ideal["result"]["account_metrics"]["average_invested_amount"] is None


def test_extra_funding_savings_and_dividend_adjusted_break_even():
    config = replace(SETTINGS, end_date=DAYS[3])
    rows = [(DAYS[0], 10), (DAYS[1], 10), (DAYS[2], 5), (DAYS[3], 5)]
    data = calculate_dca_details(rows, [], config, "alipay_change", order_rule=RULE)
    assert data["result"]["supplemental_contributions"] == 100
    assert data["result"]["net_contribution_vs_fixed"] == 100
    assert data["result"]["account_metrics"]["max_single_contribution"] == 200
    dividend = calculate_dca_details(rows, [], config, "fixed", order_rule=RULE, corporate_actions=[(DAYS[2], "dividend", 1)])
    assert dividend["result"]["account_metrics"]["average_cost"] == pytest.approx(200/30)
    assert dividend["result"]["account_metrics"]["break_even_price"] == pytest.approx(190/30)
    rising = calculate_dca_details(list(zip(DAYS[:4], (10, 10, 20, 20))), [], config, "alipay_change", order_rule=RULE)
    assert rising["result"]["account_metrics"]["saved_contributions"] == 50
    assert rising["result"]["net_contribution_vs_fixed"] == -50


def test_rolling_pairing_denominators_and_censored_recovery_are_separate():
    from types import SimpleNamespace
    from strategy_studio.domains.dca.rolling import _record_group, _summarize
    buckets = {}
    end = date(2026, 1, 14)
    for i, (fixed_ok, gain, recovering) in enumerate([(True, 12, True), (True, 8, False), (False, 15, False)]):
        start = date(2024, 1, i + 1)
        risk = dict(observed_days=10, profit_days=3, flat_days=2, loss_days=5,
                    profit_time_pct=30, flat_time_pct=20, loss_time_pct=50, longest_profit_days=3,
                    max_loss_amount=20, max_loss_pct=10, longest_loss_days=5, first_recovery_days=3 if recovering else None,
                    has_loss=True, current_loss_days=0 if recovering else 5)
        point = dict(date=end.isoformat(), buy_count=1, invested_amount=100, profit=gain, return_pct=gain,
                     max_drawdown_pct=12, account_metrics=risk, performance_summary=None)
        fixed = {**point, "profit": 10, "return_pct": 10, "invested_amount": 90, "buy_count": int(fixed_ok)}
        simulation = {"strategies": [dict(strategy=k, reason=None) for k in ("fixed", "alipay", "alipay_change", "danjuan")],
                      "curves": [dict(strategy="fixed", points=[fixed]), dict(strategy="alipay", points=[point])]}
        _record_group(buckets, SimpleNamespace(members=[(start, [(24, end)])]), simulation)
    summary = _summarize(24, "alipay", buckets[24]["alipay"])
    assert summary["sample_count"] == 3
    assert summary["paired"] == dict(sample_count=2, excluded_count=1, outperform_count=1, tie_count=0,
        underperform_count=1, outperform_rate_pct=50, median_return_gap_pp=0, median_net_contribution=10)
    assert summary["risk"]["first_recovered_count"] == 1
    assert summary["risk"]["first_unrecovered_count"] == 2
    assert summary["risk"]["unrecovered_rate_pct"] == pytest.approx(200/3)
    assert summary["risk"]["first_recovery_days"]["p50"] == 3
