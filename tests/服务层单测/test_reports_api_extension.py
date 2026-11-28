"""子任务 4：``/api/reports/{id}`` 响应增 ``windows`` + ``experiment_id`` 字段。

覆盖：
- ``fetch_report_detail`` 详情响应顶层多 2 个字段；
- ``fetch_report_initial_detail`` 首屏摘要也带这 2 个字段；
- ``fetch_reports`` 列表增 ``symbol`` / ``interval`` / ``experiment_id``
  三个过滤参数（仓储层 ``list_reports`` 同步扩展）。
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from strategy_studio.persistence.models import (
    BacktestEvent,
    BacktestEquityCurve,
    BacktestReport,
    BacktestTrade,
    Instrument,
    StrategyExperiment,
    StrategyExperimentRun,
)


def _make_report_with_orm() -> tuple[MagicMock, MagicMock, list, list, list]:
    """构造一个完整的 BacktestReport mock + 3 张子表 mock。"""

    report = MagicMock()
    report.id = 42
    report.job_id = 100
    report.instrument = MagicMock()
    report.instrument.symbol = "SPY"
    report.instrument.name = "SPY ETF"
    report.interval = "1d"
    report.strategy_kind = "signal_event"
    report.backtest_mode = "signal"
    report.signal_key = "ema_cross_20_100"
    report.signal_parameter_hash = "abc123"
    report.is_library_visible = True
    report.report_name = "cli_in_memory_unit_test_SPY"
    report.dataset_start = datetime(2021, 1, 4)
    report.dataset_end = datetime(2026, 1, 4)
    report.validation_start = "2021-06-30"
    report.validation_end = "2026-06-30"
    report.created_at = datetime(2026, 7, 1, 1, 0, 0)
    report.summary_metrics_json = {
        "performance": {"cumulative_return_pct": 17.4, "net_return_pct": 17.4},
        "risk": {"max_drawdown_pct": -23.45},
        "extra": {"peak_return_pct_in_window": 35.0, "trough_return_pct_in_window": -10.0},
    }
    report.parameters_json = {"signal_key": "ema_cross_20_100"}
    report.artifacts_json = {"cli_report_path": "outputs/cli-reports/unit/index.html", "in_memory": True}

    # 子表：用 SimpleNamespace 模拟（避免 MagicMock 在 sorted + .isoformat 链式
    # 调用上行为不一致）。
    from types import SimpleNamespace

    curve = SimpleNamespace(
        curve_time=datetime(2021, 1, 4),
        equity=200000.0,
        drawdown_pct=0.0,
        return_pct=0.0,
    )
    trade = SimpleNamespace(
        trade_time=datetime(2021, 6, 30),
        side="sell",
        price=100.0,
        quantity=1000,
        amount=100000.0,
        fee=0.0,
        slippage_cost=0.0,
        trade_type="death_cross",
        note="",
        pnl=0.0,
        cumulative_pnl=0.0,
        cumulative_return_pct=0.0,
    )
    event = SimpleNamespace(
        event_time=datetime(2021, 6, 29),
        event_type="death_cross",
        price=100.0,
        payload_json={"score": -4},
    )

    report.equity_curves = [curve]
    report.trades = [trade]
    report.events = [event]

    session = MagicMock()
    return report, session, [curve], [trade], [event]


class FetchReportDetailExtendedTests(unittest.TestCase):
    def test_fetch_report_detail_returns_experiment_id_and_windows(self) -> None:
        from strategy_studio.domains.backtests.service import fetch_report_detail

        report, session, *_ = _make_report_with_orm()
        with patch("strategy_studio.domains.backtests.service.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.service.get_report", return_value=report), \
             patch(
                 "strategy_studio.domains.reports.data_access.get_report_window_context",
                 return_value=(555, [
                     {
                         "report_id": 42,
                         "validation_start": "2021-06-30",
                         "validation_end": "2026-06-30",
                         "window_label": "2021-06-30~2026-06-30",
                         "window_regime": "震荡市",
                         "buy_hold_return_pct": 22.9,
                         "net_return_pct": 17.4,
                         "excess_return_pct": -5.5,
                         "annual_return_pct": 3.5,
                         "max_drawdown_pct": -23.45,
                         "sharpe_ratio": 0.31,
                         "win_rate_pct": 50.0,
                         "trade_count": 12,
                         "peak_return_pct_in_window": 35.0,
                         "trough_return_pct_in_window": -10.0,
                         "peak_bar_time_in_window": "2022-06-15 00:00:00",
                         "trough_bar_time_in_window": "2024-08-10 00:00:00",
                     }
                 ]),
             ) as mock_windows:
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False

            payload = fetch_report_detail(42)
        mock_windows.assert_called_once_with(session, report)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["experiment_id"], 555)
        self.assertEqual(len(payload["windows"]), 1)
        window = payload["windows"][0]
        self.assertEqual(window["window_label"], "2021-06-30~2026-06-30")
        self.assertEqual(window["window_regime"], "震荡市")
        # 关键断言：响应里**没有** bars 字段（v2.1 决策：K 线由前端
        # 按 symbol/interval 调 /api/market-data/bars 拉取）
        self.assertNotIn("bars", payload)
        # 原有 trades / events 仍存在
        self.assertEqual(len(payload["trades"]), 1)
        self.assertEqual(len(payload["events"]), 1)

    def test_fetch_report_initial_detail_includes_windows_count(self) -> None:
        from strategy_studio.domains.backtests.service import fetch_report_initial_detail

        report, session, *_ = _make_report_with_orm()
        with patch("strategy_studio.domains.backtests.service.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.service.get_report_summary", return_value=report), \
             patch(
                 "strategy_studio.domains.reports.data_access.get_report_window_context",
                 return_value=(555, [{"window_label": "2021-06-30~2026-06-30", "window_regime": "震荡市"}]),
             ):
            managed.return_value.__enter__.return_value = session
            managed.return_value.__exit__.return_value = False

            payload = fetch_report_initial_detail(42)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["experiment_id"], 555)
        self.assertEqual(len(payload["windows"]), 1)
        # 首屏摘要仍不带子表明细
        self.assertEqual(payload["equity_curve"], [])
        self.assertEqual(payload["trades"], [])

    def test_fetch_reports_forwards_new_filters_to_list_reports(self) -> None:
        from strategy_studio.domains.backtests.service import fetch_reports

        with patch("strategy_studio.domains.backtests.service.managed_session") as managed, \
             patch("strategy_studio.domains.backtests.service.list_reports", return_value=[]) as mock_list, \
             patch("strategy_studio.domains.backtests.service.serialize_report_summary", return_value={}):
            managed.return_value.__enter__.return_value = MagicMock()
            managed.return_value.__exit__.return_value = False
            fetch_reports(
                limit=50,
                symbol="SPY",
                interval="1d",
                experiment_id=99,
            )

        kwargs = mock_list.call_args.kwargs
        self.assertEqual(kwargs["symbol"], "SPY")
        self.assertEqual(kwargs["interval"], "1d")
        self.assertEqual(kwargs["experiment_id"], 99)

    def test_list_reports_with_experiment_id_joins_strategy_experiment_run(self) -> None:
        """``experiment_id`` 过滤必须 join ``StrategyExperimentRun`` 并按
        ``experiment_id`` 过滤；用真 session + sqlite 验证 SQL 行为，捕获
        join 顺序错乱 / 过滤条件缺失 / 笛卡尔积放大等回归。
        """

        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import sessionmaker

        from strategy_studio.persistence import models  # noqa: F401
        from strategy_studio.persistence.engine import Base
        from strategy_studio.persistence.repositories.backtests import list_reports

        engine = create_engine("sqlite:///:memory:", future=True)

        # SQLite 不支持 JSONB；用 JSON 替换以让 create_all 成功（ORM 写入 dict 即可）。
        for table in Base.metadata.tables.values():
            for col in table.columns:
                col_type = str(col.type).lower()
                if "jsonb" in col_type:
                    from sqlalchemy import JSON
                    col.type = JSON()

        @event.listens_for(engine, "connect")
        def _enable_fk(dbapi_connection, connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

        with SessionLocal() as session:
            from datetime import datetime, timezone
            from strategy_studio.persistence.models import (
                BacktestJob,
                BacktestReport,
                Instrument,
                StrategyExperiment,
                StrategyExperimentRun,
            )
            # 建一个最小的 Instrument + 3 个 BacktestReport，分别归属实验 A / 实验 B / 独立 report
            instrument = Instrument(
                symbol="SPY",
                name="SPY ETF",
                exchange="US",
                asset_type="etf",
            )
            session.add(instrument)
            session.flush()
            job = BacktestJob(
                status="succeeded",
                request_payload_json={"source": "test"},
            )
            session.add(job)
            session.flush()
            report_a1 = BacktestReport(
                job_id=job.id,
                instrument_id=instrument.id,
                interval="1d",
                strategy_kind="signal_event",
                report_name="expA_1",
                dataset_start=datetime(2021, 1, 4),
                dataset_end=datetime(2026, 1, 4),
                summary_metrics_json={"performance": {"net_return_pct": 10.0}},
                parameters_json={},
                artifacts_json={},
            )
            report_a2 = BacktestReport(
                job_id=job.id,
                instrument_id=instrument.id,
                interval="1d",
                strategy_kind="signal_event",
                report_name="expA_2",
                dataset_start=datetime(2021, 1, 4),
                dataset_end=datetime(2026, 1, 4),
                summary_metrics_json={"performance": {"net_return_pct": 20.0}},
                parameters_json={},
                artifacts_json={},
            )
            report_b = BacktestReport(
                job_id=job.id,
                instrument_id=instrument.id,
                interval="1d",
                strategy_kind="signal_event",
                report_name="expB_1",
                dataset_start=datetime(2021, 1, 4),
                dataset_end=datetime(2026, 1, 4),
                summary_metrics_json={"performance": {"net_return_pct": 30.0}},
                parameters_json={},
                artifacts_json={},
            )
            session.add_all([report_a1, report_a2, report_b])
            session.flush()
            exp_a = StrategyExperiment(experiment_key="exp_a", experiment_name="A", requested_by="test")
            exp_b = StrategyExperiment(experiment_key="exp_b", experiment_name="B", requested_by="test")
            session.add_all([exp_a, exp_b])
            session.flush()
            session.add_all(
                [
                    StrategyExperimentRun(experiment_id=exp_a.id, run_order=1, status="succeeded", symbol="SPY", interval="1d", strategy_kind="signal_event", report_id=report_a1.id),
                    StrategyExperimentRun(experiment_id=exp_a.id, run_order=2, status="succeeded", symbol="SPY", interval="1d", strategy_kind="signal_event", report_id=report_a2.id),
                    StrategyExperimentRun(experiment_id=exp_b.id, run_order=1, status="succeeded", symbol="SPY", interval="1d", strategy_kind="signal_event", report_id=report_b.id),
                ]
            )
            session.commit()
            # 让 is_library_visible 生效（list_reports 默认隐藏不可见报告）。
            for r in (report_a1, report_a2, report_b):
                r.is_library_visible = True
            session.commit()

            # 关键：按 experiment_id 过滤应只返回该实验的 2 个报告。
            rows = list_reports(session, limit=10, experiment_id=int(exp_a.id))
            report_names = sorted(r.report_name for r in rows)
            self.assertEqual(report_names, ["expA_1", "expA_2"])

            # 不传 experiment_id 时 3 个都返回。
            rows_all = list_reports(session, limit=10)
            self.assertEqual(len(rows_all), 3)


if __name__ == "__main__":
    unittest.main()
