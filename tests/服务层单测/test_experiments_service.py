from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from strategy_studio.domains.backtests.experiments import (
    StrategyExperimentRunRequest,
    _request_snapshot,
    _to_backtest_request,
    submit_strategy_experiment,
    sync_experiment_run_outcome,
)


class _SessionContext(AbstractContextManager):
    def __init__(self, session: object) -> None:
        self.session = session

    def __enter__(self) -> object:
        return self.session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


class _SessionDouble:
    def __init__(self) -> None:
        self.commits = 0
        self.flushes = 0

    def commit(self) -> None:
        self.commits += 1

    def flush(self) -> None:
        self.flushes += 1


class StrategyExperimentServiceTests(unittest.TestCase):
    def test_signal_run_request_preserves_signal_fields_in_job_and_snapshot(self) -> None:
        run_request = StrategyExperimentRunRequest(
            symbol="SPY",
            interval="1d",
            backtest_mode="signal",
            strategy_kind="signal_event",
            signal_key="ema_cross_20_100",
            signal_parameters={"fast_window": 20},
            entry_event_types=["golden_cross"],
            exit_event_types=["death_cross"],
        )

        backtest_request = _to_backtest_request(run_request)
        snapshot = _request_snapshot(run_request)

        self.assertEqual(backtest_request.backtest_mode, "signal")
        self.assertEqual(backtest_request.signal_key, "ema_cross_20_100")
        self.assertEqual(backtest_request.signal_parameters, {"fast_window": 20})
        self.assertEqual(backtest_request.entry_event_types, ["golden_cross"])
        self.assertEqual(backtest_request.exit_event_types, ["death_cross"])
        self.assertEqual(snapshot["backtest_mode"], "signal")
        self.assertEqual(snapshot["signal_key"], "ema_cross_20_100")

    def test_submit_strategy_experiment_preserves_success_and_failure_runs(self) -> None:
        session = _SessionDouble()
        now = datetime(2026, 6, 13, tzinfo=UTC)
        run_counter = {"value": 0}

        def _create_experiment(*_args, **kwargs):
            return SimpleNamespace(
                id=9,
                experiment_key=kwargs["experiment_key"],
                experiment_name=kwargs["experiment_name"],
                status="queued",
                requested_by=kwargs["requested_by"],
                description=kwargs["description"],
                tags_json=kwargs["tags_json"],
                config_json=kwargs["config_json"],
                summary_json=kwargs["summary_json"],
                created_at=now,
                updated_at=now,
                runs=[],
            )

        def _create_run(*_args, **kwargs):
            run_counter["value"] += 1
            backtest_job = None
            if kwargs.get("backtest_job_id") is not None:
                backtest_job = SimpleNamespace(status=kwargs["status"], reports=[])
            run = SimpleNamespace(
                id=run_counter["value"],
                experiment=kwargs["experiment"],
                run_order=kwargs["run_order"],
                run_label=kwargs["run_label"],
                status=kwargs["status"],
                symbol=kwargs["symbol"],
                interval=kwargs["interval"],
                strategy_kind=kwargs["strategy_kind"],
                backtest_job_id=kwargs.get("backtest_job_id"),
                backtest_job=backtest_job,
                report_id=kwargs.get("report_id"),
                report=None,
                request_payload_json=kwargs["request_payload_json"],
                result_summary_json=kwargs.get("result_summary_json") or {},
                error_message=kwargs.get("error_message", ""),
                created_at=now,
                updated_at=now,
            )
            kwargs["experiment"].runs.append(run)
            return run

        with (
            patch("strategy_studio.domains.backtests.experiments.open_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.backtests.experiments.create_strategy_experiment", side_effect=_create_experiment),
            patch("strategy_studio.domains.backtests.experiments.create_strategy_experiment_run", side_effect=_create_run),
            patch(
                "strategy_studio.domains.backtests.experiments.enqueue_backtest_request",
                side_effect=[
                    SimpleNamespace(
                        id=17,
                        status="queued",
                        request_payload_json={
                            "symbol": "510300.SS",
                            "interval": "1d",
                            "strategy_kind": "dca",
                            "jobs": 1,
                        },
                    ),
                    ValueError("模板参数不合法"),
                ],
            ),
        ):
            payload = submit_strategy_experiment(
                experiment_name="ETF 长线实验",
                description="先做最小实验编排闭环",
                tags=["phase6", "long_term"],
                config={"sample_split": "walk_forward"},
                run_requests=[
                    StrategyExperimentRunRequest(symbol="510300.SS", interval="1d", strategy_kind="dca", jobs=1, run_label="沪深300"),
                    StrategyExperimentRunRequest(symbol="513050.SS", interval="1d", strategy_kind="macd_trend", jobs=1, run_label="中概互联"),
                ],
            )

        self.assertEqual(session.commits, 1)
        self.assertEqual(payload["experiment_name"], "ETF 长线实验")
        self.assertEqual(payload["status"], "partial_failed")
        self.assertEqual(payload["summary"]["run_count"], 2)
        self.assertEqual(payload["summary"]["status_counts"]["queued"], 1)
        self.assertEqual(payload["summary"]["status_counts"]["failed"], 1)
        self.assertEqual(payload["summary"]["backtest_job_ids"], [17])
        self.assertEqual(payload["runs"][0]["request_payload"]["symbol"], "510300.SS")
        self.assertEqual(payload["runs"][1]["error_message"], "模板参数不合法")

    def test_sync_experiment_run_outcome_updates_report_and_experiment_status(self) -> None:
        experiment = SimpleNamespace(
            id=11,
            experiment_key="exp-11",
            experiment_name="test",
            status="queued",
            requested_by="api",
            description="",
            tags_json=[],
            config_json={},
            summary_json={},
            created_at=datetime(2026, 6, 13, tzinfo=UTC),
            updated_at=datetime(2026, 6, 13, tzinfo=UTC),
            runs=[],
        )
        run = SimpleNamespace(
            id=4,
            experiment=experiment,
            run_order=1,
            run_label="run_1",
            status="queued",
            symbol="510300.SS",
            interval="1d",
            strategy_kind="dca",
            backtest_job_id=33,
            backtest_job=SimpleNamespace(status="queued", reports=[]),
            report_id=None,
            report=None,
            request_payload_json={"symbol": "510300.SS"},
            result_summary_json={},
            error_message="",
            created_at=datetime(2026, 6, 13, tzinfo=UTC),
            updated_at=datetime(2026, 6, 13, tzinfo=UTC),
        )
        experiment.runs.append(run)

        with patch("strategy_studio.domains.backtests.experiments.get_strategy_experiment_run_by_job_id", return_value=run):
            sync_experiment_run_outcome(
                object(),
                backtest_job_id=33,
                status="succeeded",
                report_id=91,
                result_summary_json={"performance": {"cumulative_return_pct": 8.2}},
                error_message="",
            )

        self.assertEqual(run.status, "succeeded")
        self.assertEqual(run.report_id, 91)
        self.assertEqual(run.result_summary_json["performance"]["cumulative_return_pct"], 8.2)
        self.assertEqual(experiment.status, "succeeded")
        self.assertEqual(experiment.summary_json["report_ids"], [91])


if __name__ == "__main__":
    unittest.main()
