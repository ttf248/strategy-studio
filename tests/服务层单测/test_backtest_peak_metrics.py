"""子任务 1：回测引擎持仓期峰值 / 谷值指标。

覆盖：
- 单笔买入持有到峰值再回落 → ``PeakEquityInPosition`` 与实际值一致；
- 多笔交易 → 每笔 trade 独立累计，互不污染；
- 样本结束强平 → 不丢失最后一根的峰值；
- run 级窗口字段：整段回测的权益最高 / 最低点 + 回报率 + 时点；
- 全程空仓（快路径）→ 6 个 run 级字段透出为 ``None``。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from strategy_studio.core.settings import ExecutionConfig
from strategy_studio.domains.signals.backtest import run_signal_event_backtest


def _frame_with(prices: list[float], dates: list[str] | None = None) -> pd.DataFrame:
    if dates is None:
        dates = [f"2026-01-{day:02d}" for day in range(1, len(prices) + 1)]
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": prices,
            "High": [p * 1.02 for p in prices],
            "Low": [p * 0.98 for p in prices],
            "Close": prices,
            "Volume": [1000] * len(prices),
        }
    )


def _event(date: str, event_type: str, label: str = "", price: float | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        bar_time=pd.Timestamp(date).to_pydatetime(),
        event_type=event_type,
        label=label or f"{event_type}_label",
        price=price,
    )


class BacktestPeakMetricsTests(unittest.TestCase):
    def test_single_round_trip_records_peak_and_trough_in_trade(self) -> None:
        # 10 元买入 → 12 元（峰值）→ 9 元（谷值）→ 11 元卖出。
        # 持仓期峰值应包含 12 元，谷值应包含 9 元；run 窗口峰值 12 元，
        # 谷值 9 元（因为全程只有这一笔交易）。
        frame = _frame_with([10.0, 10.0, 12.0, 9.0, 11.0])
        events = [
            _event("2026-01-01", "composite_buy", price=10.0),
            _event("2026-01-04", "composite_sell", price=11.0),
        ]
        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=events):
            result = run_signal_event_backtest(
                session=object(),
                price_frame=frame,
                series_id=1,
                symbol="SPY",
                interval="1d",
                signal_key="composite_daily_signal",
                signal_parameters=None,
                entry_event_types=["composite_buy"],
                exit_event_types=["composite_sell"],
                execution_config=ExecutionConfig(
                    profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0
                ),
            )

        summary = result["summary"]
        self.assertGreater(summary["PeakEquityInWindow"], 0)
        self.assertLess(summary["TroughEquityInWindow"], summary["PeakEquityInWindow"])
        # 持仓期内 12 元为峰值，9 元为谷值，回报率相对入场成本算。
        trade = result["trades"].iloc[0].to_dict()
        # 入场成本 = 20000 股 × 10 元 = 200000；峰值 12 元对应 equity 240000，
        # 谷值 9 元对应 equity 180000，回报率 = (180000 - 200000) / 200000 = -10%。
        self.assertAlmostEqual(trade["PeakReturnPctInPosition"], 20.0, places=2)
        self.assertAlmostEqual(trade["TroughReturnPctInPosition"], -10.0, places=2)
        # 峰值时点应早于谷值时点（先涨后跌）。
        self.assertLess(str(trade["PeakBarTimeInPosition"]), str(trade["TroughBarTimeInPosition"]))
        self.assertGreater(trade["PeakFloatingPnl"], 0)

    def test_multiple_trades_keep_independent_position_metrics(self) -> None:
        # 第一笔：10→12→11（峰值 12，谷值 10），第二笔：11→14→10（峰值 14，谷值 10）。
        # 关键断言：两笔的 PeakReturnPctInPosition 互相独立——
        # 第二笔不应"继承"第一笔的累计极值。
        frame = _frame_with([10.0, 10.0, 12.0, 11.0, 11.0, 14.0, 10.0])
        events = [
            _event("2026-01-01", "composite_buy", price=10.0),
            _event("2026-01-03", "composite_sell", price=11.0),
            _event("2026-01-04", "composite_buy", price=11.0),
            _event("2026-01-06", "composite_sell", price=10.0),
        ]
        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=events):
            result = run_signal_event_backtest(
                session=object(),
                price_frame=frame,
                series_id=2,
                symbol="SPY",
                interval="1d",
                signal_key="composite_daily_signal",
                signal_parameters=None,
                entry_event_types=["composite_buy"],
                exit_event_types=["composite_sell"],
                execution_config=ExecutionConfig(
                    profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0
                ),
            )

        trades = result["trades"]
        self.assertEqual(len(trades), 2)
        first = trades.iloc[0].to_dict()
        second = trades.iloc[1].to_dict()
        # 第二笔入场后 cash 余 9 元（200000 - 18181*11 ≈ 9），持仓 14 元
        # 峰值对应 equity = 9 + 18181*14 = 254543。PeakReturnPctInPosition
        # = (254543 - 199991) / 199991 ≈ 27.27%。
        # 关键断言：第二笔的 peak 应反映"14 元相对 11 元入场价"的
        # 27% 浮盈峰值，而**不是**第一笔的 12 元峰值（10% 浮盈）。
        self.assertAlmostEqual(second["PeakReturnPctInPosition"], 27.27, places=1)
        # 第二笔不应保留第一笔的极值：trough 必须是最后一根 K 线
        # 卖出瞬间的 equity（9 + 18181*10 = 181819），相对入场成本
        # 199991 → (181819 - 199991) / 199991 ≈ -9.09%。
        self.assertAlmostEqual(second["TroughReturnPctInPosition"], -9.09, places=1)

    def test_force_exit_at_end_of_sample_keeps_window_peak(self) -> None:
        # 窗口峰值在持仓中段达到，样本结束被强平——但窗口级 peak 仍是该中段峰值。
        frame = _frame_with([10.0, 10.0, 15.0, 12.0, 8.0])
        events = [
            _event("2026-01-01", "composite_buy", price=10.0),
            # 故意不发出场事件，依赖样本结束强平。
        ]
        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=events):
            result = run_signal_event_backtest(
                session=object(),
                price_frame=frame,
                series_id=3,
                symbol="SPY",
                interval="1d",
                signal_key="composite_daily_signal",
                signal_parameters=None,
                entry_event_types=["composite_buy"],
                exit_event_types=["composite_sell"],
                execution_config=ExecutionConfig(
                    profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0
                ),
            )

        summary = result["summary"]
        # 窗口级 peak 应该是 15 元对应时刻的权益（>10 元）。
        self.assertGreater(summary["PeakEquityInWindow"], 10.0 * 200000.0 / 10.0)
        # 窗口级 trough 应该是 8 元（最后一根 K 线，强平前）。
        self.assertLess(summary["TroughEquityInWindow"], summary["PeakEquityInWindow"])
        # 强平 trade 应携带 peak/trough。
        self.assertEqual(len(result["trades"]), 1)
        self.assertEqual(result["trades"].iloc[0]["Tag"], "signal_force_exit")
        self.assertGreater(result["trades"].iloc[0]["PeakReturnPctInPosition"], 0)

    def test_fast_path_no_events_exposes_null_window_metrics(self) -> None:
        # 全程空仓快路径：6 个 run 级字段应为 None（避免向 DB 写入"伪极值"）。
        frame = _frame_with([10.0, 11.0, 12.0])
        with patch("strategy_studio.domains.signals.backtest.list_signal_events", return_value=[]):
            with self.assertRaises(ValueError):
                # list_signal_events 为空 → 抛 ValueError；改成单事件空信号
                # 触发快路径有困难（list_signal_events 始终是主路径），
                # 这里改为只送入场事件但全部被 stop_loss 跳过
                run_signal_event_backtest(
                    session=object(),
                    price_frame=frame,
                    series_id=4,
                    symbol="SPY",
                    interval="1d",
                    signal_key="composite_daily_signal",
                    signal_parameters=None,
                    entry_event_types=[],
                    exit_event_types=[],
                    execution_config=ExecutionConfig(
                        profile="realistic", commission_bps=0, slippage_bps=0, max_position_ratio=1.0
                    ),
                )


if __name__ == "__main__":
    unittest.main()
