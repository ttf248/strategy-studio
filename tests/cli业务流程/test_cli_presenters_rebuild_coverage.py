"""_presenters.format_rebuild_coverage_lines 单测。

把 ``handle_rebuild_coverage`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``market_data_series / total``；
- 字段缺失走 ``payload.get(...)`` 缺省。
"""

from __future__ import annotations

import unittest


class FormatRebuildCoverageLinesTests(unittest.TestCase):
    def test_renders_summary(self) -> None:
        from strategy_studio.cli._presenters import format_rebuild_coverage_lines

        payload = {"market_data_series": 12, "total": 350}

        lines = format_rebuild_coverage_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("覆盖摘要重建完成：", joined)
        self.assertIn("market_data_series=12 total=350", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_rebuild_coverage_lines

        lines = format_rebuild_coverage_lines({})

        joined = "\n".join(lines)
        self.assertIn("market_data_series=None total=None", joined)


if __name__ == "__main__":
    unittest.main()
