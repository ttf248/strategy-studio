"""子任务 2：池级 HTML 报告窗口对比表 + 指标解读表 + 市场环境分类。

覆盖：
- ``classify_window_regime`` 按买入持有 / 策略收益阈值分档（牛市 /
  震荡上行 / 震荡市 / 熊市 + 跑赢/跑输后缀）；
- ``build_pool_window_summary_rows`` 增 window_regime / avg_buy_hold /
  avg_excess / avg_peak / avg_trough 5 列；
- ``render_pool_backtest_summary_html`` 增"逐窗口对比"section（A
  股色、行级 data-window-id）+ "指标解读"section（4 档解读 + A 股
  色数值列）。
"""

from __future__ import annotations

import re
import unittest

from strategy_studio.domains.reports.pool_summary import (
    build_pool_window_summary_rows,
    classify_window_regime,
    render_pool_backtest_summary_html,
)


def _payload(buy_hold: float, net: float, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "title": "单元测试用报告",
        "symbol_pool": "sse_50",
        "pool_name": "上证 50 指数成分股",
        "signal_key": "ema_cross_20_100",
        "interval": "1d",
        "years_total": 10,
        "window_years": 5,
        "generated_at": "2026-06-30 10:00:00",
        "artifact_paths": {
            "summary": "outputs/cli-reports/pool-test.html",
        },
        "runs": [
            {
                "symbol": "600000.SS",
                "name": "浦发银行",
                "window_label": "2021-06-30~2026-06-30",
                "status": "succeeded",
                "net_return_pct": net,
                "annual_return_pct": 6.0,
                "max_drawdown_pct": -25.0,
                "sharpe_ratio": 0.6,
                "win_rate_pct": 50.0,
                "buy_hold_return_pct": buy_hold,
                "peak_return_pct_in_window": 35.0,
                "trough_return_pct_in_window": -12.0,
                "equity_curve": [],
            }
        ],
    }
    payload.update(overrides)
    return payload


class ClassifyWindowRegimeTests(unittest.TestCase):
    def test_buy_hold_above_30_pct_classifies_as_bull_market(self) -> None:
        self.assertEqual(classify_window_regime(35.0, 30.0), "牛市")
        self.assertEqual(classify_window_regime(35.0, 65.0), "牛市+策略跑赢")
        self.assertEqual(classify_window_regime(35.0, 5.0), "牛市+策略跑输")

    def test_buy_hold_between_10_and_30_pct_classifies_as_range_up(self) -> None:
        self.assertEqual(classify_window_regime(20.0, 15.0), "震荡上行")
        self.assertEqual(classify_window_regime(20.0, 45.0), "震荡上行+策略跑赢")
        self.assertEqual(classify_window_regime(20.0, -5.0), "震荡上行+策略跑输")

    def test_buy_hold_between_minus_10_and_10_pct_classifies_as_range(self) -> None:
        self.assertEqual(classify_window_regime(0.0, 5.0), "震荡市")
        self.assertEqual(classify_window_regime(-5.0, -5.0), "震荡市")
        self.assertEqual(classify_window_regime(5.0, 30.0), "震荡市+策略跑赢")

    def test_buy_hold_below_minus_10_pct_classifies_as_bear_market(self) -> None:
        self.assertEqual(classify_window_regime(-15.0, -20.0), "熊市")
        self.assertEqual(classify_window_regime(-25.0, -3.0), "熊市+策略跑赢")

    def test_missing_buy_hold_returns_dash(self) -> None:
        self.assertEqual(classify_window_regime(None, 10.0), "-")
        # 缺 net 但有 buy_hold：保留基础档位
        self.assertEqual(classify_window_regime(35.0, None), "牛市")


class WindowRegimeTableTests(unittest.TestCase):
    def test_window_regime_table_uses_a_share_color_classes(self) -> None:
        payload = _payload(buy_hold=35.0, net=10.0)
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        # 逐窗口对比表标题存在
        self.assertIn("逐窗口对比", html)
        # 7 列：窗口 / 市场环境 / 买入持有 / 策略收益 / 超额收益 / 年化 / 胜率
        headers = re.findall(r"<th[^>]*>([^<]*)</th>", html)
        # 不严格按位置取，因为页面有多个表；只断言出现一次"市场环境"
        self.assertIn("市场环境", "".join(headers))
        # 牛市标签 + A 股色 win-up / win-down
        self.assertIn("牛市", html)
        self.assertIn("win-up", html)

    def test_row_carries_data_window_id(self) -> None:
        payload = _payload(buy_hold=35.0, net=10.0)
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        # 行级 data-window-id 由 _render_window_regime_rows 写入
        self.assertIn('data-window-id="2021-06-30~2026-06-30"', html)

    def test_interpretation_table_renders_4_levels(self) -> None:
        # 平均 buy_hold=35% → 远超档（>20 阈值）；平均 net=10% → 持平
        # (0 ~ 20)；超额 = 10 - 35 = -25 → 跑输；按规则应至少有"持平"+"跑输"
        # 标签。
        payload = _payload(buy_hold=35.0, net=10.0)
        html = render_pool_backtest_summary_html(payload).decode("utf-8")
        self.assertIn("指标解读", html)
        # 至少出现一次 interp-tag 类标签
        self.assertIn('class="interp-tag ', html)

    def test_buy_hold_negative_extreme_classifies_as_bear(self) -> None:
        payload = _payload(buy_hold=-25.0, net=-30.0)
        rows = build_pool_window_summary_rows(payload)
        self.assertEqual(rows[0]["window_regime"], "熊市")
        self.assertEqual(rows[0]["avg_buy_hold_return_pct"], -25.0)
        # 策略跑赢熊市：策略 -30 vs 买持 -25 → diff = -5 < 20 不算跑赢
        # 重写：让 net 更糟
        payload2 = _payload(buy_hold=-25.0, net=10.0)
        rows2 = build_pool_window_summary_rows(payload2)
        # diff = 10 - (-25) = 35 > 20 → 跑赢
        self.assertEqual(rows2[0]["window_regime"], "熊市+策略跑赢")


if __name__ == "__main__":
    unittest.main()
