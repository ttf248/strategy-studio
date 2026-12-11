"""_presenters.format_macro_check_lines 单测。

把 ``handle_macro_check`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``status / series_count / missing_count / stale_count``；
- ``series`` 列表逐行 ``- series_code: points=... last_data=... source=...``；
- 字段缺失走 ``payload.get(...)`` 缺省，避免 ``KeyError``。
"""

from __future__ import annotations

import unittest


class FormatMacroCheckLinesTests(unittest.TestCase):
    def test_renders_summary_and_rows(self) -> None:
        from strategy_studio.cli._presenters import format_macro_check_lines

        payload = {
            "status": "ok",
            "series_count": 2,
            "missing_count": 0,
            "stale_count": 1,
            "series": [
                {"series_code": "CPI", "point_count": 12, "source_key": "fred"},
                {"series_code": "PMI", "point_count": 3, "source_key": "manual"},
            ],
        }

        lines = format_macro_check_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("宏观数据覆盖检查：", joined)
        self.assertIn("status=ok series=2 missing=0 stale=1", joined)
        self.assertIn("- CPI: points=12 last_data=CPI source=fred", joined)
        self.assertIn("- PMI: points=3 last_data=PMI source=manual", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_macro_check_lines

        lines = format_macro_check_lines({})

        joined = "\n".join(lines)
        self.assertIn("status=None series=None missing=None stale=None", joined)
        self.assertNotIn("- ", joined)


if __name__ == "__main__":
    unittest.main()
