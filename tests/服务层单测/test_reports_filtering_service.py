"""ST-09 测试：报告库服务端筛选 / 排序 / 导出。

覆盖：
- ``render_reports_csv_lines`` 输出 ``# section: meta`` 头部；
- ``render_reports_csv`` 字节含 UTF-8 BOM；
- 报告行字段缺失时输出空串（健壮性）。
"""

from __future__ import annotations

import unittest

from strategy_studio.domains.backtests.service import render_reports_csv, render_reports_csv_lines


def _sample_report(
    report_id: int = 1,
    *,
    name: str = "SPY 1d DCA",
    symbol: str = "SPY",
    interval: str = "1d",
    strategy_kind: str = "dca",
    performance=None,
    risk=None,
    risk_adjusted=None,
    created_at: str = "2026-01-01 00:00:00",
) -> dict:
    return {
        "id": report_id,
        "report_name": name,
        "symbol": symbol,
        "interval": interval,
        "strategy_kind": strategy_kind,
        "created_at": created_at,
        "summary_metrics": {
            "performance": performance or {"net_return_pct": 18.7},
            "risk": risk or {"max_drawdown_pct": -7.4},
            "risk_adjusted": risk_adjusted or {"sharpe_ratio": 1.23},
        },
    }


class ReportCsvRenderingTests(unittest.TestCase):
    def test_lines_start_with_section_header(self) -> None:
        lines = list(render_reports_csv_lines([_sample_report()], principal_key="alice"))
        joined = "".join(lines)
        self.assertIn("# section: meta", joined)
        self.assertIn("# principal_key=alice", joined)
        self.assertIn("id,report_name,symbol", joined)

    def test_csv_bytes_have_utf8_bom(self) -> None:
        csv_bytes = render_reports_csv([_sample_report()], principal_key="alice")
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        decoded = csv_bytes.decode("utf-8")
        self.assertIn("# section: meta", decoded)
        self.assertIn("alice", decoded)

    def test_missing_metrics_emit_empty_strings(self) -> None:
        report = {
            "id": 5,
            "report_name": "minimal",
            "symbol": "QQQ",
            "interval": "1d",
            "strategy_kind": "grid",
            "created_at": "2026-02-02 00:00:00",
            "summary_metrics": {},
        }
        lines = list(render_reports_csv_lines([report]))
        joined = "".join(lines)
        # 表头
        self.assertIn("id,report_name,symbol,interval,strategy_kind", joined)
        # 数据行：5,minimal,QQQ,1d,grid,,,,2026-02-02 00:00:00（三个数值字段为空）
        self.assertIn("5,minimal,QQQ,1d,grid,,,,2026-02-02 00:00:00\n", joined)

    def test_multiple_reports_render_in_order(self) -> None:
        lines = list(
            render_reports_csv_lines(
                [
                    _sample_report(report_id=1, name="A"),
                    _sample_report(report_id=2, name="B"),
                ]
            )
        )
        joined = "".join(lines)
        self.assertLess(joined.index("A"), joined.index("B"))

    def test_special_characters_are_escaped(self) -> None:
        report = _sample_report(report_id=9, name='包含 "逗号, 与 引号" 的报告名')
        decoded = render_reports_csv([report]).decode("utf-8")
        self.assertIn('"包含 ""逗号, 与 引号"" 的报告名"', decoded)


class FilterParsingTests(unittest.TestCase):
    """``fetch_reports`` 自身的查询依赖数据库，本处只校验向后兼容 + 校验函数。"""

    def test_fetch_reports_signature_accepts_new_kwargs(self) -> None:
        import inspect

        from strategy_studio.domains.backtests.service import fetch_reports

        signature = inspect.signature(fetch_reports)
        params = signature.parameters
        self.assertIn("sort", params)
        self.assertIn("order", params)
        self.assertIn("search", params)
        self.assertIn("favorite_only", params)
        self.assertIn("principal_key", params)
        # 旧 ``limit`` 仍存在
        self.assertIn("limit", params)


if __name__ == "__main__":
    unittest.main()