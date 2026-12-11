from contextlib import nullcontext
from datetime import date, timedelta

import pytest

from strategy_studio.application.use_cases import dca_holding_review
from strategy_studio.domains.dca.holding_review import (
    ReviewHistory, ReviewHolding, _crossovers, _rankings, compare_holding_review,
    holding_review_curve, shift_month,
)


def history(*, opening=90, cost=100, orders=None, annual_growth=0.0):
    start = date(2022, 12, 30)
    return ReviewHistory(
        ReviewHolding("ETF", opening, cost, orders or {}),
        [(start + timedelta(days=i), 100 * (1 + annual_growth) ** (i / 365))
         for i in range(0, 500)],
    )


def test_waiting_cash_counts_and_fresh_deposits_cannot_manufacture_a_recovery():
    result = compare_holding_review([history(orders={12: 50, 31: 50})], horizon=12, fee_bps=0)
    assert result["sample_count"] > 0
    assert result["rankings"]["target"]["leaders"] == ["current", "monthly", "split"]
    for row in result["strategies"]:
        assert row["recovery"] == {"rate_pct": 0.0, "p50_days": None}
        assert row["target"] == {"rate_pct": 0.0, "p50_days": None}
        assert row["drawdown_p50_pct"] == 0
        assert row["xirr_p50_pct"] < 0


def test_annualization_uses_existing_cost_and_minimum_year():
    result = compare_holding_review([history(opening=110, annual_growth=0.10)], horizon=12, fee_bps=0)
    row = result["strategies"][0]
    assert row["recovery"] == {"rate_pct": 100.0, "p50_days": 0}
    assert row["target"] == {"rate_pct": 100.0, "p50_days": 365}
    assert row["xirr_p50_pct"] == pytest.approx(21, abs=0.04)


def test_portfolio_requires_common_full_windows():
    item = history()
    late = ReviewHistory(item.holding, item.closes[300:])
    result = compare_holding_review([item, late], horizon=12, fee_bps=0)
    assert result["sample_count"] == 0
    assert result["rankings"] == {}


def test_target_priority_counts_end_hits_while_recovery_priority_counts_days():
    rows = [
        {"strategy": "current", "recovery": {"rate_pct": 90, "p50_days": 100},
         "target": {"rate_pct": 95}, "target_end_rate_pct": 60, "xirr_p50_pct": 6, "drawdown_p50_pct": 15},
        {"strategy": "monthly", "recovery": {"rate_pct": 90, "p50_days": 70},
         "target": {"rate_pct": 90}, "target_end_rate_pct": 50, "xirr_p50_pct": 5, "drawdown_p50_pct": 16},
        {"strategy": "split", "recovery": {"rate_pct": 80, "p50_days": 60},
         "target": {"rate_pct": 80}, "target_end_rate_pct": 70, "xirr_p50_pct": 7, "drawdown_p50_pct": 14},
    ]
    assert _rankings(rows) == {
        "target": {"leaders": ["split"], "alternative": "split"},
        "recovery": {"leaders": ["monthly"], "alternative": "monthly"},
    }


def test_dca_portfolio_ignores_holding_without_orders_or_daily_prices(monkeypatch, tmp_path):
    item = history(orders={1: 100})
    snapshot = date(2024, 4, 22)
    positions = {
        "ETF": dca_holding_review.LedgerPosition(value=90, cost=100, orders={1: 100}, order_count=3),
        "HELD": dca_holding_review.LedgerPosition(value=100, cost=100),
    }
    monkeypatch.setattr(dca_holding_review, "_read_holdings", lambda _: (snapshot, positions, set(), []))
    monkeypatch.setattr(dca_holding_review, "_read_orders", lambda *_: (date(2024, 1, 1), date(2024, 4, 1)))
    monkeypatch.setattr(dca_holding_review, "read_only_session", nullcontext)
    monkeypatch.setattr(dca_holding_review, "_histories", lambda *_: ([item], {"HELD": "缺少本地日线"}))

    result = dca_holding_review.run_holding_review(tmp_path, horizon=12, fee_bps=0)

    assert result["portfolio"]["symbols"] == ["ETF"]
    assert result["portfolio"]["monthly_budget"] == 100
    assert result["portfolio"]["sample_count"] == result["rows"][0]["sample_count"] > 0
    assert result["rows"][1]["reason"] == "缺少本地日线"


def test_month_offsets_handle_leap_year_and_end_of_year():
    assert shift_month(date(2024, 2, 29), -3) == date(2023, 11, 1)
    assert shift_month(date(2024, 12, 31), 1) == date(2025, 1, 1)


def test_curve_replays_a_complete_summary_window_with_cash_and_opening_loss():
    item = history(orders={12: 50, 31: 50})
    summary = compare_holding_review([item], horizon=12, fee_bps=0)
    start = summary["window_starts"][0]
    curve = holding_review_curve([item], start, 12, 0, "monthly")

    assert curve["start_date"] == start
    assert curve["end_date"] == shift_month(start, 12)
    assert len(curve["points"]) == (curve["end_date"] - start).days + 1
    assert curve["points"][0]["current_pct"] == -5
    assert all(point["current_profit"] == point["alternative_profit"] == -10 for point in curve["points"])
    assert curve["crossovers"] == []
    assert curve["alternative_first_lead"] is None
    with pytest.raises(ValueError, match="完整行情"):
        holding_review_curve([item], date(2024, 1, 1), 12, 0, "monthly")


def test_crossover_dates_track_both_directions_across_ties():
    start = date(2026, 1, 1)
    events, first_alternative_lead = _crossovers([0, 0.01, 0, 2, 0, -1, 0, -0.01, 1], start)
    assert first_alternative_lead == date(2026, 1, 2)
    assert events == [
        {"date": date(2026, 1, 6), "leader": "current"},
        {"date": date(2026, 1, 9), "leader": "alternative"},
    ]
