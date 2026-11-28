"""股数定投：逐笔手算、数量结转、成交约束与实际现金流。"""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
import pytest
from strategy_studio.domains.dca.engine import (
    DcaSettings, DcaOpeningPosition, calculate_dca_details, compare_dca,
    simulate_dca_position, simulate_buy, danjuan_quantity, round_buy_quantity,
)
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("CN", 100, 100, 1000000, "test", "")
DAYS = [date(2026, 1, d) for d in (6, 7, 8, 9, 14)]
ROWS = list(zip(DAYS, [100, 100, 50, 50, 40]))
REFERENCE = [(DAYS[0] - timedelta(days=i), 100) for i in range(600, -1, -1)]
SETTINGS = DcaSettings(DAYS[1], DAYS[-1], investment_mode="quantity", base_quantity=100)


def details(strategy="fixed", *, rows=ROWS, settings=SETTINGS, actions=(), rule=RULE, volumes=None):
    return calculate_dca_details(rows, REFERENCE, settings, strategy, order_rule=rule,
        corporate_actions=actions, trading_volumes=volumes)


def test_fixed_quantity_uses_variable_actual_cost_and_fees_do_not_reduce_shares():
    data = details(settings=replace(SETTINGS, minimum_fee=5))
    trades, result = data["transactions"], data["result"]
    assert [t["units"] for t in trades] == [100, 100, 100]
    assert [t["contribution"] for t in trades] == [10005, 5005, 4005]
    assert result["invested_amount"] == 19015
    assert result["final_value"] == 12000
    assert result["cash_balance"] == 0
    assert result["return_pct"] == pytest.approx((12000 / 19015 - 1) * 100)
    # 极短期间大幅亏损可能没有数值可表示的年化解，不伪造 0。
    assert result["xirr_pct"] is None and result["xirr_reason"]
    flat = details(rows=[(day, 100) for day in DAYS], settings=replace(SETTINGS, minimum_fee=5))
    r = flat["result"]
    terminal = sum(t["contribution"] * (1 + r["xirr_pct"] / 100) **
        ((DAYS[-1] - date.fromisoformat(t["trade_date"])).days / 365) for t in flat["transactions"])
    assert terminal == pytest.approx(r["final_value"], abs=.001)


def test_point_nine_multiplier_accumulates_fractional_lots_without_depositing_money():
    data = details("alipay")
    trades = data["transactions"]
    assert [t["planned_units"] for t in trades] == [90, 90, 90]
    assert [t["units"] for t in trades] == [0, 100, 100]
    assert [t["pending_units"] for t in trades] == [90, 80, 70]
    assert trades[0]["contribution"] == trades[0]["fee"] == 0
    assert trades[0]["reason_code"] == "quantity_remainder"
    assert data["result"]["planned_units"] == data["result"]["filled_units"] + data["result"]["pending_units"]


def test_cost_signal_increases_quantity_without_fixed_cash_clipping():
    data = details("alipay_change")
    trades = data["transactions"]
    assert [t["planned_units"] for t in trades] == [100, 200, 200]
    assert [t["units"] for t in trades] == [100, 200, 200]
    assert [t["contribution"] for t in trades] == [10000, 10000, 8000]
    assert data["result"]["invested_amount"] == 28000
    assert data["result"]["return_pct"] == pytest.approx((20000 / 28000 - 1) * 100)


def test_danjuan_fixed_anchor_subtracts_pending_plan_once():
    assert danjuan_quantity(D(100), 1, D(50), D(100), D(100), D(60), "buy_less") == 240
    assert danjuan_quantity(D(100), 0, D(100), D(100), D(200), D(0), "buy_less") == 0
    assert danjuan_quantity(D(100), 0, D(100), D(100), D(200), D(0), "fixed_minimum") == 100
    assert danjuan_quantity(D(100), 10, D(1), D(100), D(0), D(0), "buy_less") == 500
    data = details("danjuan")
    assert [t["units"] for t in data["transactions"]] == [100, 300, 200]
    assert data["quantity_reference"]["price"] == 100


@pytest.mark.parametrize("minimum,step,quantity,expected", [(100,100,"90",0),(100,100,"160",100),
    (200,1,"201.9",201),(100,1,"101.5",101),(1,1,"1.9",1)])
def test_market_minimum_and_step_are_distinct(minimum,step,quantity,expected):
    assert round_buy_quantity(D(quantity), BuyOrderRule("test", minimum,step,None,"", "")) == expected


@pytest.mark.parametrize("quantity", [0, 99, 101, 1000001])
def test_invalid_custom_quantity_is_unavailable(quantity):
    if quantity == 0:
        with pytest.raises(ValueError): replace(SETTINGS, base_quantity=quantity)
    else:
        assert details(settings=replace(SETTINGS, base_quantity=quantity))["result"]["status"] == "unavailable"


def test_no_prior_price_calibrates_without_first_day_trade_and_default_is_minimum():
    data = details(rows=ROWS[1:], settings=replace(SETTINGS, base_quantity=None))
    assert data["parameters"]["base_quantity"] == 100
    assert data["quantity_reference"]["calibration_only"]
    assert [t["trade_date"] for t in data["transactions"]] == ["2026-01-09", "2026-01-14"]


@pytest.mark.parametrize("case,code,quantity", [("no_volume","no_volume",0), ("cap","price_limit",0),
    ("partial","volume_limit",100), ("maximum","order_limit",200)])
def test_execution_limits_do_not_become_future_orders(case,code,quantity):
    rule=replace(RULE, maximum_quantity=200) if case == "maximum" else RULE
    config=replace(SETTINGS, execution_mode="bounded_close" if case == "cap" else "close", minimum_fee=5)
    trade=simulate_buy(300,D(110 if case == "cap" else 100),D(100),0 if case == "no_volume" else 150 if case == "partial" else 100000,rule,config)
    assert trade["reason_code"] == code
    assert trade["units"] == quantity
    assert trade["fee"] == (5 if quantity else 0)
    data=details("alipay", volumes={DAYS[1]:10000,DAYS[3]:0,DAYS[4]:10000})
    assert [t["pending_units"] for t in data["transactions"]] == [90,80,70]
    assert [t["units"] for t in data["transactions"]] == [0,0,100]
    assert data["result"]["unfilled_units"] == 100


def test_dividends_remain_cash_and_pause_preserves_pending_without_new_plan():
    data=details("alipay_change",actions=[(DAYS[3],"dividend",1)])
    trade=data["transactions"][1]
    assert trade["reason_code"] == "dividend_pause"
    assert trade["planned_units"] == trade["units"] == trade["contribution"] == 0
    assert data["result"]["cash_balance"] == 100
    fixed=details(actions=[(DAYS[3],"dividend",1)])
    assert fixed["transactions"][1]["contribution"] == 5000
    assert fixed["result"]["cash_balance"] == 100


def test_split_changes_actual_holdings_but_not_nominal_base_or_pending():
    data=details(rows=list(zip(DAYS,[100,100,50,50,40])),actions=[(DAYS[2],"split",2)])
    assert data["result"]["units"] == 400
    assert data["parameters"]["base_quantity"] == 100


@pytest.mark.parametrize("key", ["fixed","alipay","alipay_change","danjuan"])
def test_summary_details_ledger_and_future_prices_reconcile(key):
    data=details(key)
    totals=compare_dca(ROWS,REFERENCE,SETTINGS,order_rule=RULE,include_curves=True)
    assert next(x for x in totals["strategies"] if x["strategy"]==key) == data["result"]
    trades=data["transactions"];r=data["result"]
    assert sum(t["contribution"] for t in trades) == pytest.approx(r["invested_amount"])
    assert sum(t["units"] for t in trades)*40 + r["cash_balance"] == pytest.approx(r["final_value"])
    assert sum(p["daily_profit"] for p in data["equity_curve"]) == pytest.approx(r["profit"])
    assert details(key,rows=ROWS+[(date(2027,1,1),999999)])["result"] == r


def test_opening_position_keeps_old_profit_separate_from_future_contributions():
    opening=DcaOpeningPosition(DAYS[0],D(100),D(12000),D(100))
    out=simulate_dca_position(ROWS,REFERENCE,SETTINGS,opening=opening,order_rule=RULE,include_details=True)
    row=next(r for r in out["strategies"] if r["strategy"]=="fixed")
    assert row["units"] == 400
    assert row["additional_contributions"] == 19000
    assert row["invested_amount"] == 29000
    assert row["profit"] == -13000
    assert row["total_profit"] == -15000
