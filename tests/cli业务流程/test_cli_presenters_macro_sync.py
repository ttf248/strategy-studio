"""_presenters.format_macro_sync_lines 单测。

把 ``handle_macro_sync`` 内的 inline print 收敛到 presenter：

- ``status`` / ``series_count`` / ``failed_count`` 单行汇总；
- ``results`` 列表逐行 ``- series_code: status=... points=... inserted=... updated=...``；
- 字段缺失时按 ``payload.get(...)`` 缺省，避免 ``KeyError``。
"""

from __future__ import annotations

import unittest


class FormatMacroSyncLinesTests(unittest.TestCase):
    def test_renders_summary_and_rows(self) -> None:
        from strategy_studio.cli._presenters import format_macro_sync_lines

        payload = {
            "status": "succeeded",
            "series_count": 2,
            "failed_count": 1,
            "results": [
                {
                    "series_code": "CPI",
                    "status": "ok",
                    "points_count": 12,
                    "rows_inserted": 10,
                    "rows_updated": 2,
                },
                {
                    "series_code": "PMI",
                    "status": "failed",
                    "points_count": 0,
                    "rows_inserted": 0,
                    "rows_updated": 0,
                },
            ],
        }

        lines = format_macro_sync_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("宏观数据同步完成：", joined)
        self.assertIn("status=succeeded series=2 failed=1", joined)
        self.assertIn("- CPI: status=ok points=12 inserted=10 updated=2", joined)
        self.assertIn("- PMI: status=failed points=0 inserted=0 updated=0", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_macro_sync_lines

        lines = format_macro_sync_lines({})

        joined = "\n".join(lines)
        self.assertIn("status=None series=None failed=None", joined)
        # results 缺位时不打印子行
        self.assertNotIn("- ", joined)


if __name__ == "__main__":
    unittest.main()
