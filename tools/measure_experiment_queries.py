"""在独立 SQLite 内存库对照实验读取；不连接或写入项目数据库。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from pathlib import Path
import statistics
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from strategy_studio.persistence.models import (
    BacktestJob, BacktestReport, Instrument, StrategyExperiment, StrategyExperimentRun,
)


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


@contextmanager
def experiment_database(experiments: int = 4, runs: int = 30):
    """固定时间、混合状态、直接/回退报告、多报告及大 JSON 的非 CLI 样本。"""
    engine = create_engine("sqlite:///:memory:")
    tables = [model.__table__ for model in (
        Instrument, BacktestJob, BacktestReport, StrategyExperiment, StrategyExperimentRun,
    )]
    Instrument.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(engine)
    now = datetime(2026, 1, 1)
    try:
        with factory() as session:
            instrument = Instrument(symbol="TEST", name="隔离性能样本", exchange="SH", asset_type="etf")
            session.add(instrument)
            session.flush()
            for index in range(experiments + 1):
                experiment = StrategyExperiment(
                    experiment_key=f"fixture-{index}", experiment_name=f"实验 {index}",
                    is_library_visible=index % 2 == 0, created_at=now + timedelta(days=index), updated_at=now,
                    config_json={"fixture": True}, tags_json=["sample"],
                )
                session.add(experiment)
                session.flush()
                # 一个空实验验证零运行单元；其余包含不同关联和状态。
                for order in range(runs if index < experiments else 0):
                    mode = order % 6
                    job = None
                    report = None
                    if mode != 5:
                        job = BacktestJob(
                            status=["succeeded", "succeeded", "running", "failed", "cancel_requested"][mode],
                            request_payload_json={"unused": "j" * 16384},
                            runtime_details_json={"unused": "r" * 16384}, submitted_at=now,
                        )
                        session.add(job)
                        session.flush()
                    if mode in (0, 1):
                        for report_index in range(2 if mode == 1 else 1):
                            candidate = BacktestReport(
                                job_id=job.id, instrument_id=instrument.id, interval="1d", strategy_kind="dca",
                                report_name=f"report-{index}-{order}-{report_index}", dataset_start=now, dataset_end=now,
                                summary_metrics_json={"unused": "s" * 32768}, parameters_json={}, artifacts_json={},
                                created_at=now,
                            )
                            session.add(candidate)
                            session.flush()
                            if report is None:
                                report = candidate
                    session.add(StrategyExperimentRun(
                        experiment_id=experiment.id, run_order=order, run_label=f"单元 {order}",
                        symbol="TEST", interval="1d", strategy_kind="dca",
                        status="succeeded" if mode == 0 else "failed" if mode == 3 else "queued",
                        backtest_job_id=job.id if job else None,
                        report_id=report.id if mode == 0 else None,
                        request_payload_json={"symbol": "TEST"},
                        result_summary_json={"performance": {"cumulative_return_pct": order - 10}},
                        created_at=now, updated_at=now,
                    ))
            session.commit()
        yield factory, engine
    finally:
        engine.dispose()


def measure(factory, engine, samples):
    from strategy_studio.domains.backtests import experiments as service

    statements = []
    def count(_conn, _cursor, statement, *_args):
        statements.append(statement)
    event.listen(engine, "after_cursor_execute", count)
    results = {}
    try:
        with patch.object(service, "open_session", factory):
            for name, run in (
                ("list", lambda: service.fetch_strategy_experiments(limit=50)),
                ("detail", lambda: service.fetch_strategy_experiment_detail(1)),
                ("batches", lambda: service.fetch_report_batches(limit=20)),
                ("batch-detail", lambda: service.fetch_report_batch_detail(1)),
                ("missing", lambda: service.fetch_strategy_experiment_detail(99999)),
            ):
                elapsed, counts = [], []
                for _ in range(samples):
                    service._experiments_list_cache.invalidate()
                    statements.clear()
                    start = time.perf_counter()
                    result = run()
                    elapsed.append(round((time.perf_counter() - start) * 1000, 3))
                    counts.append(len(statements))
                results[name] = {"ms": elapsed, "median_ms": statistics.median(elapsed), "sql_count": counts, "result": result}
    finally:
        service._experiments_list_cache.invalidate()
        event.remove(engine, "after_cursor_execute", count)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    with experiment_database() as (factory, engine):
        report = {"fixture": {"engine": "SQLite memory", "experiments": 5, "runs": 120}, "cases": measure(factory, engine, args.samples)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        assert before["fixture"] == report["fixture"], "前后样本不同"
        assert before["cases"].keys() == report["cases"].keys(), "场景缺失"
        for name, case in report["cases"].items():
            assert before["cases"][name]["result"] == case["result"], f"{name} 业务结果变化"
    print(json.dumps({name: {k: v for k, v in item.items() if k != "result"} for name, item in report["cases"].items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
