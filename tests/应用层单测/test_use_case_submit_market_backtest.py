"""application.use_cases.backtests.submit_market_backtest_exp 单测。

把 ``handle_market`` 当前直接调 ``submit_market_backtest`` 的链路搬到
use_case，所有入参 keyword-only；``jobs`` 复用 ``resolve_jobs`` 归一；
不回退到兼容旧调用。
"""

from __future__ import annotations

import inspect
import unittest
from unittest.mock import patch


class SubmitMarketBacktestExpTests(unittest.TestCase):
    def test_signature_is_keyword_only(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_market_backtest_exp,
        )

        sig = inspect.signature(submit_market_backtest_exp)
        for name, parameter in sig.parameters.items():
            self.assertEqual(
                parameter.kind,
                inspect.Parameter.KEYWORD_ONLY,
                msg=f"{name!r} 必须是 keyword-only 参数",
            )

    def test_passes_through_to_domain_submit_market_backtest(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_market_backtest_exp,
        )

        captured: dict[str, object] = {}

        def fake_submit(**kwargs: object) -> dict[str, object]:
            captured.update(kwargs)
            return {"id": 17, "runs": [object()]}

        with patch(
            "strategy_studio.application.use_cases.backtests._domain_submit_market_backtest",
            side_effect=fake_submit,
        ):
            result = submit_market_backtest_exp(
                market_code="HK",
                symbol_set=None,
                interval="1d",
                strategy_kind="grid",
                max_symbols=20,
                validation_start="2026-01-01",
                validation_end=None,
                lookback_days=30,
                validation_ratio=0.25,
                execution_profile="research",
                commission_bps=0.0,
                slippage_bps=0.0,
                max_position_ratio=0.95,
                stop_loss_pct=0.0,
                cooldown_bars=0,
                benchmark="^GSPC",
                left_side_policy="both",
                force_exit_loss_pct=0.0,
                jobs="auto",
            )

        self.assertEqual(captured["market_code"], "HK")  # type: ignore[union-attr]
        self.assertEqual(captured["interval"], "1d")  # type: ignore[union-attr]
        self.assertEqual(captured["strategy_kind"], "grid")  # type: ignore[union-attr]
        # jobs=auto 经 resolve_jobs 应解析为正整数
        jobs_value = captured["jobs"]  # type: ignore[union-attr]
        self.assertIsInstance(jobs_value, int)
        self.assertGreaterEqual(jobs_value, 1)
        self.assertEqual(result["id"], 17)

    def test_jobs_string_int_is_parsed(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_market_backtest_exp,
        )

        captured: dict[str, object] = {}

        def fake_submit(**kwargs: object) -> dict[str, object]:
            captured.update(kwargs)
            return {"id": 1, "runs": []}

        with patch(
            "strategy_studio.application.use_cases.backtests._domain_submit_market_backtest",
            side_effect=fake_submit,
        ):
            submit_market_backtest_exp(
                market_code=None,
                symbol_set="hstech",
                interval="1d",
                strategy_kind="grid",
                max_symbols=None,
                validation_start="2026-01-01",
                validation_end=None,
                lookback_days=30,
                validation_ratio=0.25,
                execution_profile="research",
                commission_bps=0.0,
                slippage_bps=0.0,
                max_position_ratio=0.95,
                stop_loss_pct=0.0,
                cooldown_bars=0,
                benchmark="^GSPC",
                left_side_policy="both",
                force_exit_loss_pct=0.0,
                jobs="4",
            )

        self.assertEqual(captured["jobs"], 4)  # type: ignore[union-attr]


if __name__ == "__main__":
    unittest.main()
