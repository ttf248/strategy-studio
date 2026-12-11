import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from strategy_studio.api.routes.dca import router
from strategy_studio.application.use_cases import dca_pools as service


def row(index, value, *, currency="USD", status="succeeded"):
    return {"symbol": f"S{index:03d}", "name": f"标的 {index}", "status": status,
            "currency": currency, "return_pct": value, "max_drawdown": index + 1,
            "win_rate_pct": value, "median_return_pct": value / 2 if value is not None else None,
            "drawdown_p90": -index, "recovery_p50_days": index * 10}


@pytest.mark.parametrize(("values", "median", "p25", "p75"), [
    ([-8, 0, 8, 16], 4, -2, 10),
    ([-8, 0, 8, 16, 32], 8, 0, 16),
])
def test_history_percentiles_and_currency(values, median, p25, p75):
    rows = [row(i, value, currency="HKD" if i == 0 else "USD") for i, value in enumerate(values)]
    rows += [row(10, None), row(11, 100, status="failed")]
    summary = service.summarize_pool_rows(rows, "history")
    assert summary["valid_count"] == len(values)
    assert summary["currency_count"] == 2
    assert summary["median_return_pct"] == median
    assert summary["p25_return_pct"] == p25
    assert summary["p75_return_pct"] == p75
    assert summary["median_max_drawdown_pct"] == (len(values) + 1) / 2
    assert summary["positive_return_count"] == sum(value > 0 for value in values)
    assert summary["positive_return_ratio_pct"] == round(100 * sum(value > 0 for value in values) / len(values), 4)
    assert summary["median_win_rate_pct"] is None


def test_rolling_summary_counts_threshold_and_deduplicates_rankings():
    summary = service.summarize_pool_rows([row(index, value) for index, value in enumerate([5, 20, 70, 79, 80, 90, 95, 100])], "rolling")
    assert summary["median_win_rate_pct"] == 79.5
    assert summary["high_win_count"] == 4
    assert summary["high_win_ratio_pct"] == 50
    assert summary["median_recovery_days"] == 35
    assert summary["median_return_pct"] is None
    assert [item["primary_value"] for item in summary["bottom_performers"]] == [5, 20, 70]
    assert {item["symbol"] for item in summary["top_performers"]}.isdisjoint(
        item["symbol"] for item in summary["bottom_performers"]
    )


def test_scatter_sampling_retains_range_and_empty_inputs_are_safe():
    summary = service.summarize_pool_rows([row(index, index - 80) for index in range(160)], "history")
    assert len(summary["scatter_points"]) == 120
    assert summary["scatter_points"][0]["y"] == 79
    assert summary["scatter_points"][-1]["y"] == -80
    assert len({item["symbol"] for item in summary["scatter_points"]}) == 120
    for mode in ("history", "rolling"):
        empty = service.summarize_pool_rows([], mode)
        assert empty["valid_count"] == empty["currency_count"] == 0
        assert empty["positive_return_ratio_pct"] is None
        assert empty["high_win_ratio_pct"] is None
        assert empty["scatter_points"] == []


def test_results_endpoint_aggregates_filtered_rows_before_pagination(monkeypatch):
    rows = [row(1, 10), row(2, 20), row(3, 30), row(4, 40, currency="HKD")]
    monkeypatch.setattr(service.repo, "get_job", lambda _job_id: {"mode": "history"})
    monkeypatch.setattr(service.repo, "read_items", lambda _job_id: rows)
    monkeypatch.setattr(service, "project_item", lambda item, *_args: item)
    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).get("/api/dca-pools/jobs/demo/results", params={"currency": "USD", "page_size": 1, "page": 2})
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    assert data["items"][0]["symbol"] == "S002"
    assert data["currencies"] == ["HKD", "USD"]
    assert data["counts"]["succeeded"] == 4
    assert data["summary"]["valid_count"] == 3
    assert data["summary"]["median_return_pct"] == 20
    assert data["summary"]["currency_count"] == 1
