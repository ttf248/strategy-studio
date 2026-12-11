"""缓存不能让读接口互相污染，也不能隐藏同进程刚成功提交的实验。"""
from copy import deepcopy
from unittest.mock import patch

import pytest
from sqlalchemy import event

from strategy_studio.domains.backtests import experiments as service
from strategy_studio.domains.reports import queries
from strategy_studio.persistence.models import BacktestJob
from tools.measure_experiment_queries import experiment_database


@pytest.fixture()
def database():
    queries._experiments_list_cache.invalidate()
    with experiment_database(experiments=2, runs=6) as (factory, engine):
        with patch.object(service, "open_session", factory), patch.object(queries, "open_session", factory):
            yield factory, engine
    queries._experiments_list_cache.invalidate()


def test_batches_do_not_decorate_the_cached_experiment_response(database):
    _, engine = database
    original = deepcopy(queries.fetch_strategy_experiments(limit=50))
    statements = []
    def count(*_args):
        statements.append(1)
    event.listen(engine, "after_cursor_execute", count)
    try:
        batches = queries.fetch_report_batches(limit=10)  # 与实验列表共享 list:50。
        assert batches
        assert all("metrics" in item for item in batches)
        assert all(item["is_library_visible"] for item in batches)
        assert queries.fetch_strategy_experiments(limit=50) == original
        assert statements == [], "批次指标装饰仍应复用已有实验读取，不重复查询数据库"
    finally:
        event.remove(engine, "after_cursor_execute", count)


@pytest.mark.parametrize("cached_limit", [1, 50, 60])
def test_successful_submission_invalidates_each_cached_list(database, cached_limit):
    before = queries.fetch_strategy_experiments(limit=cached_limit)
    def enqueue(session, _request):
        job = BacktestJob(request_payload_json={"symbol": "TEST", "interval": "1d", "strategy_kind": "dca"})
        session.add(job)
        session.flush()
        return job
    with patch.object(service, "enqueue_backtest_request", side_effect=enqueue):
        submitted = service.submit_strategy_experiment(
            experiment_name="刚提交的实验", run_requests=[service.StrategyExperimentRunRequest(symbol="TEST", interval="1d", strategy_kind="dca")],
        )
    after = queries.fetch_strategy_experiments(limit=cached_limit)
    assert after[0]["id"] == submitted["id"]
    assert all(item["id"] != submitted["id"] for item in before)


def test_failed_commit_does_not_invalidate_existing_read(database):
    factory, _ = database
    before = queries.fetch_strategy_experiments(limit=50)
    with factory() as session, patch.object(service, "open_session", return_value=session), \
         patch.object(service, "enqueue_backtest_request", side_effect=ValueError("无效样本")), \
         patch.object(session, "commit", side_effect=RuntimeError("提交失败")):
        with pytest.raises(RuntimeError, match="提交失败"):
            service.submit_strategy_experiment(
                experiment_name="失败的实验", run_requests=[service.StrategyExperimentRunRequest(symbol="TEST", interval="1d", strategy_kind="dca")],
            )
    assert queries._experiments_list_cache.get("list:50") == before
