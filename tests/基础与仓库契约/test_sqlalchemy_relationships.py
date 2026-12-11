from __future__ import annotations

from datetime import UTC, datetime
import unittest
import warnings

from sqlalchemy.exc import SAWarning
from sqlalchemy import inspect
from sqlalchemy.orm import configure_mappers

import strategy_studio.persistence.models  # noqa: F401


class SqlAlchemyRelationshipTests(unittest.TestCase):
    def test_configure_mappers_does_not_warn_for_experiment_relationships(self) -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", SAWarning)
            configure_mappers()

        messages = [
            str(item.message)
            for item in caught
            if "StrategyExperimentRun.backtest_job" in str(item.message)
            or "BacktestReport.experiment_runs" in str(item.message)
        ]
        self.assertEqual(messages, [])

    def test_experiment_relationships_use_back_populates_pairs(self) -> None:
        from strategy_studio.persistence.models import BacktestJob, BacktestReport, StrategyExperimentRun

        configure_mappers()
        self.assertEqual(inspect(BacktestJob).relationships["experiment_runs"].back_populates, "backtest_job")
        self.assertEqual(inspect(StrategyExperimentRun).relationships["backtest_job"].back_populates, "experiment_runs")
        self.assertEqual(inspect(BacktestReport).relationships["experiment_runs"].back_populates, "report")
        self.assertEqual(inspect(StrategyExperimentRun).relationships["report"].back_populates, "experiment_runs")

    def test_assigning_job_and_report_updates_reverse_relationship_collections(self) -> None:
        from strategy_studio.persistence.models import BacktestJob, BacktestReport, StrategyExperimentRun

        configure_mappers()
        now = datetime(2026, 6, 13, tzinfo=UTC)
        job = BacktestJob(
            request_payload_json={},
            runtime_details_json={},
        )
        report = BacktestReport(
            job=job,
            instrument_id=1,
            interval="1d",
            strategy_kind="dca",
            report_name="job_1_510300_ss_1d_dca",
            dataset_start=now.replace(tzinfo=None),
            dataset_end=now.replace(tzinfo=None),
            summary_metrics_json={},
            parameters_json={},
            artifacts_json={},
        )
        run = StrategyExperimentRun(
            experiment_id=1,
            run_order=1,
            run_label="run-1",
            status="queued",
            symbol="510300.SS",
            interval="1d",
            strategy_kind="dca",
            request_payload_json={"symbol": "510300.SS"},
            result_summary_json={},
        )

        run.backtest_job = job
        run.report = report

        self.assertIn(run, job.experiment_runs)
        self.assertIn(run, report.experiment_runs)
        self.assertIs(run.backtest_job, job)
        self.assertIs(run.report, report)


if __name__ == "__main__":
    unittest.main()
