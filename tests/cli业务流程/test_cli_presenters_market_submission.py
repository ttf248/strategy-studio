"""cli._presenters.handle_market 输出与入参校验单测。

锁定 :func:`format_market_backtest_submission_lines`（提交成功 stdout）
与 :func:`validate_market_submission_inputs`（缺一不可）的契约。
"""

from __future__ import annotations

import argparse
import unittest


def _lines_contain(lines: list[str], needle: str) -> bool:
    """``assertIn`` 在列表上是精确匹配；对多行文本改成\"任一行包含 needle\"。"""

    return any(needle in line for line in lines)


class FormatMarketBacktestSubmissionLinesTests(unittest.TestCase):
    def test_renders_experiment_id_and_run_count(self) -> None:
        from strategy_studio.cli._presenters import format_market_backtest_submission_lines

        result = {"id": 17, "runs": [object(), object(), object()]}
        lines = format_market_backtest_submission_lines(result)
        self.assertTrue(_lines_contain(lines, "市场批量回测已提交: experiment_id=17 子任务数=3"))
        self.assertTrue(_lines_contain(lines, "子任务已入队"))

    def test_missing_runs_renders_zero(self) -> None:
        from strategy_studio.cli._presenters import format_market_backtest_submission_lines

        lines = format_market_backtest_submission_lines({"id": 5})
        self.assertTrue(_lines_contain(lines, "子任务数=0"))

    def test_missing_id_renders_dash(self) -> None:
        from strategy_studio.cli._presenters import format_market_backtest_submission_lines

        lines = format_market_backtest_submission_lines({"runs": []})
        self.assertTrue(_lines_contain(lines, "experiment_id=-"))


class ValidateMarketSubmissionInputsTests(unittest.TestCase):
    def _ns(self, **kwargs: object) -> argparse.Namespace:
        defaults: dict[str, object] = {"market": None, "symbol_set": None}
        defaults.update(kwargs)
        return argparse.Namespace(**defaults)

    def test_returns_none_when_market_provided(self) -> None:
        from strategy_studio.cli._presenters import validate_market_submission_inputs

        self.assertIsNone(validate_market_submission_inputs(self._ns(market="US")))

    def test_returns_none_when_symbol_set_provided(self) -> None:
        from strategy_studio.cli._presenters import validate_market_submission_inputs

        self.assertIsNone(validate_market_submission_inputs(self._ns(symbol_set="nasdaq_100")))

    def test_raises_value_error_when_both_missing(self) -> None:
        from strategy_studio.cli._presenters import validate_market_submission_inputs

        with self.assertRaisesRegex(ValueError, "必须指定 --market 或 --symbol-set"):
            validate_market_submission_inputs(self._ns())

    def test_does_not_raise_when_both_provided(self) -> None:
        from strategy_studio.cli._presenters import validate_market_submission_inputs

        self.assertIsNone(
            validate_market_submission_inputs(self._ns(market="HK", symbol_set="hstech"))
        )


if __name__ == "__main__":
    unittest.main()
