"""_presenters.format_symbol_pool_sync_fixed_lines 单测。

把 ``handle_symbol_pool_sync_fixed`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``fixed / inserted_pools / inserted_members / deleted_*
  pools / members / signals``；
- signals 段合计 = points + events + segments 三段相加，缺失按 0
  兜底；
- 若 ``missing_fixed_pool_keys`` 非空，再单独打印一行快照缺失提示。
"""

from __future__ import annotations

import unittest


class FormatSymbolPoolSyncFixedLinesTests(unittest.TestCase):
    def test_renders_main_summary_and_signal_total(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_sync_fixed_lines

        payload = {
            "fixed_pool_count": 4,
            "inserted_pool_count": 2,
            "inserted_member_count": 30,
            "deleted_retired_pool_count": 1,
            "deleted_retired_member_count": 12,
            "deleted_retired_signal_points": 7,
            "deleted_retired_signal_events": 0,
            "deleted_retired_signal_segments": 8,
            "deleted_retired_signal_runs": 4,
            "missing_fixed_pool_keys": [],
        }

        lines = format_symbol_pool_sync_fixed_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("固定研究池同步完成: ", joined)
        self.assertIn("fixed=4 ", joined)
        self.assertIn("inserted_pools=2 ", joined)
        self.assertIn("inserted_members=30 ", joined)
        self.assertIn("deleted_retired_pools=1 ", joined)
        self.assertIn("deleted_retired_members=12 ", joined)
        # signals total = 7 + 0 + 8 = 15
        self.assertIn("deleted_retired_signals=15", joined)

    def test_prints_missing_keys_only_when_present(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_sync_fixed_lines

        payload = {
            "fixed_pool_count": 4,
            "inserted_pool_count": 0,
            "inserted_member_count": 0,
            "deleted_retired_pool_count": 0,
            "deleted_retired_member_count": 0,
            "deleted_retired_signal_points": 0,
            "deleted_retired_signal_events": 0,
            "deleted_retired_signal_segments": 0,
            "missing_fixed_pool_keys": ["csi_300", "csi_500"],
        }

        lines = format_symbol_pool_sync_fixed_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("快照缺失固定池: csi_300, csi_500", joined)

    def test_no_missing_keys_line_when_list_empty(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_sync_fixed_lines

        payload = {
            "fixed_pool_count": 4,
            "inserted_pool_count": 0,
            "inserted_member_count": 0,
            "deleted_retired_pool_count": 0,
            "deleted_retired_member_count": 0,
            "deleted_retired_signal_points": 0,
            "deleted_retired_signal_events": 0,
            "deleted_retired_signal_segments": 0,
            "missing_fixed_pool_keys": [],
        }

        lines = format_symbol_pool_sync_fixed_lines(payload)

        joined = "\n".join(lines)
        self.assertNotIn("快照缺失固定池", joined)

    def test_handles_missing_keys_defensively(self) -> None:
        from strategy_studio.cli._presenters import format_symbol_pool_sync_fixed_lines

        lines = format_symbol_pool_sync_fixed_lines({})

        joined = "\n".join(lines)
        self.assertIn("fixed=None ", joined)
        self.assertIn("deleted_retired_pools=0 ", joined)
        self.assertIn("deleted_retired_signals=0", joined)


if __name__ == "__main__":
    unittest.main()
