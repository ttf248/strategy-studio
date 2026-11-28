"""真实 ORM 对照：完整响应一致，读取次数不随运行单元逐项增长。"""
import re

from sqlalchemy import event, select
from sqlalchemy.orm import selectinload
import pytest

from strategy_studio.domains.backtests.experiments import _serialize_experiment
from strategy_studio.persistence.models import StrategyExperiment, StrategyExperimentRun
from strategy_studio.persistence.repositories.experiments import get_strategy_experiment, list_strategy_experiments
from tools.measure_experiment_queries import experiment_database


@pytest.mark.parametrize("runs", [1, 30, 120])
@pytest.mark.parametrize("detail", [False, True])
def test_experiment_read_preserves_all_fields_with_bounded_queries(runs, detail):
    with experiment_database(experiments=2, runs=runs) as (factory, engine):
        # 对照原始关系加载，验证直接报告优先级、任务报告回退、状态与输出顺序。
        with factory() as session:
            statement = select(StrategyExperiment).options(
                selectinload(StrategyExperiment.runs).joinedload(StrategyExperimentRun.backtest_job),
                selectinload(StrategyExperiment.runs).joinedload(StrategyExperimentRun.report),
            ).order_by(StrategyExperiment.created_at.desc(), StrategyExperiment.id.desc())
            if detail:
                statement = statement.where(StrategyExperiment.id == 1)
            expected = [_serialize_experiment(item) for item in session.scalars(statement)]
        queries = []
        def count(_conn, _cursor, statement, *_args):
            queries.append(statement)
        event.listen(engine, "after_cursor_execute", count)
        try:
            with factory() as session:
                rows = [get_strategy_experiment(session, 1)] if detail else list_strategy_experiments(session, limit=50)
                actual = [_serialize_experiment(item) for item in rows]
            assert actual == expected
            assert len(queries) <= 3, f"{runs} 个运行单元触发 {len(queries)} 次读取"
            # 仅为取 ID/状态，不应传输任务参数、运行日志或报告指标的大 JSON。
            assert all("summary_metrics_json" not in sql for sql in queries)
            assert all(not re.search(r"backtest_jobs(?:_\d+)?\.request_payload_json", sql) for sql in queries)
        finally:
            event.remove(engine, "after_cursor_execute", count)


def test_experiment_read_limit_empty_and_missing():
    with experiment_database(experiments=2, runs=0) as (factory, _):
        with factory() as session:
            assert [item.id for item in list_strategy_experiments(session, limit=1)] == [3]
            assert len(list_strategy_experiments(session, limit=None)) == 3
            assert get_strategy_experiment(session, 9999) is None
            assert _serialize_experiment(get_strategy_experiment(session, 1))["runs"] == []
