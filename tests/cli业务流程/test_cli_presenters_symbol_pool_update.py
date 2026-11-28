"""_presenters.format_symbol_pool_update_lines 单测。

把 ``handle_symbol_pool_update`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``pool / name / members / source / date``；
- 字段缺失走 ``payload.get(...)`` 缺省，避免 ``KeyError``。
"""

from __future__ import annotations

import unittest


class FormatSymbolPoolUpdateLinesTests(unittest.TestCase):
    def test_renders_summary(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_update_lines

        payload = {
            "pool_key": "nasdaq_100",
            "pool_name": "纳斯达克 100",
            "inserted_member_count": 101,
            "source_mode": "snapshot",
            "source_date": "2026-07-17",
        }

        lines = format_symbol_pool_update_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("合约池更新完成: ", joined)
        self.assertIn("pool=nasdaq_100 name=纳斯达克 100", joined)
        self.assertIn("members=101 source=snapshot date=2026-07-17", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_update_lines

        lines = format_symbol_pool_update_lines({})

        joined = "\n".join(lines)
        self.assertIn("pool=None name=None", joined)
        self.assertIn("members=None source=None date=None", joined)


if __name__ == "__main__":
    unittest.main()
