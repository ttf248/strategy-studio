"""cli._presenters market-universe-refresh 文本格式化单测。

把 ``handle_market_universe_refresh`` 中"单市场 / all 市场"两种分支的
print 拼装逻辑收敛到 presenter：

- 单行单市场：失败 → 错误行；缓存跳过 → 跳过行；否则成功行 + exchanges
  列表；
- all 市场：每个市场一行。
"""

from __future__ import annotations

import unittest


class FormatMarketUniverseRefreshSingleTests(unittest.TestCase):
    def test_failed_payload_renders_error_line(self) -> None:
        from strategy_studio.cli._presenters import format_market_universe_refresh_lines

        payload = {"market_code": "CN", "status": "failed", "error": "网络超时"}
        lines = format_market_universe_refresh_lines(payload, market="CN")
        joined = "\n".join(lines)
        self.assertIn("CN: failed err=网络超时", joined)

    def test_skipped_payload_renders_skip_line(self) -> None:
        from strategy_studio.cli._presenters import format_market_universe_refresh_lines

        payload = {
            "market_code": "US",
            "status": "ok",
            "skipped": True,
            "freshness": {"count": 0, "age_days": 1.0},
        }
        joined = "\n".join(format_market_universe_refresh_lines(payload, market="US"))
        self.assertIn("US: skipped", joined)
        self.assertIn("count=0", joined)

    def test_success_payload_renders_metrics_and_exchanges(self) -> None:
        from strategy_studio.cli._presenters import format_market_universe_refresh_lines

        payload = {
            "market_code": "JP",
            "status": "ok",
            "fetched": 50,
            "inserted": 49,
            "duration_ms": 1200,
            "exchanges": [{"exchange": "TSE", "count": 50}],
        }
        joined = "\n".join(format_market_universe_refresh_lines(payload, market="JP"))
        self.assertIn("market=JP", joined)
        self.assertIn("fetched=50", joined)
        self.assertIn("inserted=49", joined)
        self.assertIn("duration_ms=1200", joined)
        self.assertIn("TSE: 50", joined)


class FormatMarketUniverseRefreshAllTests(unittest.TestCase):
    def test_returns_summary_plus_per_market_lines(self) -> None:
        from strategy_studio.cli._presenters import (
            format_market_universe_refresh_all_lines,
        )

        results = [
            {"market_code": "US", "status": "ok", "fetched": 100, "inserted": 100, "duration_ms": 200},
            {"market_code": "CN", "status": "failed", "error": "boom"},
            {"market_code": "JP", "status": "ok", "skipped": True, "freshness": {"count": 0, "age_days": 1.0}},
        ]
        lines = format_market_universe_refresh_all_lines(results)
        joined = "\n".join(lines)
        self.assertIn("共 3 个市场", joined)
        self.assertIn("US: fetched=100 inserted=100 duration_ms=200", joined)
        self.assertIn("CN: failed err=boom", joined)
        self.assertIn("JP: skipped", joined)


class MarketUniverseExitCodeTests(unittest.TestCase):
    def test_returns_zero_when_no_failed(self) -> None:
        from strategy_studio.cli._presenters import (
            market_universe_refresh_exit_code,
        )

        self.assertEqual(
            market_universe_refresh_exit_code([{"status": "ok"}, {"status": "ok"}]),
            0,
        )

    def test_returns_one_when_any_failed(self) -> None:
        from strategy_studio.cli._presenters import (
            market_universe_refresh_exit_code,
        )

        self.assertEqual(
            market_universe_refresh_exit_code([{"status": "ok"}, {"status": "failed"}]),
            1,
        )