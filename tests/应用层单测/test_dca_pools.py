from strategy_studio.application.tasks import dca_pool_worker as worker
from contextlib import contextmanager
from datetime import date, timedelta
from time import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from strategy_studio.api.routes.dca import router, PoolRequest
from strategy_studio.application.use_cases import dca_pools as service
from strategy_studio.application.use_cases.smart_dca import get_dca_comparison
from strategy_studio.persistence.repositories import dca_pools as repo
from strategy_studio.persistence.dca_pool_models import DcaPoolJob as Job, DcaPoolItem as Item


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Job.__table__.create(engine)
    Item.__table__.create(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    @contextmanager
    def session():
        with factory.begin() as s:
            yield s
    monkeypatch.setattr(repo, "managed_session", session)
    yield session
    engine.dispose()


def pool(symbols=("AAA", "BBB")):
    return {"pool_key": "test", "name": "测试池", "members": [{"symbol": s, "name": s + "公司"} for s in symbols]}


def parameters():
    return PoolRequest(pool_key="test", mode="history", start_date="2024-01-01", end_date="2024-02-01").model_dump(
        mode="json", exclude={"pool_key", "mode"})


def create(mode="history"):
    params = parameters()
    if mode == "rolling":
        params.pop("start_date")
        params.pop("end_date")
    return repo.create_job(pool(), mode, params)


@pytest.mark.parametrize("mode", ["history", "rolling"])
@pytest.mark.parametrize("status", ["succeeded", "partial", "cancelled"])
def test_delete_terminal_job_removes_results_and_snapshots_only_for_that_job(db, mode, status):
    job = create(mode)
    other = create("rolling" if mode == "history" else "history")
    with db() as s:
        s.get(Job, job).status = status
        for item in s.scalars(select(Item)):
            item.result = {"currency": "USD", "profit": 123}
            item.snapshot = {"target": [["2024-01-01", 10]], "rule": {"minimum_quantity": 1}}
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.delete(f"/api/dca-pools/jobs/{job}")
    assert response.status_code == 200
    assert response.json() == {"id": job, "deleted": True, "deleted_items": 2}
    with db() as s:
        assert s.get(Job, job) is None
        assert list(s.scalars(select(Item).where(Item.job_id == job))) == []
        remaining = list(s.scalars(select(Item).where(Item.job_id == other)))
        assert len(remaining) == 2
        assert all(item.result["profit"] == 123 and item.snapshot["target"] for item in remaining)
    assert all(row["id"] != job for row in repo.list_jobs(mode))
    assert repo.get_job(other)["total"] == 2
    for suffix in ("", "/results", "/items/AAA"):
        assert client.get(f"/api/dca-pools/jobs/{job}{suffix}").status_code == 404
    assert client.delete(f"/api/dca-pools/jobs/{job}").status_code == 404
    # 终态刚写入就被删除，旧 worker 的收尾和迟到写入必须安全退出。
    assert not repo.heartbeat(job, "old")
    assert repo.next_item(job, "old") is None
    assert not repo.save_item(job, "old", 1, status="succeeded", result={"profit": 999})
    repo.stop_job(job, "old")
    with db() as s:
        assert s.get(Job, job) is None


@pytest.mark.parametrize("status", ["queued", "running", "cancelling"])
def test_delete_active_job_returns_conflict_without_modifying_data(db, status):
    job = create()
    with db() as s:
        s.get(Job, job).status = status
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    before = repo.get_job(job)
    response = client.delete(f"/api/dca-pools/jobs/{job}")
    assert response.status_code == 409
    assert "先取消" in response.json()["detail"]
    assert repo.get_job(job) == before
    assert len(repo.read_items(job)) == 2
    assert client.delete("/api/dca-pools/jobs/missing").status_code == 404


def test_delete_failure_rolls_back_both_job_and_items(db):
    job = create()
    with db() as s:
        s.get(Job, job).status = "partial"
        for item in s.scalars(select(Item).where(Item.job_id == job)):
            item.result = {"profit": 123}
            item.snapshot = {"target": [["2024-01-01", 10]]}
        engine = s.get_bind()
    def fail_parent_delete(conn, cursor, statement, parameters, context, executemany):
        if statement.lower().startswith("delete from dca_pool_jobs"):
            raise RuntimeError("模拟删除事务失败")
    event.listen(engine, "before_cursor_execute", fail_parent_delete)
    try:
        with pytest.raises(RuntimeError, match="模拟删除事务失败"):
            repo.delete_job(job)
    finally:
        event.remove(engine, "before_cursor_execute", fail_parent_delete)
    assert repo.get_job(job)["status"] == "partial"
    with db() as s:
        items = list(s.scalars(select(Item).where(Item.job_id == job)))
        assert len(items) == 2
        assert all(item.result["profit"] == 123 and item.snapshot["target"] for item in items)


def test_job_retried_after_confirmation_open_cannot_be_deleted(db):
    job = create()
    with db() as s:
        s.get(Job, job).status = "partial"
        for item in s.scalars(select(Item).where(Item.job_id == job)):
            item.status = "failed"
    repo.retry_job(job)
    with pytest.raises(repo.JobActiveError):
        repo.delete_job(job)
    assert repo.get_job(job)["status"] == "queued"
    assert repo.get_job(job)["counts"] == {"pending": 2}


def test_claim_fences_stale_worker_and_recovers_only_unfinished(db):
    job = create()
    assert repo.claim("old") == job
    first = repo.next_item(job, "old")
    repo.save_item(job, "old", first["id"], status="succeeded", progress=100, result={"currency": "USD"})
    second = repo.next_item(job, "old")
    assert repo.claim("other") is None
    with db() as s:
        s.get(Job, job).lease_until = time() - 1
    assert repo.claim("new") == job
    assert not repo.save_item(job, "old", second["id"], status="failed")
    assert not repo.heartbeat(job, "old")
    assert repo.next_item(job, "new")["id"] == second["id"]
    assert repo.get_job(job)["completed"] == 1


def test_cancel_and_retry_preserve_completed_members(db):
    job = create()
    repo.claim("owner")
    first = repo.next_item(job, "owner")
    repo.save_item(job, "owner", first["id"], status="failed", reason="读取失败", progress=100)
    repo.cancel_job(job)
    assert not repo.heartbeat(job, "owner")
    assert repo.next_item(job, "owner") is None
    repo.stop_job(job, "owner")
    assert repo.get_job(job)["status"] == "cancelled"
    repo.retry_job(job)
    assert repo.get_job(job)["status"] == "queued"
    assert len(repo.read_items(job)) == 2
    repo.claim("retry")
    assert repo.next_item(job, "retry")["id"] == first["id"]
    repo.save_item(job, "retry", first["id"], status="succeeded", progress=100)
    assert repo.next_item(job, "retry") is None
    assert repo.get_job(job)["counts"]["cancelled"] == 1


def test_worker_continues_after_single_failure_and_retry_does_not_recompute_success(db, monkeypatch):
    job = create()
    called = []
    def calculate(symbol, params):
        called.append(symbol)
        if symbol == "AAA":
            raise ValueError("临时读取失败")
        return {"strategies": [{"status": "ok"}], "currency": "USD"}, {}
    monkeypatch.setattr(worker, "history_calculation", calculate)
    repo.claim("worker")
    worker.PoolWorker().run(job, "worker")
    assert called == ["AAA", "BBB"]
    assert repo.get_job(job)["status"] == "partial"
    repo.retry_job(job)
    called.clear()
    repo.claim("retry")
    worker.PoolWorker().run(job, "retry")
    assert called == ["AAA"]


def test_history_matches_kline_and_details_use_saved_prices(db, monkeypatch):
    start = date(2024, 1, 1)
    prices = {"target": [(start + timedelta(days=i), 10 + i / 10) for i in range(32)],
              "reference": [], "volumes": {}, "corporate_actions": [], "asset_type": "equity", "currency": "USD"}
    monkeypatch.setattr(service, "load_research_prices", lambda *args: ("AAA", prices))
    monkeypatch.setattr("strategy_studio.application.use_cases.smart_dca.load_research_prices", lambda *args: ("AAA", prices))
    result, snapshot = service.history_calculation("AAA", parameters())
    expected = get_dca_comparison(symbol="AAA", settings=service.history_settings(parameters()))
    assert result["strategies"] == expected["strategies"]
    job = create()
    repo.claim("owner")
    item = repo.next_item(job, "owner")
    repo.save_item(job, "owner", item["id"], result=result, snapshot=snapshot, status="succeeded", progress=100)
    prices["target"] = []
    details = service.detail(job, "AAA", "fixed")
    summary = next(r for r in result["strategies"] if r["strategy"] == "fixed")
    assert details["result"]["profit"] == summary["profit"]
    assert details["result"]["invested_amount"] == summary["invested_amount"]
    assert details["equity_curve"]
    row = service.results(job)["items"][0]
    assert row["highest_return_point"] == summary["performance_summary"]["highest_return"]
    assert row["lowest_return_point"] == summary["performance_summary"]["lowest_return"]
    assert row["xirr_pct"] == summary["xirr_pct"]
    assert row["supplemental_contributions"] == summary["supplemental_contributions"]
    assert row["time_breakdown"] == {key: summary["account_metrics"][key] for key in service.TIME_FIELDS}
    for strategy in ("fixed", "danjuan", "alipay_change"):
        saved = next(r for r in expected["strategies"] if r["strategy"] == strategy)
        projected = service.results(job, strategy=strategy)["items"][0]
        for key in service.HISTORY_RESULT_FIELDS:
            assert projected[key] == saved.get(key), (strategy, key)
        for key in service.HISTORY_ACCOUNT_FIELDS:
            assert projected[key] == (saved.get("account_metrics") or {}).get(key), (strategy, key)
        assert projected["max_drawdown"] == saved["max_drawdown_pct"]
        assert projected["return_retreat_pp"] == max(0, saved["performance_summary"]["highest_return"]["return_pct"] - saved["return_pct"])


def test_full_result_sort_before_pagination_and_currency_filter(db):
    job = create()
    repo.claim("owner")
    for value, currency in [(1, "USD"), (10, "HKD")]:
        item = repo.next_item(job, "owner")
        repo.save_item(job, "owner", item["id"], status="succeeded", progress=100,
            result={"currency": currency, "strategies": [{"strategy": "fixed", "status": "ok", "return_pct": value, "profit": value}]})
    repo.next_item(job, "owner")
    assert service.results(job, page_size=1)["items"][0]["symbol"] == "BBB"
    assert service.results(job, page_size=1, page=2)["items"][0]["symbol"] == "AAA"
    assert service.results(job, sort="profit")["items"][0]["symbol"] == "BBB"
    assert service.results(job, sort="profit", currency="USD")["total"] == 1
    assert service.results(job, query="BBB公司")["total"] == 1
    assert service.results(job, strategy="alipay")["counts"]["insufficient"] == 2


def test_rolling_preserves_kline_result_and_missing_duration_is_not_shortened(db, monkeypatch):
    job = create("rolling")
    rolling = {"currency": "USD", "duration_rows": [{"months": 24, "strategies": [
        {"strategy": "fixed", "sample_count": 50, "win_rate_pct": 60, "median_return_pct": 12}]}]}
    monkeypatch.setattr(service.dca_rolling, "get_dca_rolling_context", lambda **kwargs: {"status": "ready", "result": rolling})
    repo.claim("owner")
    worker.PoolWorker().run(job, "owner")
    assert service.results(job, months=24)["items"][0]["win_rate_pct"] == 60
    assert service.results(job, months=36)["counts"]["insufficient"] == 2
    assert service.detail(job, "AAA", "fixed") == rolling


def test_api_contract_validation_snapshot_and_404(db, monkeypatch):
    members = pool()
    monkeypatch.setattr(service, "fetch_symbol_pool_detail", lambda key: members)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post("/api/dca-pools/jobs", json={"pool_key": "test", "mode": "history", **parameters()})
    assert response.status_code == 201
    job = response.json()["id"]
    members["members"].append({"symbol": "CCC"})
    assert client.get(f"/api/dca-pools/jobs/{job}").json()["total"] == 2
    assert client.get("/api/dca-pools/jobs/missing").status_code == 404
    assert client.get(f"/api/dca-pools/jobs/{job}/results?sort=unknown").status_code == 400
    for patch in ({"base_amount": None}, {"base_amount": 0}, {"start_date": "2025-01-01"}, {"investment_mode": "invalid"}, {"reference_symbol": "  "}):
        assert client.post("/api/dca-pools/jobs", json={"pool_key": "test", "mode": "history", **parameters(), **patch}).status_code == 422
    assert client.post("/api/dca-pools/jobs", json={"pool_key": "test", "mode": "rolling", "start_date": "2024-01-01"}).status_code == 422
    assert client.post("/api/dca-pools/jobs", json={"pool_key": "test", "mode": "history", **parameters(), "investment_mode": "ideal_amount", "reinvest_dividends": True, "take_profit_mode": "target_return", "opening_amount": 10000, "opening_return_pct": -20}).status_code == 201
    assert client.post("/api/dca-pools/jobs", json={"pool_key": "test", "mode": "rolling", "base_amount": 1000, "start_step": "weekly"}).status_code == 201


def test_running_rolling_cancel_closes_engine_and_never_starts_next_stock(db, monkeypatch):
    from threading import Event, Thread
    entered, closed = Event(), Event()
    calls = []
    class Stream:
        def __iter__(self):
            entered.set()
            assert closed.wait(8)
            return
            yield  # generator protocol
        def close(self):
            closed.set()
    def context(**kwargs):
        calls.append(kwargs["symbol"])
        return {"status": "ready", "fingerprint": "snapshot"}
    monkeypatch.setattr(service.dca_rolling, "get_dca_rolling_context", context)
    monkeypatch.setattr(service.dca_rolling, "stream_dca_rolling", lambda **kwargs: Stream())
    job = create("rolling")
    repo.claim("owner")
    thread = Thread(target=worker.PoolWorker().run, args=(job, "owner"))
    thread.start()
    try:
        assert entered.wait(4)
        repo.cancel_job(job)
        assert closed.wait(5)
        thread.join(5)
        assert not thread.is_alive()
        assert repo.get_job(job)["status"] == "cancelled"
        assert calls == ["AAA"]
        assert repo.get_job(job)["counts"]["cancelled"] == 2
    finally:
        closed.set()
        thread.join(5)


def test_recovered_cancellation_does_not_execute_pending_stocks(db):
    job = create()
    repo.claim("dead")
    repo.next_item(job, "dead")
    repo.cancel_job(job)
    with db() as s:
        s.get(Job, job).lease_until = time() - 1
    assert repo.claim("recovery") is None
    assert repo.get_job(job)["status"] == "cancelled"
    assert repo.get_job(job)["counts"]["cancelled"] == 2


def test_background_rolling_wait_can_be_cancelled_without_releasing_another_owner(monkeypatch):
    from threading import BoundedSemaphore, Event, Thread
    slot = BoundedSemaphore(1)
    slot.acquire()
    monkeypatch.setattr(service.dca_rolling, "_SLOT", slot)
    monkeypatch.setattr(service.dca_rolling, "_prepare", lambda *args: (
        {"fingerprint": "test-wait"}, {"status": "ready", "auto_allowed": True}, {}, None, None, None))
    events = service.dca_rolling.stream_dca_rolling(symbol="AAA", fingerprint="test-wait", wait_for_slot=True)
    entered = Event()
    def consume():
        entered.set()
        assert list(events) == []
    thread = Thread(target=consume)
    thread.start()
    assert entered.wait(2)
    events.close()
    thread.join(2)
    assert not thread.is_alive()
    assert not slot.acquire(blocking=False)
    slot.release()


@pytest.mark.parametrize("sort", ["supplemental_contributions", "xirr_pct", "profit_time_pct"])
def test_flat_metrics_sort_full_pool_before_paging(db, sort):
    job = create()
    repo.claim("owner")
    for value in [0, 12]:
        item = repo.next_item(job, "owner")
        repo.save_item(job, "owner", item["id"], status="succeeded", result={"currency": "CNY", "strategies": [
            {"strategy": "fixed", "status": "ok", "supplemental_contributions": value, "xirr_pct": value,
             "account_metrics": {"profit_time_pct": value}}]})
    assert service.results(job, sort=sort, page_size=1)["items"][0]["symbol"] == "BBB"
    assert service.results(job, sort=sort, currency="CNY", page_size=1)["items"][0]["symbol"] == "BBB"
    assert service.results(job, sort=sort, currency="CNY", descending=False, page_size=1)["items"][0][sort] == 0


@pytest.mark.parametrize("field", ["invested_amount", "supplemental_contributions", "final_value", "profit"])
def test_amount_sort_all_currencies_nulls_ties_and_multiple_pages(db, field):
    values = [*range(-12, 13), 0, None, None]
    symbols = [f"S{i:02}" for i in range(len(values))]
    job = repo.create_job(pool(symbols), "history", parameters())
    with db() as session:
        for index, item in enumerate(session.scalars(select(Item).where(Item.job_id == job).order_by(Item.symbol))):
            item.status = "succeeded"
            item.result = {"currency": "USD" if index % 2 else "HKD", "strategies": [
                {"strategy": "fixed", "status": "ok", field: values[index]}]}
    expected = {
        True: [*range(24, 12, -1), 12, 25, *range(11, -1, -1), 26, 27],
        False: [*range(13), 25, *range(13, 25), 26, 27],
    }
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    for descending, indices in expected.items():
        rows = []
        for page in (1, 2):
            response = client.get(f"/api/dca-pools/jobs/{job}/results", params={
                "sort": field, "descending": descending, "page": page, "page_size": 20})
            assert response.status_code == 200
            assert response.json()["total"] == 28
            rows.extend(response.json()["items"])
        assert [row["symbol"] for row in rows] == [symbols[i] for i in indices]
        assert rows[-1][field] is None and rows[-2][field] is None
        filtered = service.results(job, sort=field, currency="USD", descending=descending)
        assert [row["symbol"] for row in filtered["items"]] == [symbols[i] for i in indices if i % 2]


@pytest.mark.parametrize("mode", ["history", "rolling"])
def test_period_sort_keeps_missing_dates_last_in_both_directions(db, mode):
    symbols = ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF")
    dates = ("2024-01-01", "2023-06-01", None, "2024-01-01", "", "2025-01-01")
    params = parameters()
    if mode == "rolling":
        params.pop("start_date")
        params.pop("end_date")
    job = repo.create_job(pool(symbols), mode, params)
    with db() as session:
        for item, start in zip(session.scalars(select(Item).where(Item.job_id == job).order_by(Item.symbol)), dates):
            item.status = "succeeded"
            item.result = {"currency": "USD", "data_start_date": start,
                "strategies": [{"strategy": "fixed", "status": "ok"}],
                "duration_rows": [{"months": 24, "strategies": [{"strategy": "fixed", "sample_count": 10}]}]}
    for descending, expected in [(False, ["BBB", "AAA", "DDD", "FFF", "CCC", "EEE"]),
                                 (True, ["FFF", "AAA", "DDD", "BBB", "CCC", "EEE"])]:
        rows = [row for page in (1, 2, 3) for row in service.results(
            job, sort="data_start_date", descending=descending, page=page, page_size=2)["items"]]
        assert [row["symbol"] for row in rows] == expected


def test_status_sort_uses_displayed_strategy_status_and_stable_symbol_order(db):
    states = dict(zip(("AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG"),
                      ("failed", "running", "succeeded", "pending", "insufficient", "cancelled", "succeeded")))
    job = repo.create_job(pool(states), "history", parameters())
    with db() as session:
        for item in session.scalars(select(Item).where(Item.job_id == job)):
            item.status = states[item.symbol]
            item.result = {"currency": "USD", "strategies": [
                {"strategy": "alipay" if item.symbol == "GGG" else "fixed", "status": "ok"}]}
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    for descending, expected in [(False, ["DDD", "BBB", "CCC", "EEE", "GGG", "AAA", "FFF"]),
                                 (True, ["FFF", "AAA", "EEE", "GGG", "CCC", "BBB", "DDD"])]:
        response = client.get(f"/api/dca-pools/jobs/{job}/results", params={"sort": "status", "descending": descending})
        assert response.status_code == 200
        assert [row["symbol"] for row in response.json()["items"]] == expected
    assert [row["symbol"] for row in service.results(job, sort="status", status="insufficient")["items"]] == ["EEE", "GGG"]


def test_flat_projection_is_snapshot_free_and_missing_values_are_not_zero(db, monkeypatch):
    from sqlalchemy import event
    job = create()
    repo.claim("owner")
    item = repo.next_item(job, "owner")
    repo.save_item(job, "owner", item["id"], status="succeeded", snapshot={"private_prices": [1, 2, 3]},
        result={"currency": "USD", "strategies": [{"strategy": "fixed", "status": "ok", "return_pct": 5,
            "performance_summary": {"highest_return": {"date": "2024-01-15", "return_pct": 10, "profit": 3, "invested_amount": 30},
                                    "highest_profit": {"date": "2024-01-20", "profit": 99, "return_pct": 6}}}],
                "curves": ["must not return"]})
    monkeypatch.setattr(service, "load_research_prices", lambda *args: pytest.fail("列表不可重新读取行情"))
    with db() as session:
        engine = session.get_bind()
    statements = []
    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", capture)
    try:
        app = FastAPI()
        app.include_router(router)
        response = TestClient(app).get(f"/api/dca-pools/jobs/{job}/results")
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert response.status_code == 200
    rows = response.json()["items"]
    row = next(r for r in rows if r["symbol"] == "AAA")
    assert row["highest_return_point"]["profit"] == 3
    assert row["highest_return_point"]["date"] == "2024-01-15"
    assert row["lowest_return_point"] is None
    assert row["time_breakdown"] is None and row["xirr_pct"] is None
    assert row["supplemental_contributions"] is None
    assert row["cash_balance"] is None and row["average_cost"] is None
    assert row["has_loss"] is None and row["first_recovery_days"] is None
    assert row["return_retreat_pp"] == 5
    assert all(not ({"snapshot", "curves", "transactions", "result"} & r.keys()) for r in rows)
    assert not any("snapshot" in sql.lower() for sql in statements)
    assert len(statements) <= 5
    assert sum("dca_pool_items.result" in sql for sql in statements) == 1


def test_rolling_flat_counts_and_thresholds_use_selected_strategy(db):
    job = create("rolling")
    repo.claim("owner")
    item = repo.next_item(job, "owner")
    repo.save_item(job, "owner", item["id"], status="succeeded", result={"currency": "USD",
        "duration_rows": [{"months": 24, "strategies": [
            {"strategy": "fixed", "sample_count": 10, "win_count": 7, "flat_count": 1, "loss_count": 2, "win_rate_pct": 70},
            {"strategy": "alipay", "sample_count": 10, "win_count": 8, "flat_count": 0, "loss_count": 2, "win_rate_pct": 80}]}],
        "strategies": [{"strategy": "fixed", "first_90_months": 30, "first_all_win_months": 40, "sustained_all_win_months": 50},
                       {"strategy": "alipay", "first_90_months": 25, "first_all_win_months": 35, "sustained_all_win_months": None}]})
    row = service.results(job, strategy="alipay")["items"][0]
    assert (row["win_count"], row["flat_count"], row["loss_count"]) == (8, 0, 2)
    assert row["first_90_months"] == 25 and row["sustained_all_win_months"] is None
    assert service.results(job, strategy="alipay", months=36)["items"][0]["sample_count"] is None
    assert service.results(job, strategy="alipay", months=36)["counts"]["insufficient"] == 1


@pytest.mark.parametrize("sort", ["cash_balance", "average_cost", "max_loss_amount", "first_recovery_days", "return_retreat_pp", "annualized_volatility_pct", "sharpe_ratio", "ulcer_index"])
def test_enriched_history_sort_preserves_zero_nulls_ties_and_paging(db, sort):
    job = repo.create_job(pool(("AAA", "BBB", "CCC", "DDD")), "history", parameters())
    with db() as session:
        for item, value in zip(session.scalars(select(Item).where(Item.job_id == job).order_by(Item.symbol)), (None, 0, 12, 12)):
            item.status = "succeeded"
            metric = {"strategy": "fixed", "status": "ok"}
            if sort == "return_retreat_pp":
                metric.update(return_pct=0, performance_summary={"highest_return": {"return_pct": value}})
            elif sort in service.HISTORY_ACCOUNT_FIELDS:
                metric["account_metrics"] = {sort: value}
            elif sort in service.HISTORY_RISK_FIELDS:
                metric["risk_metrics"] = {sort: value}
            else:
                metric[sort] = value
            item.result = {"currency": "USD", "strategies": [metric]}
    for descending, expected in [(True, ["CCC", "DDD", "BBB", "AAA"]), (False, ["BBB", "CCC", "DDD", "AAA"])]:
        rows = [row for page in (1, 2) for row in service.results(job, sort=sort, descending=descending, page=page, page_size=2)["items"]]
        assert [row["symbol"] for row in rows] == expected
        assert rows[-1][sort] is None


def test_rolling_process_metrics_keep_window_means_and_conditional_risk_distinct(db, monkeypatch):
    job = create("rolling")
    repo.claim("owner")
    for count in (1, 2):
        item = repo.next_item(job, "owner")
        repo.save_item(job, "owner", item["id"], status="succeeded", result={"currency": "USD", "duration_rows": [
            {"months": 24, "strategies": [{"strategy": "fixed", "sample_count": 10, "win_rate_pct": 90,
                "eligible_count": 12, "unavailable_count": 2,
                "paired": {"sample_count": 8, "outperform_rate_pct": 0, "median_return_gap_pp": -2},
                "risk": {"max_drawdown_pct": {"p50": 4, "p90": 8 * count, "maximum": 18},
                         "longest_loss_days": {"p50": 20, "p90": 48}, "unrecovered_rate_pct": 50},
                "time_exposure": {"observed_days": {"mean": 100.5}, "profit_time_pct": {"mean": 65},
                                  "profit_days": {"mean": 65.25}}},
                {"strategy": "danjuan", "sample_count": 5, "risk": {"max_drawdown_pct": {"p90": 35}}}]}]})
    monkeypatch.setattr(service, "load_research_prices", lambda *args: pytest.fail("摘要不可重新读取行情"))
    row = service.results(job, sort="drawdown_p90", page_size=1)["items"][0]
    assert row["symbol"] == "BBB" and row["drawdown_p90"] == 16
    assert (row["eligible_count"], row["unavailable_count"], row["paired_sample_count"]) == (12, 2, 8)
    assert row["paired_outperform_rate_pct"] == 0 and row["paired_median_return_gap_pp"] == -2
    assert row["unrecovered_rate_pct"] == 50 and row["win_rate_pct"] == 90
    assert row["mean_profit_time_pct"] == 65 and row["mean_time_breakdown"]["profit_days"] == 65.25
    assert row["mean_time_breakdown"]["flat_days"] is None
    assert service.results(job, sort="drawdown_p90", descending=False, page_size=1)["items"][0]["symbol"] == "AAA"
    selected = service.results(job, strategy="danjuan")["items"][0]
    assert selected["drawdown_p90"] == 35 and selected["paired_sample_count"] is None
    missing = service.results(job, months=36)["items"][0]
    assert missing["drawdown_p90"] is None and missing["mean_time_breakdown"] is None
    assert missing["status"] == "insufficient"


def test_rolling_projects_and_sorts_profit_recovery_and_volatility_metrics(db):
    job = create("rolling")
    repo.claim("owner")
    for idx, (p50_profit, rec_days, sharpe) in enumerate(((1200.0, 90.0, 0.85), (3400.0, 45.0, 1.42))):
        item = repo.next_item(job, "owner")
        repo.save_item(job, "owner", item["id"], status="succeeded", result={"currency": "USD", "duration_rows": [
            {"months": 6, "strategies": [{"strategy": "fixed", "sample_count": 20, "win_rate_pct": 75,
                "profit_distribution": {"p50": p50_profit},
                "recovery": {"recovery_rate_pct": 80 + idx * 10, "p50_days": rec_days, "p90_days": rec_days * 2},
                "volatility": {
                    "annualized_volatility_pct": {"p50": 18.5 + idx},
                    "downside_volatility_pct": {"p50": 12.0 + idx},
                    "sharpe_ratio": {"p50": sharpe},
                    "sortino_ratio": {"p50": sharpe * 1.3},
                    "calmar_ratio": {"p50": 0.6 + idx * 0.2},
                    "ulcer_index": {"p50": 7.5 - idx},
                }}]}]})
    by_sharpe = service.results(job, months=6, sort="sharpe_p50", descending=True)["items"]
    assert [r["symbol"] for r in by_sharpe] == ["BBB", "AAA"]
    assert by_sharpe[0]["profit_p50"] == 3400.0
    assert by_sharpe[0]["recovery_p50_days"] == 45.0
    assert by_sharpe[0]["volatility_p50"] == 19.5
    by_rec = service.results(job, months=6, sort="recovery_p50_days", descending=False)["items"]
    assert [r["symbol"] for r in by_rec] == ["BBB", "AAA"]
