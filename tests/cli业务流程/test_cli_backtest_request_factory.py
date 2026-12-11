"""cli._arg_helpers.build_backtest_request 单测。

把 ``cli/main.py::_build_database_backtest_request`` 抽到共享模块之后，
行为契约：

- 必填字段透传；
- symbol 走大写；
- 可选 validation_* / lookback_days 等允许 ``None``；
- jobs 字符串按 ``resolve_jobs`` 规则 clamp 到 >=1。
"""

from __future__ import annotations

import argparse
import unittest


def _make_args(**overrides: object) -> argparse.Namespace:
    base = {
        "symbol": "aapl",
        "interval": "1d",
        "strategy": "grid",
        "validation_start": None,
        "validation_end": None,
        "lookback_days": None,
        "validation_ratio": None,
        "execution_profile": "realistic",
        "commission_bps": None,
        "slippage_bps": None,
        "max_position_ratio": None,
        "stop_loss_pct": None,
        "cooldown_bars": None,
        "benchmark": None,
        "left_side_policy": None,
        "force_exit_loss_pct": None,
        "jobs": "auto",
    }
    base.update(overrides)
    return argparse.Namespace(**base)


class BuildBacktestRequestTests(unittest.TestCase):
    def test_required_fields_are_forwarded(self) -> None:
        from strategy_studio.cli._arg_helpers import build_backtest_request
        from strategy_studio.domains.backtests.service import BacktestRequest

        args = _make_args(symbol="aapl", interval="1d", strategy="grid")
        request = build_backtest_request(args)

        self.assertIsInstance(request, BacktestRequest)
        self.assertEqual(request.symbol, "AAPL")
        self.assertEqual(request.interval, "1d")
        self.assertEqual(request.strategy_kind, "grid")

    def test_explicit_symbol_overrides_namespace_symbol(self) -> None:
        from strategy_studio.cli._arg_helpers import build_backtest_request

        args = _make_args(symbol="aapl")
        request = build_backtest_request(args, symbol="MSFT")
        self.assertEqual(request.symbol, "MSFT")

    def test_jobs_string_is_resolved(self) -> None:
        from strategy_studio.cli._arg_helpers import build_backtest_request

        args = _make_args(jobs="2")
        request = build_backtest_request(args)
        self.assertEqual(request.jobs, 2)

    def test_optional_fields_pass_through(self) -> None:
        from strategy_studio.cli._arg_helpers import build_backtest_request

        args = _make_args(
            validation_start="2024-01-01",
            validation_end="2024-06-30",
            lookback_days=120,
            validation_ratio=0.3,
            commission_bps=5.0,
            slippage_bps=2.0,
            max_position_ratio=0.5,
            stop_loss_pct=0.1,
            cooldown_bars=4,
            benchmark="buy_hold",
            left_side_policy="force_exit",
            force_exit_loss_pct=0.05,
        )
        request = build_backtest_request(args)
        self.assertEqual(request.validation_start, "2024-01-01")
        self.assertEqual(request.validation_end, "2024-06-30")
        self.assertEqual(request.lookback_days, 120)
        self.assertAlmostEqual(request.validation_ratio, 0.3)
        self.assertAlmostEqual(request.commission_bps, 5.0)
        self.assertAlmostEqual(request.slippage_bps, 2.0)
        self.assertAlmostEqual(request.max_position_ratio, 0.5)
        self.assertAlmostEqual(request.stop_loss_pct, 0.1)
        self.assertEqual(request.cooldown_bars, 4)
        self.assertEqual(request.benchmark, "buy_hold")
        self.assertEqual(request.left_side_policy, "force_exit")
        self.assertAlmostEqual(request.force_exit_loss_pct, 0.05)