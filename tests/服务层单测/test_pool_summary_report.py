from __future__ import annotations

import unittest

from strategy_studio.domains.reports.pool_summary import (
    render_pool_backtest_charts_svg,
    render_pool_backtest_manifest_json,
    render_pool_backtest_portfolio_csv,
    render_pool_backtest_rolling_curve_csv,
    render_pool_backtest_summary_csv,
    render_pool_backtest_summary_html,
    render_pool_symbol_summary_csv,
    render_pool_backtest_summary_svg,
    render_pool_window_summary_csv,
)


class PoolSummaryReportTests(unittest.TestCase):
    def test_render_pool_backtest_summary_exports_static_formats(self) -> None:
        payload = {
            "title": "上证50成分股 EMA 交叉滚动五年回测",
            "symbol_pool": "sse_50",
            "pool_name": "上证 50 指数成分股",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "artifact_paths": {
                "summary": "outputs/cli-reports/pools/pool-sse_50.html",
                "runs_csv": "outputs/cli-reports/pools/pool-sse_50.runs.csv",
                "symbols_csv": "outputs/cli-reports/pools/pool-sse_50.symbols.csv",
                "windows_csv": "outputs/cli-reports/pools/pool-sse_50.windows.csv",
                "portfolio_csv": "outputs/cli-reports/pools/pool-sse_50.portfolio.csv",
                "charts_svg": "outputs/cli-reports/pools/pool-sse_50.charts.svg",
            },
            "runs": [
                {
                    "symbol": "600000.SS",
                    "name": "浦发银行",
                    "window_label": "2021-06-30~2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": 12.34,
                    "annual_return_pct": 6.7,
                    "max_drawdown_pct": 8.9,
                    "sharpe_ratio": 0.95,
                    "win_rate_pct": 52.0,
                    "trade_count": 13,
                    "job_id": 1,
                    "report_id": 2,
                    "equity_curve": [
                        {"curve_time": "2024-01-02", "equity": 100.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                        {"curve_time": "2024-01-03", "equity": 104.0, "return_pct": 4.0, "drawdown_pct": 0.0},
                        {"curve_time": "2024-01-04", "equity": 102.0, "return_pct": 2.0, "drawdown_pct": -1.9231},
                    ],
                },
                {
                    "symbol": "600036.SS",
                    "name": "招商银行",
                    "window_label": "2021-06-30~2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": 21.5,
                    "annual_return_pct": 10.8,
                    "max_drawdown_pct": 4.2,
                    "sharpe_ratio": 1.6,
                    "win_rate_pct": 60.0,
                    "trade_count": 9,
                    "job_id": 3,
                    "report_id": 4,
                    "equity_curve": [
                        {"curve_time": "2024-01-02", "equity": 200.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                        {"curve_time": "2024-01-03", "equity": 202.0, "return_pct": 1.0, "drawdown_pct": 0.0},
                        {"curve_time": "2024-01-04", "equity": 206.0, "return_pct": 3.0, "drawdown_pct": 0.0},
                    ],
                },
            ],
        }

        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        svg = render_pool_backtest_summary_svg(payload).decode("utf-8")
        csv = render_pool_backtest_summary_csv(payload).decode("utf-8-sig")
        symbol_csv = render_pool_symbol_summary_csv(payload).decode("utf-8-sig")
        window_csv = render_pool_window_summary_csv(payload).decode("utf-8-sig")
        portfolio_csv = render_pool_backtest_portfolio_csv(payload).decode("utf-8-sig")
        charts_svg = render_pool_backtest_charts_svg(payload).decode("utf-8")

        self.assertIn("汇总结论", html)
        self.assertIn("等权组合研究曲线", html)
        self.assertIn("窗口稳定性", html)
        self.assertIn("报告附件", html)
        self.assertIn("样本明细 CSV", html)
        self.assertIn("研究曲线 CSV", html)
        self.assertIn("图表附件 SVG", html)
        # KPI 卡片要展示新增的"平均年化 / 平均夏普 / 最高年化 / 最佳夏普 / 最差回撤"
        for label in ["平均年化", "平均夏普", "最高年化", "最佳夏普", "最差回撤", "研究曲线收益", "研究曲线回撤", "研究曲线夏普"]:
            self.assertIn(label, html)
        # 标的排名 / 样本明细 多了"平均年化"列
        self.assertIn("平均年化", html)
        self.assertIn("平均夏普", html)
        # SVG 卡片也要新增 平均年化 / 平均夏普
        self.assertIn("平均年化", svg)
        self.assertIn("平均夏普", svg)
        # CSV 头要包含 annual_return_pct / sharpe_ratio
        self.assertIn("annual_return_pct", csv)
        self.assertIn("sharpe_ratio", csv)
        self.assertIn("benchmark_return_pct", csv)
        self.assertIn("signal_event_count", csv)
        # CSV 数据行能透传字段
        self.assertIn("6.7", csv)
        self.assertIn("0.95", csv)
        self.assertIn("avg_sharpe_ratio", symbol_csv)
        self.assertIn("600036.SS", symbol_csv)
        self.assertIn("window_label", window_csv)
        self.assertIn("return_delta_pct", window_csv)
        self.assertIn("2021-06-30~2026-06-30", window_csv)
        self.assertIn("curve_time,normalized_equity,return_pct,drawdown_pct,sample_coverage", portfolio_csv)
        self.assertIn("2024-01-04,1.025,2.499999999999991,0.0,2", portfolio_csv)
        self.assertTrue(charts_svg.startswith("<svg"))
        self.assertIn("等权组合收益曲线", charts_svg)
        self.assertIn("回撤 vs 年化收益", charts_svg)
        self.assertIn("-6.55%", html)
        self.assertIn("-8.90%", html)
        self.assertIn("-6.55%", svg)
        self.assertIn("<svg", svg)
        self.assertIn("600000.SS", csv)

    def test_single_symbol_rolling_report_uses_rolling_language_and_manifest(self) -> None:
        payload = {
            "report_kind": "single_symbol_rolling",
            "title": "沪深300ETF EMA 交叉滚动五年回测",
            "symbol_pool": "510300.SS",
            "pool_name": "510300.SS 单合约滚动窗口",
            "signal_key": "ema_cross_20_100",
            "signal_parameters": {"fast_span": 20, "slow_span": 100},
            "signal_parameter_hash": "abc123",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "step_years": 1,
            "entry_event_types": ["golden_cross"],
            "exit_event_types": ["death_cross"],
            "execution_profile": "realistic",
            "commission_bps": 2.0,
            "slippage_bps": 1.0,
            "benchmark": "buy_hold",
            "provider": "yahoo",
            "adjustment_kind": "raw",
            "data_source": "database://market_data_series/yahoo/510300.SS/1d/raw",
            "kline_rows": 1961,
            "preloaded_signal_events": 88,
            "generated_at": "2026-06-30 10:00:00",
            "artifact_paths": {
                "summary": "outputs/cli-reports/510300.html",
                "runs_csv": "outputs/cli-reports/510300.runs.csv",
                "windows_csv": "outputs/cli-reports/510300.windows.csv",
                "portfolio_csv": "outputs/cli-reports/510300.portfolio.csv",
                "rolling_curve_csv": "outputs/cli-reports/510300.rolling_curve.csv",
                "manifest_json": "outputs/cli-reports/510300.manifest.json",
                "charts_svg": "outputs/cli-reports/510300.charts.svg",
            },
            "runs": [
                {
                    "symbol": "510300.SS",
                    "name": "510300.SS",
                    "window_label": "2020-06-30~2025-06-30",
                    "validation_start": "2020-06-30",
                    "validation_end": "2025-06-30",
                    "status": "succeeded",
                    "net_return_pct": -31.5,
                    "annual_return_pct": -7.28,
                    "benchmark_return_pct": -20.0,
                    "excess_return_pct": -11.5,
                    "max_drawdown_pct": 33.7,
                    "sharpe_ratio": -0.79,
                    "win_rate_pct": 12.5,
                    "trade_count": 8,
                    "signal_event_count": 44,
                    "entry_event_types": ["golden_cross"],
                    "exit_event_types": ["death_cross"],
                    "execution_profile": "realistic",
                    "commission_bps": 2.0,
                    "slippage_bps": 1.0,
                    "equity_curve": [
                        {"curve_time": "2020-06-30", "equity": 100.0},
                        {"curve_time": "2020-07-01", "equity": 96.0},
                    ],
                },
                {
                    "symbol": "510300.SS",
                    "name": "510300.SS",
                    "window_label": "2021-06-30~2026-06-30",
                    "validation_start": "2021-06-30",
                    "validation_end": "2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": -10.2,
                    "annual_return_pct": -2.14,
                    "benchmark_return_pct": -8.0,
                    "excess_return_pct": -2.2,
                    "max_drawdown_pct": 29.0,
                    "sharpe_ratio": -0.15,
                    "win_rate_pct": 25.0,
                    "trade_count": 8,
                    "signal_event_count": 44,
                    "entry_event_types": ["golden_cross"],
                    "exit_event_types": ["death_cross"],
                    "execution_profile": "realistic",
                    "commission_bps": 2.0,
                    "slippage_bps": 1.0,
                    "equity_curve": [
                        {"curve_time": "2021-06-30", "equity": 100.0},
                        {"curve_time": "2021-07-01", "equity": 98.0},
                    ],
                },
            ],
        }

        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        runs_csv = render_pool_backtest_summary_csv(payload).decode("utf-8-sig")
        curve_csv = render_pool_backtest_rolling_curve_csv(payload).decode("utf-8-sig")
        manifest = render_pool_backtest_manifest_json(payload).decode("utf-8")

        self.assertIn("Strategy Studio CLI Rolling Report", html)
        self.assertIn("窗口重叠研究曲线", html)
        self.assertIn("最近窗口", html)
        self.assertIn("复现清单 JSON", html)
        self.assertNotIn("合约池：", html)
        self.assertIn("benchmark_return_pct", runs_csv)
        self.assertIn("golden_cross", runs_csv)
        self.assertIn("death_cross", runs_csv)
        self.assertIn("curve_time,normalized_equity,return_pct,drawdown_pct,sample_coverage", curve_csv)
        self.assertIn('"report_kind": "single_symbol_rolling"', manifest)
        self.assertIn('"source_kline_rows": 1961', manifest)

    def test_pool_summary_renders_scatter_plot(self) -> None:
        payload = {
            "title": "上证50 / EMA 交叉",
            "symbol_pool": "sse_50",
            "pool_name": "上证 50",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [
                {
                    "symbol": "600000.SS",
                    "name": "浦发银行",
                    "window_label": "2021-06-30~2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": 12.0,
                    "annual_return_pct": 5.0,
                    "max_drawdown_pct": -8.0,
                    "sharpe_ratio": 0.8,
                    "win_rate_pct": 52.0,
                    "trade_count": 13,
                },
                {
                    "symbol": "600036.SS",
                    "name": "招商银行",
                    "window_label": "2021-06-30~2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": 30.0,
                    "annual_return_pct": 15.0,
                    "max_drawdown_pct": -3.0,
                    "sharpe_ratio": 1.6,
                    "win_rate_pct": 60.0,
                    "trade_count": 9,
                },
                {
                    "symbol": "600519.SS",
                    "name": "贵州茅台",
                    "window_label": "2021-06-30~2026-06-30",
                    "status": "succeeded",
                    "net_return_pct": -5.0,
                    "annual_return_pct": -2.0,
                    "max_drawdown_pct": -25.0,
                    "sharpe_ratio": -0.4,
                    "win_rate_pct": 40.0,
                    "trade_count": 4,
                },
            ],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        # 散点图标题
        self.assertIn("回撤 vs 年化收益（按夏普着色）", html)
        # 散点图 SVG
        self.assertIn("scatter-svg", html)
        # 3 个数据点
        self.assertEqual(html.count("<circle"), 3)
        # 散点图例
        self.assertIn("scatter-legend", html)
        self.assertIn("夏普", html)
        # 标签出现在 <title> 里
        self.assertIn("600000.SS", html)
        self.assertIn("600036.SS", html)
        self.assertIn("600519.SS", html)

    def test_pool_summary_scatter_handles_empty_succeeded(self) -> None:
        payload = {
            "title": "空池",
            "symbol_pool": "empty",
            "pool_name": "empty",
            "signal_key": "x",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [
                {
                    "symbol": "X",
                    "name": "X",
                    "window_label": "w",
                    "status": "failed",
                }
            ],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        self.assertIn("暂无回撤/年化数据可绘制散点图", html)

    def test_summary_groups_kpis_into_six_sections_of_four(self) -> None:
        """汇总结论必须按业务域分组成 6 组，每组 4 张 KPI，避免单卡孤行。"""

        payload = {
            "title": "分组样例",
            "symbol_pool": "demo",
            "pool_name": "demo",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [
                {
                    "symbol": "X",
                    "name": "X",
                    "window_label": "w1",
                    "status": "succeeded",
                    "net_return_pct": 5.0,
                    "annual_return_pct": 1.0,
                    "sharpe_ratio": 0.5,
                    "total_capital": 200000.0,
                    "final_equity": 210000.0,
                    "net_pnl": 10000.0,
                    "transaction_cost": 200.0,
                },
            ],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")

        expected_groups = [
            "样本执行", "收益表现", "风险与质量", "基准对比", "研究曲线", "资金与盈亏",
        ]
        for group in expected_groups:
            self.assertIn(f"<h3>{group}</h3>", html)

        # 每组 4 张 KPI × 6 组 = 24 张；旧版的“失败样本”单卡已被状态徽章吸收
        self.assertEqual(html.count('class="kpi"'), 24)
        # 每个分组下方挂一个 4 列网格
        self.assertEqual(html.count('class="kpi-grid"'), 6)
        # 有成功样本时，状态徽章显示绿色“全部成功”
        self.assertIn("status-badge status-ok", html)
        self.assertIn("全部成功 1/1", html)
        # meta 条目必须用紧凑的水平布局，不再占满整行
        self.assertIn('class="meta-pair"', html)
        self.assertNotIn('class="meta-grid"', html)
        # 资金与盈亏组必须显示资金金额（不是百分比）
        self.assertIn("210,000.00", html)
        self.assertIn("200,000.00", html)
        self.assertIn("10,000.00", html)
        # 净盈亏为正数 → tone-pos（绿色）
        self.assertIn('class="run-asset-mini-value tone-pos"', html)

    def test_summary_status_badge_flips_to_warn_when_failures_present(self) -> None:
        """出现失败样本时，状态徽章切换为警告色，避免在 KPI 网格里出现单卡孤行。"""

        payload = {
            "title": "有失败",
            "symbol_pool": "demo",
            "pool_name": "demo",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [
                {
                    "symbol": "X",
                    "name": "X",
                    "window_label": "w1",
                    "status": "failed",
                    "error_message": "no kline",
                },
                {
                    "symbol": "Y",
                    "name": "Y",
                    "window_label": "w1",
                    "status": "succeeded",
                    "net_return_pct": 5.0,
                },
            ],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        self.assertIn("status-badge status-warn", html)
        self.assertIn("失败 1/2", html)
        # meta 条目必须用紧凑的水平布局，不再占满整行
        self.assertIn('class="meta-pair"', html)
        self.assertNotIn('class="meta-grid"', html)

    def test_html_uses_four_css_only_tabs(self) -> None:
        """主报告 HTML 必须按 CSS-only 4 Tab 切分，默认显示汇总 Tab。"""

        payload = {
            "title": "Tab 切分",
            "symbol_pool": "demo",
            "pool_name": "demo",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        # 4 个 tab radio + 4 个 label
        for tab in ("tab-summary", "tab-charts", "tab-samples", "tab-attachments"):
            self.assertIn(f'id="{tab}"', html)
        for panel in ("panel-summary", "panel-charts", "panel-samples", "panel-attachments"):
            self.assertIn(f'id="{panel}"', html)
        # 汇总 Tab 默认 checked
        self.assertIn('id="tab-summary" class="tab-radio" checked', html)
        # CSS 选择器按 :checked + ~ 兄弟选择器切换面板
        self.assertIn("#tab-summary:checked ~ .tab-panels > #panel-summary", html)

    def test_per_window_svg_renderers_accept_minimal_run(self) -> None:
        """3 个 per-window SVG 渲染器必须接受 run dict 返回合法 SVG bytes。"""

        from strategy_studio.domains.reports.pool_summary import (
            _render_run_kline_svg,
            _render_run_return_curve_svg,
            _render_run_sharpe_drawdown_svg,
        )

        run = {
            "symbol": "510300.SS",
            "window_label": "2020-06-30~2025-06-30",
            "final_equity": 180000.0,
            "net_return_pct": -10.25,
            "equity_curve": [
                {"curve_time": "2020-06-30", "equity": 200000.0, "normalized_equity": 1.0, "return_pct": 0.0, "drawdown_pct": 0.0},
                {"curve_time": "2021-06-30", "equity": 180000.0, "normalized_equity": 0.9, "return_pct": -10.0, "drawdown_pct": -10.0},
            ],
            "price_bars": [
                {"bar_time": "2020-06-30", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000.0},
                {"bar_time": "2020-07-01", "open": 100.5, "high": 102.0, "low": 100.0, "close": 101.0, "volume": 1100.0},
            ],
            "trades": [
                {
                    "trade_time": "2020-07-15",
                    "side": "BUY",
                    "price": 100.5,
                    "quantity": 100,
                    "pnl": 0.0,
                    "drawdown_at_trade_pct": -1.5,
                    "rolling_sharpe_at_trade": 0.1,
                },
            ],
        }
        for renderer in (_render_run_return_curve_svg, _render_run_sharpe_drawdown_svg, _render_run_kline_svg):
            payload = renderer(run)
            self.assertIsInstance(payload, bytes)
            self.assertGreater(len(payload), 0)
            text = payload.decode("utf-8")
            self.assertTrue(text.startswith("<svg"), f"renderer {renderer.__name__} 必须输出 <svg> 开头")
            self.assertIn("</svg>", text)
            # 必须包含窗口标题信息，便于用户辨识是哪个 run
            self.assertIn("510300.SS", text)

    def test_table_html_shows_money_columns_with_tone(self) -> None:
        """样本明细表必须显示「初始资金 / 期末权益 / 净盈亏 / 总费用」4 个金额列，净盈亏正绿负红。"""

        payload = {
            "title": "金额样例",
            "symbol_pool": "demo",
            "pool_name": "demo",
            "signal_key": "ema_cross_20_100",
            "interval": "1d",
            "years_total": 10,
            "window_years": 5,
            "generated_at": "2026-06-30 10:00:00",
            "runs": [
                {
                    "symbol": "PROFIT",
                    "name": "PROFIT",
                    "window_label": "w1",
                    "status": "succeeded",
                    "net_return_pct": 5.0,
                    "annual_return_pct": 1.0,
                    "sharpe_ratio": 0.5,
                    "total_capital": 200000.0,
                    "final_equity": 210000.0,
                    "net_pnl": 10000.0,
                    "transaction_cost": 200.0,
                },
                {
                    "symbol": "LOSS",
                    "name": "LOSS",
                    "window_label": "w1",
                    "status": "succeeded",
                    "net_return_pct": -3.0,
                    "annual_return_pct": -1.0,
                    "sharpe_ratio": -0.2,
                    "total_capital": 200000.0,
                    "final_equity": 194000.0,
                    "net_pnl": -6000.0,
                    "transaction_cost": 180.0,
                },
            ],
        }
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        # 列标题必须存在
        for header in ("初始资金", "期末权益", "净盈亏", "总费用"):
            self.assertIn(header, html)
        # 资金数值必须以千分位格式呈现
        self.assertIn("200,000.00", html)
        self.assertIn("210,000.00", html)
        self.assertIn("10,000.00", html)
        # 正净盈亏 → tone-pos；负净盈亏 → tone-neg
        # 通过 class 名匹配净盈亏 cell 的着色
        self.assertIn('class="num tone-pos">10,000.00', html)
        self.assertIn('class="num tone-neg">-6,000.00', html)


if __name__ == "__main__":
    unittest.main()
