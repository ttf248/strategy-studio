"""报告导出（PDF / CSV）服务测试。

覆盖：
- ``render_report_pdf`` 返回的字节以 ``%PDF-`` 开头；
- ``render_report_csv_lines`` 输出含 ``# section:`` 头；
- ``render_report_csv`` 字节带 UTF-8 BOM；
- ``render_report_csv_streaming`` 累计字节与 ``render_report_csv`` 一致；
- ``render_report_html`` 返回完整静态 HTML；
- ``build_export_path`` 返回 ``outputs/exports/<id>/<format>-<ts>.<ext>``。
"""

from __future__ import annotations

import unittest

from strategy_studio.domains.reports.export_paths import build_export_path
from strategy_studio.domains.reports.svg_exports import _extract_first_svg, render_report_charts_svg, render_report_svg
from strategy_studio.domains.reports.pdf_exports import render_report_pdf
from strategy_studio.domains.reports.html_exports import render_report_html
from strategy_studio.domains.reports.charts import _html_kline_chart
from strategy_studio.domains.reports.csv_exports import render_report_csv, render_report_csv_lines, render_report_csv_streaming, render_report_drawdown_csv, render_report_equity_csv, render_report_events_csv, render_report_kline_csv, render_report_trades_csv


def _sample_report() -> dict:
    """构造一份足以走通渲染的报告 dict（不依赖数据库）。"""

    return {
        "id": 1,
        "job_id": 10,
        "symbol": "SPY",
        "name": "SPDR S&P 500 ETF Trust",
        "interval": "1d",
        "strategy_kind": "dca",
        "report_name": "SPY 1d DCA 验证",
        "dataset_start": "2024-01-02 00:00:00",
        "dataset_end": "2025-12-31 00:00:00",
        "created_at": "2026-01-05 10:30:00",
        "summary_metrics": {
            "NetReturnPct": 18.742,
            "MaxDrawdown": -7.41,
            "SharpeRatio": 1.23,
            "CalmarRatio": 0.84,
            "WinRate": 0.61,
            "ClosedTrades": 24,
        },
        "equity_curve": [
            {"curve_time": f"2024-01-{day:02d} 00:00:00", "equity": 10000 + day * 12, "drawdown_pct": -1.2 - day * 0.05, "return_pct": day * 0.18}
            for day in range(1, 16)
        ],
        "price_bars": [
            {
                "bar_time": f"2024-02-{day:02d} 00:00:00",
                "open": 510.0 + day,
                "high": 513.0 + day,
                "low": 508.0 + day,
                "close": 511.0 + day,
                "volume": 1000000 + day * 1000,
            }
            for day in range(1, 20)
        ],
        "trades": [
            {
                "trade_time": "2024-02-05 00:00:00",
                "side": "BUY",
                "price": 512.3,
                "quantity": 10,
                "amount": 5123.0,
                "fee": 1.5,
                "slippage_cost": 0.2,
                "trade_type": "entry",
                "note": "",
            },
            {
                "trade_time": "2024-02-15 00:00:00",
                "side": "SELL",
                "price": 520.5,
                "quantity": 10,
                "amount": 5205.0,
                "fee": 1.5,
                "slippage_cost": 0.2,
                "trade_type": "exit",
                "note": "止盈",
            },
        ],
        "events": [
            {
                "event_time": "2024-02-05 00:00:00",
                "event_type": "entry",
                "price": 512.3,
                "payload": {"reason": "ma_cross"},
            },
            {
                "event_time": "2024-02-15 00:00:00",
                "event_type": "exit",
                "price": 520.5,
                "payload": {"reason": "take_profit"},
            },
        ],
        "artifact_paths": {
            "summary": "outputs/cli-reports/SPY.html",
            "kline_csv": "outputs/cli-reports/SPY.kline.csv",
            "equity_csv": "outputs/cli-reports/SPY.equity.csv",
            "drawdown_csv": "outputs/cli-reports/SPY.drawdown.csv",
            "trades_csv": "outputs/cli-reports/SPY.trades.csv",
            "events_csv": "outputs/cli-reports/SPY.events.csv",
            "charts_svg": "outputs/cli-reports/SPY.charts.svg",
        },
    }


class PdfRenderingTests(unittest.TestCase):
    def test_pdf_starts_with_magic(self) -> None:
        pdf_bytes = render_report_pdf(_sample_report())
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"), msg="PDF 必须以 %PDF- 开头")
        # trailer 通常包含 %%EOF
        self.assertIn(b"%%EOF", pdf_bytes[-2048:])

    def test_pdf_handles_missing_equity_curve(self) -> None:
        report = _sample_report()
        report["equity_curve"] = []
        pdf_bytes = render_report_pdf(report)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

    def test_pdf_handles_empty_trades_and_events(self) -> None:
        report = _sample_report()
        report["trades"] = []
        report["events"] = []
        pdf_bytes = render_report_pdf(report)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))


class CsvRenderingTests(unittest.TestCase):
    def test_csv_lines_contain_section_headers(self) -> None:
        lines = list(render_report_csv_lines(_sample_report()))
        joined = "".join(lines)
        self.assertIn("# section: meta", joined)
        self.assertIn("# section: equity", joined)
        self.assertIn("# section: trades", joined)
        self.assertIn("# section: events", joined)
        # 标题行
        self.assertIn("report_id,report_name,symbol", joined)
        self.assertIn("curve_time,equity,drawdown_pct,return_pct", joined)

    def test_csv_full_starts_with_utf8_bom(self) -> None:
        full = render_report_csv(_sample_report())
        self.assertTrue(full.startswith(b"\xef\xbb\xbf"), msg="CSV 必须带 UTF-8 BOM")
        decoded = full.decode("utf-8")
        self.assertIn("# section: meta", decoded)

    def test_csv_streaming_matches_full(self) -> None:
        report = _sample_report()
        streamed = b"".join(render_report_csv_streaming(report))
        full = render_report_csv(report)
        self.assertEqual(streamed, full)

    def test_csv_escapes_special_characters(self) -> None:
        report = _sample_report()
        report["trades"][0]["note"] = '包含 "逗号, 与 引号" 的备注'
        decoded = render_report_csv(report).decode("utf-8")
        # CSV 标准：引号用 "" 转义，整体用 " 包裹
        self.assertIn('"包含 ""逗号, 与 引号"" 的备注"', decoded)


class SvgRenderingTests(unittest.TestCase):
    def test_svg_contains_basic_report_sections(self) -> None:
        svg_bytes = render_report_svg(_sample_report())
        decoded = svg_bytes.decode("utf-8")
        self.assertTrue(decoded.startswith("<svg"))
        self.assertIn("Strategy Studio CLI 报告", decoded)
        self.assertIn("权益曲线", decoded)
        self.assertIn("回撤曲线", decoded)
        self.assertIn("SPY 1d DCA 验证", decoded)

    def test_svg_handles_empty_equity_trades_and_events(self) -> None:
        report = _sample_report()
        report["equity_curve"] = []
        report["trades"] = []
        report["events"] = []
        svg_bytes = render_report_svg(report)
        decoded = svg_bytes.decode("utf-8")
        self.assertIn("暂无权益曲线数据", decoded)
        self.assertIn("成交笔数: 0", decoded)


class HtmlRenderingTests(unittest.TestCase):
    def test_html_contains_static_report_sections(self) -> None:
        html_bytes = render_report_html(_sample_report())
        decoded = html_bytes.decode("utf-8")
        self.assertTrue(decoded.startswith("<!doctype html>"))
        self.assertIn("Strategy Studio CLI Report", decoded)
        self.assertIn("SPY 1d DCA 验证", decoded)
        self.assertIn("权益曲线", decoded)
        self.assertIn("回撤曲线", decoded)
        self.assertIn("执行摘要", decoded)
        self.assertIn("K线与交易点位", decoded)
        self.assertIn("报告附件", decoded)
        self.assertIn("成交明细 CSV", decoded)
        self.assertIn("成交摘要", decoded)
        self.assertIn("事件摘要", decoded)

    def test_html_handles_empty_details(self) -> None:
        report = _sample_report()
        report["equity_curve"] = []
        report["trades"] = []
        report["events"] = []
        decoded = render_report_html(report).decode("utf-8")
        self.assertIn("暂无权益曲线数据", decoded)
        self.assertIn("暂无成交记录", decoded)
        self.assertIn("暂无事件记录", decoded)


class ReportBundleSidecarTests(unittest.TestCase):
    """验证 HTML 研究报告包的 CSV / SVG 附件渲染。"""

    def test_kline_csv_contains_full_ohlcv_rows(self) -> None:
        decoded = render_report_kline_csv(_sample_report()).decode("utf-8-sig")
        self.assertTrue(decoded.startswith("bar_time,open,high,low,close,volume"))
        self.assertIn("2024-02-05 00:00:00,515.0,518.0,513.0,516.0,1005000", decoded)

    def test_equity_and_drawdown_csv_are_split_for_secondary_analysis(self) -> None:
        equity = render_report_equity_csv(_sample_report()).decode("utf-8-sig")
        drawdown = render_report_drawdown_csv(_sample_report()).decode("utf-8-sig")
        self.assertIn("curve_time,equity,return_pct,drawdown_pct,benchmark_close", equity)
        self.assertIn("2024-01-15 00:00:00,10180,2.6999999999999997", equity)
        self.assertIn("curve_time,equity,return_pct,drawdown_pct,benchmark_close", drawdown)

    def test_trade_and_event_csv_keep_detail_columns(self) -> None:
        trades = render_report_trades_csv(_sample_report()).decode("utf-8-sig")
        events = render_report_events_csv(_sample_report()).decode("utf-8-sig")
        self.assertIn(
            "trade_time,side,price,quantity,amount,fee,slippage_cost,trade_type,note,"
            "pnl,cumulative_pnl,cumulative_return_pct,drawdown_at_trade_pct,rolling_sharpe_at_trade",
            trades,
        )
        self.assertIn("2024-02-15 00:00:00,SELL,520.5,10,5205.0,1.5,0.2,exit,止盈", trades)
        self.assertIn("event_time,event_type,price,payload", events)
        self.assertIn("take_profit", events)

    def test_charts_svg_contains_kline_equity_and_drawdown_blocks(self) -> None:
        decoded = render_report_charts_svg(_sample_report()).decode("utf-8")
        self.assertTrue(decoded.startswith("<svg"))
        self.assertIn("K线与交易点位", decoded)
        self.assertIn("权益曲线", decoded)
        self.assertIn("回撤曲线", decoded)
        self.assertIn("SPY 1d DCA 验证", decoded)


class HtmlKlineChartTests(unittest.TestCase):
    """K 线图买卖点视觉区分必须满足：实心 vs 空心、上下方向、字母徽章、价格标注。"""

    def _bars(self) -> list[dict]:
        return [
            {"bar_time": "2024-02-01", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1000.0},
            {"bar_time": "2024-02-02", "open": 101.0, "high": 103.0, "low": 100.5, "close": 102.5, "volume": 1200.0},
            {"bar_time": "2024-02-03", "open": 102.5, "high": 104.0, "low": 101.0, "close": 101.5, "volume": 1100.0},
        ]

    def _trades(self) -> list[dict]:
        return [
            {"trade_time": "2024-02-02", "side": "BUY", "price": 102.0, "quantity": 100},
            {"trade_time": "2024-02-03", "side": "SELL", "price": 103.0, "quantity": 100},
        ]

    def test_kline_chart_distinguishes_buy_and_sell_visually(self) -> None:
        """B/S 字母徽章 + 实心/空心 + 上下方向三重区分。"""
        fragment = _html_kline_chart(self._bars(), self._trades())
        svg = _extract_first_svg(fragment)
        # 图例必须出现两次：买入 + 卖出 + 计数
        self.assertIn("买入", svg)
        self.assertIn("卖出", svg)
        # 字母徽章：每个 trade 一份
        self.assertIn(">B</text>", svg)
        self.assertIn(">S</text>", svg)
        # 实心 vs 空心：买入实心（fill=pos），卖出空心（fill=none + stroke=neg）
        # 由于 SVG 序列化包含完整的 polygon 元素，这里断言关键属性 token 存在。
        self.assertIn('fill="#2c7a5a"', svg)  # pos 实心三角
        self.assertIn('fill="none" stroke="#9b3a36"', svg)  # 空心描边三角
        # 价格文字标签（"100.0000" 等）
        self.assertIn("102.0000", svg)
        self.assertIn("103.0000", svg)

    def test_kline_chart_adds_vertical_and_horizontal_guide_lines(self) -> None:
        """每笔成交日必须画一条贯穿整张 K 线的竖虚线 + 一条成交价横虚线。"""
        fragment = _html_kline_chart(self._bars(), self._trades())
        svg = _extract_first_svg(fragment)
        # 黄色（金色）虚线：grid/guide 用 PALETTE["gold"]
        # 至少有 2 笔成交 × 2 条线 = 4 段虚线
        self.assertIn('stroke="#a9782a"', svg)
        self.assertIn('stroke-dasharray="2 3"', svg)
        self.assertIn('stroke-dasharray="3 3"', svg)

    def test_kline_chart_legend_shows_buy_and_sell_counts(self) -> None:
        """图例必须显示 B / S 计数，方便用户一眼看出该窗口多少买入、多少卖出。"""
        fragment = _html_kline_chart(self._bars(), self._trades())
        svg = _extract_first_svg(fragment)
        self.assertIn("买入 (1)", svg)
        self.assertIn("卖出 (1)", svg)
        self.assertIn("可见交易点位：2 个", svg)


class BuildExportPathTests(unittest.TestCase):
    def test_build_export_path_shape(self) -> None:
        path = build_export_path(42, "pdf")
        # ``outputs/exports/42/pdf-<timestamp>.pdf``
        self.assertTrue(path.startswith("outputs/exports/42/pdf-"))
        self.assertTrue(path.endswith(".pdf"))

    def test_build_export_path_strips_dot(self) -> None:
        path = build_export_path(7, ".csv")
        self.assertTrue(path.endswith(".csv"))
        self.assertNotIn("./", path)

    def test_build_export_path_normalizes_format(self) -> None:
        path = build_export_path(7, "PDF")
        self.assertTrue(path.endswith(".pdf"))
        # 第二段文件名（不含扩展名）应小写
        filename = path.split("/")[-1]
        self.assertTrue(filename.startswith("pdf-"))

    def test_build_export_path_supports_html(self) -> None:
        path = build_export_path(7, "html")
        self.assertTrue(path.startswith("outputs/exports/7/html-"))
        self.assertTrue(path.endswith(".html"))


class TradeDetailColumnsTests(unittest.TestCase):
    """验证单合约报告在 HTML / PDF / CSV 里都展示"本次交易后"指标。"""

    @staticmethod
    def _report_with_trade_metrics() -> dict:
        report = _sample_report()
        report["trades"] = [
            {
                "trade_time": "2024-02-05 00:00:00",
                "side": "BUY",
                "price": 512.3,
                "quantity": 10,
                "amount": 5123.0,
                "fee": 1.5,
                "slippage_cost": 0.2,
                "trade_type": "entry",
                "note": "",
                "pnl": 80.5,
                "cumulative_pnl": 80.5,
                "cumulative_return_pct": 0.4,
                "drawdown_at_trade_pct": -1.21,
                "rolling_sharpe_at_trade": 0.34,
            },
            {
                "trade_time": "2024-02-15 00:00:00",
                "side": "SELL",
                "price": 520.5,
                "quantity": 10,
                "amount": 5205.0,
                "fee": 1.5,
                "slippage_cost": 0.2,
                "trade_type": "exit",
                "note": "止盈",
                "pnl": 60.2,
                "cumulative_pnl": 140.7,
                "cumulative_return_pct": 0.7,
                "drawdown_at_trade_pct": -2.5,
                "rolling_sharpe_at_trade": 0.41,
            },
        ]
        return report

    def test_html_trade_table_includes_cumulative_and_post_trade_columns(self) -> None:
        decoded = render_report_html(self._report_with_trade_metrics()).decode("utf-8")
        # 列表头要包含新增的 4 列
        for header in ["累计盈亏", "累计收益", "本次回撤", "本次夏普"]:
            self.assertIn(header, decoded)
        # 数据行里要能看到正负号百分比与具体数值
        self.assertIn("+0.70%", decoded)
        self.assertIn("-2.50%", decoded)
        self.assertIn("0.4100", decoded)

    def test_pdf_trade_table_includes_cumulative_and_post_trade_columns(self) -> None:
        report = self._report_with_trade_metrics()
        # render_report_pdf 在 _build_equity_curve_png 失败时也只跳过图片，
        # 但要求 matplotlib 渲染。直接调用 _trades_table_rows 验证列结构。
        from strategy_studio.domains.reports.pdf_exports import _trades_table_rows

        rows = _trades_table_rows(report["trades"])
        self.assertEqual(
            rows[0],
            [
                "时间", "方向", "价格", "数量", "金额",
                "本次盈亏", "累计盈亏", "累计收益", "本次回撤", "本次夏普",
            ],
        )
        # 累计收益/本次回撤用 _format_pct 渲染成带正负号 + %
        self.assertEqual(rows[2][7], "+0.70%")
        self.assertEqual(rows[2][8], "-2.50%")
        # 本次夏普走 _format_metric，保留 4 位小数
        self.assertEqual(rows[2][9], "0.4100")

    def test_csv_trade_section_includes_cumulative_and_post_trade_columns(self) -> None:
        report = self._report_with_trade_metrics()
        lines = list(render_report_csv_lines(report))
        joined = "".join(lines)
        self.assertIn(
            "trade_time,side,price,quantity,amount,fee,slippage_cost,trade_type,note,"
            "pnl,cumulative_pnl,cumulative_return_pct,drawdown_at_trade_pct,rolling_sharpe_at_trade",
            joined,
        )
        # 累计收益列在 CSV 里仍然保留原始数字（不带 %），方便 Excel/二次分析
        self.assertIn("0.7", joined)
        self.assertIn("-2.5", joined)


class PostTradeChartsTests(unittest.TestCase):
    """验证 _html_post_trade_charts / _html_two_axis_scatter 的渲染。"""

    def test_post_trade_charts_renders_two_panels(self) -> None:
        trades = [
            {"trade_time": "2024-02-05", "drawdown_at_trade_pct": -1.0, "rolling_sharpe_at_trade": 0.3},
            {"trade_time": "2024-02-15", "drawdown_at_trade_pct": -2.5, "rolling_sharpe_at_trade": 0.4},
        ]
        from strategy_studio.domains.reports.charts import _html_post_trade_charts

        html = _html_post_trade_charts(trades)
        self.assertIn("每笔交易后：回撤 vs 滚动夏普", html)
        self.assertIn("本次回撤走势（按交易序号）", html)
        self.assertIn("本次夏普走势（按交易序号）", html)
        # 至少画出 2 个 polyline
        self.assertGreaterEqual(html.count("<polyline"), 2)

    def test_post_trade_charts_empty_when_no_data(self) -> None:
        from strategy_studio.domains.reports.charts import _html_post_trade_charts

        self.assertEqual(_html_post_trade_charts([]), "")
        self.assertEqual(_html_post_trade_charts([{"trade_time": "x"}]), "")

    def test_post_trade_charts_appears_in_full_html(self) -> None:
        report = _sample_report()
        report["trades"][0]["drawdown_at_trade_pct"] = -1.2
        report["trades"][0]["rolling_sharpe_at_trade"] = 0.3
        report["trades"][1]["drawdown_at_trade_pct"] = -2.5
        report["trades"][1]["rolling_sharpe_at_trade"] = 0.4
        decoded = render_report_html(report).decode("utf-8")
        self.assertIn("每笔交易后：回撤 vs 滚动夏普", decoded)

    def test_two_axis_scatter_renders_circles_with_titles(self) -> None:
        from strategy_studio.domains.reports.charts import _html_two_axis_scatter

        points = [
            {"x": 5.0, "y": 10.0, "label": "样本 1", "color": "#2c7a5a"},
            {"x": 8.0, "y": 5.0, "label": "样本 2", "color": "#b4534b"},
        ]
        html = _html_two_axis_scatter(
            "测试散点",
            points,
            x_label="回撤 (%)",
            y_label="年化 (%)",
        )
        self.assertIn("<svg", html)
        self.assertIn("</svg>", html)
        self.assertIn("回撤 (%)", html)
        self.assertIn("年化 (%)", html)
        self.assertEqual(html.count("<circle"), 2)
        self.assertIn("样本 1", html)
        self.assertIn("样本 2", html)
        # 颜色被转义进 fill 属性
        self.assertIn("#2c7a5a", html)

    def test_two_axis_scatter_skips_invalid_points(self) -> None:
        from strategy_studio.domains.reports.charts import _html_two_axis_scatter

        points = [
            {"x": 5.0, "y": 10.0},
            {"x": None, "y": 5.0},
            {"x": 8.0, "y": "non-numeric"},
            {"x": float("inf"), "y": 5.0},
        ]
        html = _html_two_axis_scatter("测试", points, x_label="X", y_label="Y")
        # 只剩 1 个有效点
        self.assertEqual(html.count("<circle"), 1)


class KpiDisplaySchemaTests(unittest.TestCase):
    """回归测试：报告 KPI 卡片在不同 summary_metrics schema 下都要显示数字。"""

    @staticmethod
    def _extract_kpi_values(html_text: str) -> dict[str, str]:
        import re
        return dict(re.findall(r'<div class="label">([^<]+)</div><strong>([^<]+)</strong>', html_text))

    def test_new_schema_renders_all_six_kpis(self) -> None:
        """新 schema（_build_standard_report_metrics 写库格式）：6 个 KPI 全部非零。"""
        report = {
            "id": 1, "job_id": 10, "symbol": "SPY", "name": "SPY", "interval": "1d",
            "strategy_kind": "signal_event", "report_name": "T",
            "dataset_start": "2024-01-02", "dataset_end": "2024-12-31",
            "created_at": "2026-01-01",
            "summary_metrics": {
                "performance": {
                    "cumulative_return_pct": 12.5,
                    "annual_return_pct": 18.7,
                },
                "risk": {"max_drawdown_pct": -5.4},
                "risk_adjusted": {"sharpe_ratio": 1.5},
                "trade_quality": {"win_rate_pct": 60.0, "trade_count": 10},
            },
            "equity_curve": [], "trades": [], "events": [],
        }
        kpis = self._extract_kpi_values(render_report_html(report).decode("utf-8"))
        self.assertEqual(kpis["累计收益"], "12.50")
        self.assertEqual(kpis["年化收益"], "18.70")
        self.assertEqual(kpis["最大回撤"], "-5.40")
        self.assertEqual(kpis["夏普比率"], "1.50")
        self.assertEqual(kpis["胜率"], "60.00")
        self.assertEqual(kpis["交易数"], "10")
        # SVG 同样要有 6 个
        svg_decoded = render_report_svg(report).decode("utf-8")
        # SVG 数字格式与 HTML 略有差异（不一定有两位小数）
        for label in ["累计收益", "年化收益", "最大回撤", "夏普比率", "胜率", "交易数"]:
            self.assertIn(label, svg_decoded)

    def test_old_schema_falls_back_to_net_return_pct(self) -> None:
        """老 schema（早期写库或 fixture）：cumulative_return_pct 缺失时仍能从 net_return_pct 取到。"""
        report = {
            "id": 1, "job_id": 10, "symbol": "SPY", "name": "SPY", "interval": "1d",
            "strategy_kind": "dca", "report_name": "OldT",
            "dataset_start": "2024-01-02", "dataset_end": "2024-12-31",
            "created_at": "2026-01-01",
            "summary_metrics": {
                # 故意只写老 schema 字段
                "performance": {"net_return_pct": 12.5},
                "risk": {"max_drawdown_pct": -5.4},
                "risk_adjusted": {"sharpe_ratio": 1.1},
            },
            "equity_curve": [], "trades": [], "events": [],
        }
        kpis = self._extract_kpi_values(render_report_html(report).decode("utf-8"))
        # 累计收益应能从 net_return_pct 拿到
        self.assertEqual(kpis["累计收益"], "12.50")
        # 最大回撤 / 夏普不变
        self.assertEqual(kpis["最大回撤"], "-5.40")
        self.assertEqual(kpis["夏普比率"], "1.10")
        # 胜率 / 交易数 在老 schema 里没有，渲染成 "-"
        self.assertEqual(kpis["胜率"], "-")
        self.assertEqual(kpis["交易数"], "-")

    def test_empty_metrics_renders_dash(self) -> None:
        """空 metrics：6 个 KPI 全部渲染成 "-"，不抛异常。"""
        report = {
            "id": 1, "job_id": 10, "symbol": "SPY", "name": "SPY", "interval": "1d",
            "strategy_kind": "dca", "report_name": "Empty",
            "dataset_start": "2024-01-02", "dataset_end": "2024-12-31",
            "created_at": "2026-01-01",
            "summary_metrics": {},
            "equity_curve": [], "trades": [], "events": [],
        }
        kpis = self._extract_kpi_values(render_report_html(report).decode("utf-8"))
        for label in ["累计收益", "年化收益", "最大回撤", "夏普比率", "胜率", "交易数"]:
            self.assertEqual(kpis[label], "-")


if __name__ == "__main__":
    unittest.main()
