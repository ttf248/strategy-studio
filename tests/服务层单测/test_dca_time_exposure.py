from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import sin
from types import SimpleNamespace

import pytest

from strategy_studio.domains.dca.metrics import AccountMetrics
from strategy_studio.domains.dca.rolling import _record_group, _summarize
from strategy_studio.domains.dca.engine import DcaSettings, compare_dca, calculate_dca_details
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule


def observe(metrics, day, profit, invested=100):
    metrics.observe(date.fromisoformat(day), Decimal(invested), Decimal(invested) + Decimal(str(profit)))


def test_natural_days_capture_bear_market_rebounds_weekends_and_repeated_losses():
    metrics = AccountMetrics(keep_details=True)
    observe(metrics, "2024-02-27", 0, invested=0)  # 尚未注资，不混入分母。
    observe(metrics, "2024-02-28", 0)
    observe(metrics, "2024-02-29", -20)
    observe(metrics, "2024-03-01", 10)  # 周末保持盈利。
    observe(metrics, "2024-03-04", -10)
    observe(metrics, "2024-03-05", -5)
    before = metrics.time_days.copy()
    result = metrics.snapshot(date(2024, 3, 5))
    assert result == metrics.snapshot(date(2024, 3, 5))
    assert metrics.time_days == before
    assert result["observed_days"] == 7
    assert (result["profit_days"], result["flat_days"], result["loss_days"]) == (3, 1, 3)
    assert result["profit_time_pct"] == pytest.approx(300 / 7)
    assert result["loss_time_pct"] == pytest.approx(300 / 7)
    assert result["longest_profit_days"] == 3
    assert result["longest_loss_days"] == 2
    assert sum(result[f"{state}_time_pct"] for state in ("profit", "flat", "loss")) == pytest.approx(100)


@pytest.mark.parametrize("profit,state", [(1, "profit"), (-1, "loss"), (0, "flat"),
    (0.0049, "flat"), (-0.0049, "flat"), (0.005, "profit"), (-0.005, "loss")])
def test_single_funded_day_and_cent_rounding(profit, state):
    metrics = AccountMetrics(keep_details=False)
    observe(metrics, "2024-01-01", profit)
    result = metrics.snapshot(date(2024, 1, 1))
    assert result["observed_days"] == result[f"{state}_days"] == 1
    assert result[f"{state}_time_pct"] == 100
    assert sum(result[f"{key}_days"] for key in ("profit", "flat", "loss")) == 1


def test_no_funding_has_no_time_ratio_and_snapshot_does_not_count_waiting():
    metrics = AccountMetrics(keep_details=False)
    observe(metrics, "2024-01-01", 0, invested=0)
    result = metrics.snapshot(date(2024, 1, 10))
    assert result["observed_days"] == 0
    for state in ("profit", "flat", "loss"):
        assert result[f"{state}_days"] == 0
        assert result[f"{state}_time_pct"] is None


def test_rolling_exposure_averages_window_ratios_equally_and_excludes_unavailable():
    buckets = {}
    end = date(2024, 3, 5)
    for i, (profit_days, flat_days, loss_days) in enumerate(((10, 0, 0), (0, 0, 30), (0, 0, 0))):
        total = profit_days + flat_days + loss_days
        risk = dict(observed_days=total, profit_days=profit_days, flat_days=flat_days, loss_days=loss_days,
            profit_time_pct=profit_days / total * 100 if total else None,
            flat_time_pct=0 if total else None, loss_time_pct=loss_days / total * 100 if total else None,
            max_loss_amount=30, max_loss_pct=30, longest_loss_days=loss_days, longest_profit_days=profit_days,
            first_recovery_days=None, has_loss=bool(loss_days), current_loss_days=loss_days)
        point = dict(date=end.isoformat(), buy_count=bool(total), invested_amount=100 if total else 0,
            profit=10, return_pct=10, max_drawdown_pct=30, account_metrics=risk, performance_summary=None)
        simulation = {"strategies": [dict(strategy=key, reason=None) for key in ("fixed", "alipay", "alipay_change", "danjuan")],
            "curves": [dict(strategy="fixed", points=[point])]}
        _record_group(buckets, SimpleNamespace(members=[(date(2022, 1, i + 1), [(24, end)])]), simulation)
    summary = _summarize(24, "fixed", buckets[24]["fixed"])
    assert summary["sample_count"] == 2
    assert summary["unavailable_count"] == 1
    exposure = summary["time_exposure"]
    assert exposure["observed_days"]["mean"] == 20
    assert exposure["profit_time_pct"]["mean"] == exposure["loss_time_pct"]["mean"] == 50
    assert exposure["loss_days"] == dict(mean=15, p50=15, p90=27, maximum=30)
    assert summary["risk"]["longest_profit_days"]["maximum"] == 10
    empty = _summarize(24, "alipay", buckets[24]["alipay"])
    assert all(value is None for metric in empty["time_exposure"].values() for value in metric.values())


@pytest.fixture(scope="module")
def interval_market():
    start = date(2015, 3, 9)
    days = [start + timedelta(days=i) for i in range(-750, 3700) if (start + timedelta(days=i)).weekday() < 5]
    target = [(day, round(50 + sin(i * .05) * 15 + i * .002, 4)) for i, day in enumerate(days)]
    return target, {day: 100000 for day in days}


@pytest.mark.parametrize("duration", [1, 47, 183, 365, 731, 1096, 1827, 3653])
@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_arbitrary_intervals_all_algorithms_match_independent_daily_time_integral(interval_market, duration, mode):
    target, volumes = interval_market
    start = date(2015, 3, 9)
    settings = DcaSettings(start, start + timedelta(days=duration - 1), investment_mode=mode,
        base_amount=200, base_quantity=10, weekdays=(1, 3, 5), fee_rate_bps=3, minimum_fee=.5)
    rule = BuyOrderRule("US", 1, 1, None, "test", "")
    summary = compare_dca(target, target, settings, order_rule=rule, trading_volumes=volumes)
    for row in summary["strategies"]:
        details = calculate_dca_details(target, target, settings, row["strategy"], order_rule=rule, trading_volumes=volumes)
        counts = dict.fromkeys(("profit", "flat", "loss"), 0)
        daily = details["equity_curve"]
        for index, point in enumerate(daily):
            if not point["invested_amount"]:
                continue
            day = date.fromisoformat(point["date"])
            next_day = date.fromisoformat(daily[index + 1]["date"]) if index + 1 < len(daily) else day + timedelta(days=1)
            profit = Decimal(str(point["profit"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            counts["profit" if profit > 0 else "loss" if profit < 0 else "flat"] += (next_day - day).days
        metrics = row["account_metrics"]
        assert metrics == details["result"]["account_metrics"]
        assert metrics["observed_days"] == sum(counts.values())
        for state, days in counts.items():
            assert metrics[f"{state}_days"] == days, (mode, duration, row["strategy"], state)
            assert metrics[f"{state}_time_pct"] == pytest.approx(days / sum(counts.values()) * 100)
