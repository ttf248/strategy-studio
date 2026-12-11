from datetime import date, timedelta
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from strategy_studio.api.routes.dca import market_router as router

app=FastAPI(); app.include_router(router); client=TestClient(app)
BODY={"symbol":"510300.SS","start_date":"2026-01-07","end_date":"2026-01-16"}


def test_defaults_and_new_quantity_contract():
    with patch("strategy_studio.api.routes.dca.get_dca_comparison",return_value={"strategies":[]}) as query:
        assert client.post("/api/market-data/dca-comparison",json=BODY).status_code==200
    config=query.call_args.kwargs["settings"]
    assert config.investment_mode == "amount"
    assert config.base_amount is None
    assert config.base_quantity is None
    assert config.weekdays==(3,5)
    assert config.ma_window==250
    assert not hasattr(config,"funding_mode")


@pytest.mark.parametrize("override",[{"investment_mode":"invalid"},{"base_amount":0},{"base_amount":1.5},{"base_amount":True},{"funding_mode":"strategy_amount"},{"initial_capital":1000},
    {"contribution_amount":100},{"contribution_frequency":"execution"},{"contribution_weekdays":[3]},
    {"contribution_month_day":1},{"base_quantity":0},{"base_quantity":1.5},{"base_quantity":True},
    {"weekdays":[]},{"weekdays":[8]},{"ma_window":20},{"danjuan_mode":"other"},{"month_day":32},
    {"fee_rate_bps":-1},{"minimum_fee":-1},{"execution_mode":"real"},{"volume_participation_pct":0}])
def test_invalid_or_removed_configuration_rejected(override):
    assert client.post("/api/market-data/dca-comparison",json={**BODY,**override}).status_code==422


def prices():
    first=date(2026,1,7)
    return {"target":[(first-timedelta(days=1),100),(first,100),(first+timedelta(days=1),110)],
        "reference":[(first-timedelta(days=i),100) for i in range(1,251)],"currency":"CNY",
        "asset_type":"etf","corporate_actions":[],"volumes":{first:10000,first+timedelta(days=1):10000}}


@pytest.mark.parametrize("strategy",["fixed","alipay","alipay_change","danjuan"])
def test_details_and_summary_return_quantity_ledger(strategy):
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"),patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices",return_value=prices()):
        response=client.post("/api/market-data/dca-details",json={**BODY,"investment_mode":"quantity","strategy":strategy,"base_quantity":1000})
        summary=client.post("/api/market-data/dca-comparison",json={**BODY,"investment_mode":"quantity","base_quantity":1000}).json()
    assert response.status_code==200
    data=response.json(); tx=data["transactions"][0]
    assert tx["units"]==(900 if strategy=="alipay" else 1000)
    assert tx["contribution"]==tx["amount"]+tx["fee"]
    assert data["result"]["return_pct"]==pytest.approx(10)
    assert data["result"]==next(r for r in summary["strategies"] if r["strategy"]==strategy)
    extrema = data["result"]["performance_summary"]
    assert summary["curves"] == []
    assert extrema["highest_return"]["date"] == "2026-01-08"
    assert extrema["highest_return"]["return_pct"] == pytest.approx(10)
    assert extrema["highest_return"]["profit"] == pytest.approx(data["result"]["profit"])
    assert extrema["lowest_return"]["date"] == "2026-01-07"
    assert extrema["max_drawdown"] is None
    assert tx["budget_cash"] == 0 and "funding_reference" not in data
    assert data["quantity_reference"]["base_quantity"]==1000
    assert data["result"]["exit_analysis"]["first_profitable_exit"]["date"] == "2026-01-08"
    assert data["account_history"]["exit_windows"][0]["ongoing"] is True
    assert data["equity_curve"][-1]["exit_estimate"]["net_profit"] == pytest.approx(data["result"]["profit"])


@pytest.mark.parametrize("quantity",[99,101,1000001])
def test_market_invalid_quantity_rejected(quantity):
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"),patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices",return_value=prices()):
        assert client.post("/api/market-data/dca-comparison",json={**BODY,"investment_mode":"quantity","base_quantity":quantity}).status_code==400


def test_reversed_dates_rejected():
    assert client.post("/api/market-data/dca-comparison",json={**BODY,"start_date":"2027-01-01"}).status_code==400


def test_default_amount_response_includes_funded_budget_and_supplement_ledger():
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"), patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices", return_value=prices()):
        response = client.post("/api/market-data/dca-details", json={**BODY, "strategy": "alipay", "base_amount": 20000})
    assert response.status_code == 200
    data = response.json()
    assert data["parameters"]["investment_mode"] == "amount"
    row = data["transactions"][0]
    assert row["planned_amount"] == row["contribution"] == 18000
    assert row["base_contribution"] == 18000
    assert row["supplemental_contribution"] == 0
    assert row["budget_cash"] == 8000
    assert row["planned_units"] is None
    assert data["result"]["invested_amount"] == 18000


def test_ideal_api_returns_fractional_numeric_shares_and_zero_effective_fees():
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"), patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices", return_value={**prices(), "volumes": {}}):
        response = client.post("/api/market-data/dca-details", json={**BODY, "strategy": "fixed",
            "investment_mode": "ideal_amount", "base_amount": 1, "minimum_fee": 5, "slippage_bps": 30})
    assert response.status_code == 200
    data = response.json()
    assert data["transactions"][0]["units"] == .01
    assert data["parameters"]["investment_mode"] == "ideal_amount"
    assert data["parameters"]["minimum_fee"] == data["result"]["fees"] == 0
    assert data["result"]["budget_cash"] == 0


@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_mode_comparison_shares_money_base_preserves_real_fees_and_reads_snapshot_once(mode):
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"), patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices", return_value=prices()) as read:
        response = client.post("/api/market-data/dca-mode-comparison", json={**BODY, "investment_mode": mode,
            "base_amount": 20005, "base_quantity": 100, "minimum_fee": 5})
    assert response.status_code == 200
    assert read.call_count == 1
    data = response.json()
    actual, ideal, quantity = data["modes"]
    assert actual["parameters"]["base_amount"] == ideal["parameters"]["base_amount"] == 20005
    assert actual["parameters"]["minimum_fee"] == 5
    assert ideal["parameters"]["minimum_fee"] == 0
    assert quantity["parameters"]["base_quantity"] == 100
    assert data["quantity_anchor_amount"] == 10000
    for a, b, gap in zip(actual["strategies"], ideal["strategies"], data["execution_impacts"]):
        assert gap["profit_difference"] == pytest.approx(b["profit"] - a["profit"])


@pytest.mark.parametrize("amount", [None, 500])
def test_mode_comparison_calibrates_all_accounts_before_first_purchase(amount):
    market = prices()
    market["target"] = market["target"][1:]
    with patch("strategy_studio.application.use_cases.dca_prices.open_session"), patch(
        "strategy_studio.application.use_cases.dca_prices.load_dca_prices", return_value=market):
        response = client.post("/api/market-data/dca-mode-comparison", json={**BODY, "base_amount": amount})
    assert response.status_code == 200
    data = response.json()
    assert data["effective_start_date"] == "2026-01-08"
    assert all(row["strategies"][0]["buy_count"] == 0 for row in data["modes"])
