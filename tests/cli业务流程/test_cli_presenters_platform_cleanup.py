"""_presenters.format_platform_cleanup_lines 单测。

把 ``handle_platform_cleanup_jobs`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``window / backtest / ingestion / exports / files``；
- 字段缺失走 ``payload.get(...)`` 缺省；
- ``deleted_files`` 缺失时按空 list 兜底，避免 ``len(None)`` 报错。
"""

from __future__ import annotations

import unittest


class FormatPlatformCleanupLinesTests(unittest.TestCase):
    def test_renders_summary(self) -> None:
        from strategy_studio.cli._presenters import format_platform_cleanup_lines

        payload = {
            "older_than_days": 30,
            "deleted_backtest_jobs": 5,
            "deleted_ingestion_jobs": 3,
            "deleted_export_records": 1,
            "deleted_files": ["a.zip", "b.zip"],
        }

        lines = format_platform_cleanup_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("平台清理结果：", joined)
        self.assertIn("window=30d backtest=5 ingestion=3 exports=1 files=2", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_platform_cleanup_lines

        lines = format_platform_cleanup_lines({})

        joined = "\n".join(lines)
        # older_than_days 为 None 时窗口会渲染为 Noned，保留 'd' 后缀便于 grep
        self.assertIn("window=Noned", joined)
        self.assertIn("backtest=None", joined)
        self.assertIn("ingestion=None", joined)
        self.assertIn("exports=None", joined)
        self.assertIn("files=0", joined)


if __name__ == "__main__":
    unittest.main()
