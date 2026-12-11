"""application.use_cases.backtests.submit_database_backtest_per_symbol 单测。

把 ``handle_batch`` 中"对每个标的同步回测→折叠为单行结果 dict"的循环
提到 use_case，输入是 ``argparse.Namespace`` 风格键集合或裸字段，输出
是 ``list[dict[str, object]]``，由 handler 调 presenter 输出。
"""

from __future__ import annotations

import inspect
import unittest
from unittest.mock import patch


def _build_spec(symbol: str, name: str, category: str) -> object:
    """构造一个长得像 :class:`SymbolSpec` 但不依赖持久化栈的对象。"""

    from strategy_studio.core.symbols import SymbolSpec

    return SymbolSpec(symbol=symbol, name=name, category=category, source="unit test")


class SubmitDatabaseBacktestPerSymbolTests(unittest.TestCase):
    def test_signature_is_keyword_only(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_database_backtest_per_symbol,
        )

        sig = inspect.signature(submit_database_backtest_per_symbol)
        for name, parameter in sig.parameters.items():
            self.assertEqual(
                parameter.kind,
                inspect.Parameter.KEYWORD_ONLY,
                msg=f"{name!r} 必须是 keyword-only 参数",
            )

    def test_returns_one_row_per_symbol(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_database_backtest_per_symbol,
        )

        specs_by_symbol = {
            "510300.SH": _build_spec("510300.SH", "沪深300ETF", "CN-ETF"),
            "SPY": _build_spec("SPY", "SPDR S&P 500", "US-ETF"),
        }

        def fake_run(**kwargs: object) -> tuple[dict[str, object], dict[str, object]]:
            return (
                {"run_id": 1, "bars_inserted": 0, "bars_updated": 0},
                {
                    "id": int(kwargs["symbol"] == "SPY") + 7,
                    "status": "succeeded",
                    "reports": [{"id": int(kwargs["symbol"] == "SPY") + 70}],
                    "error_message": "",
                },
            )

        def fake_display_name(name: str) -> str:
            return {"grid": "网格", "dca": "定投"}.get(name, name)

        with (
            patch(
                "strategy_studio.application.use_cases.backtests.run_and_submit_database_backtest",
                side_effect=fake_run,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.strategy_display_name",
                side_effect=fake_display_name,
            ),
        ):
            rows = submit_database_backtest_per_symbol(
                symbols=["510300.SH", "SPY"],
                specs_by_symbol=specs_by_symbol,
                strategy_kind="grid",
                interval="1d",
                download=False,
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
                jobs=4,
                period="60d",
                proxy=None,
            )

        self.assertEqual(len(rows), 2)
        # 字段顺序对运维很重要；specs_by_symbol 取出的 spec 应当能放进 Name/Category
        self.assertEqual(rows[0]["Symbol"], "510300.SH")
        self.assertEqual(rows[0]["Status"], "succeeded")
        self.assertEqual(rows[0]["Strategy"], "网格")
        self.assertEqual(rows[0]["JobId"], 7)
        self.assertEqual(rows[1]["Symbol"], "SPY")
        self.assertEqual(rows[1]["JobId"], 8)
        # records 而非 dict-of-dict，便于 presenter 拍平
        self.assertIsInstance(rows, list)

    def test_failure_in_one_symbol_recorded_as_failed_row(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            submit_database_backtest_per_symbol,
        )

        specs_by_symbol = {"510300.SH": _build_spec("510300.SH", "沪深300ETF", "CN-ETF")}

        def fake_run(**kwargs: object) -> tuple[dict[str, object], dict[str, object]]:
            raise ValueError("Yahoo 拉取失败")

        with (
            patch(
                "strategy_studio.application.use_cases.backtests.run_and_submit_database_backtest",
                side_effect=fake_run,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.strategy_display_name",
                return_value="网格",
            ),
        ):
            rows = submit_database_backtest_per_symbol(
                symbols=["510300.SH"],
                specs_by_symbol=specs_by_symbol,
                strategy_kind="grid",
                interval="1d",
                download=False,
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
                jobs=4,
            )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Status"], "failed")
        self.assertEqual(rows[0]["JobId"], "")
        self.assertIn("Yahoo 拉取失败", rows[0]["Error"])


if __name__ == "__main__":
    unittest.main()
