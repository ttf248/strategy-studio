"""ST-10 测试：资金条快照服务。

覆盖：
- 无焦点报告时返回 ``source="default"`` 占位；
- 有焦点报告且 ``validation`` 缺失字段时回落占位；
- 正常 ``validation`` + equity curve 两点 → 计算 today_pnl；
- 货币：``symbol`` 末尾 ``.HK`` → HKD，其它 → USD。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains.portfolio import snapshot as portfolio_snapshot


def _report(
    *,
    report_id: int = 1,
    symbol: str = "SPY",
    validation: dict | None = None,
    curve_rows: list[tuple] | None = None,
) -> SimpleNamespace:
    """构造 BacktestReport 替身；curve_rows 是 ``(curve_time, equity, ...)`` 列表。"""

    return SimpleNamespace(
        id=report_id,
        instrument=SimpleNamespace(symbol=symbol),
        summary_metrics_json={"validation": validation or {}},
    )


class _SessionDouble:
    def __init__(self, *, report=None, curve_rows=None, fallback_report=False) -> None:
        self._report = report
        self._curve_rows = curve_rows or []
        self._fallback_report = fallback_report
        self.committed = False
        self._call_count = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        pass

    def commit(self) -> None:
        self.committed = True

    def close(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def get(self, _model, report_id: int):
        if self._report is not None and self._report.id == report_id:
            return self._report
        return None

    def scalars(self, _statement):
        self._call_count += 1
        # 首次 scalars：fallback 查询最近一份报告
        if self._fallback_report and self._call_count == 1:
            return SimpleNamespace(
                first=lambda: self._report,
                all=lambda: [self._report] if self._report else [],
            )
        # 否则返回 equity_curve 列表
        if isinstance(self._curve_rows, list) and self._curve_rows and isinstance(self._curve_rows[0], tuple):
            rows = [SimpleNamespace(equity=row[1]) for row in self._curve_rows]
        else:
            rows = self._curve_rows or []
        return SimpleNamespace(
            first=lambda: (rows[0] if rows else None),
            all=lambda: list(rows),
        )


class EmptySnapshotTests(unittest.TestCase):
    def test_no_focus_returns_default(self) -> None:
        session = _SessionDouble(report=None, curve_rows=[])
        with patch("strategy_studio.domains.portfolio.snapshot.open_session", return_value=session):
            payload = portfolio_snapshot.build_portfolio_snapshot(
                principal_key="alice", focus_report_id=None
            )
        self.assertEqual(payload["source"], "default")
        self.assertFalse(payload["has_data"])
        self.assertEqual(payload["principal_key"], "alice")
        self.assertIsNone(payload["total_capital"])
        self.assertEqual(payload["reason"], "no_focus_report")
        self.assertIn("暂无焦点报告", payload["display_message"])


class MissingValidationTests(unittest.TestCase):
    def test_missing_validation_returns_default(self) -> None:
        report = _report(report_id=2, validation=None)
        session = _SessionDouble(report=report)
        with patch("strategy_studio.domains.portfolio.snapshot.open_session", return_value=session):
            payload = portfolio_snapshot.build_portfolio_snapshot(focus_report_id=2)
        self.assertEqual(payload["source"], "default")
        self.assertFalse(payload["has_data"])
        self.assertEqual(payload["reason"], "missing_validation")
        self.assertIn("validation", payload["display_message"])

    def test_zero_capital_returns_default(self) -> None:
        report = _report(report_id=3, validation={"TotalCapital": 0, "FinalEquity": 0})
        session = _SessionDouble(report=report)
        with patch("strategy_studio.domains.portfolio.snapshot.open_session", return_value=session):
            payload = portfolio_snapshot.build_portfolio_snapshot(focus_report_id=3)
        self.assertEqual(payload["source"], "default")


class HappyPathTests(unittest.TestCase):
    def test_uses_focus_report_when_present(self) -> None:
        report = _report(
            report_id=4,
            validation={"TotalCapital": 10_000, "FinalEquity": 11_874},
        )
        # 一次 scalars：返回 equity_curve（最近 2 根 K 线）
        session = _SessionDouble(
            report=report,
            curve_rows=[(SimpleNamespace(), 11_874.0), (SimpleNamespace(), 11_500.0)],
        )
        with patch("strategy_studio.domains.portfolio.snapshot.open_session", return_value=session):
            payload = portfolio_snapshot.build_portfolio_snapshot(focus_report_id=4)
        self.assertEqual(payload["source"], "focus_report")
        self.assertTrue(payload["has_data"])
        self.assertEqual(payload["focus_report_id"], 4)
        self.assertEqual(payload["total_capital"], 10_000)
        self.assertEqual(payload["final_equity"], 11_874)
        self.assertEqual(payload["holding_pnl"], 1_874)
        # today_pnl ≈ 374（最后两根 equity 差）
        self.assertAlmostEqual(payload["today_pnl"], 374.0, places=2)
        self.assertAlmostEqual(payload["today_pnl_pct"], 3.74, places=2)
        self.assertEqual(payload["currency"], "USD")
        self.assertEqual(payload["display_message"], "")

    def test_hk_symbol_uses_hkd(self) -> None:
        report = _report(
            report_id=5,
            symbol="1810.HK",
            validation={"TotalCapital": 1_000_000, "FinalEquity": 1_050_000},
        )
        session = _SessionDouble(report=report, curve_rows=[])
        with patch("strategy_studio.domains.portfolio.snapshot.open_session", return_value=session):
            payload = portfolio_snapshot.build_portfolio_snapshot(focus_report_id=5)
        self.assertEqual(payload["currency"], "HKD")
        self.assertEqual(payload["holding_pnl"], 50_000)


class LookupNumberTests(unittest.TestCase):
    def test_lookup_supports_alternate_keys(self) -> None:
        self.assertEqual(
            portfolio_snapshot._lookup_number(
                {"TotalCapital": 100, "FinalEquity": 200}, ["TotalCapital", "total_capital"]
            ),
            100.0,
        )
        self.assertEqual(
            portfolio_snapshot._lookup_number(
                {"total_capital": "150"}, ["TotalCapital", "total_capital"]
            ),
            150.0,
        )
        self.assertIsNone(portfolio_snapshot._lookup_number({"x": 1}, ["TotalCapital"]))


if __name__ == "__main__":
    unittest.main()
