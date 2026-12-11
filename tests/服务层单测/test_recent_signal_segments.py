from __future__ import annotations

"""信号闭环筛选与方案接口单测。

覆盖：
- 时间窗口优先级（年份优先 vs days 截断）
- 方向筛选规范化（all / buy / sell，非法值抛错）
- summary 三个累计字段（sum_positive / sum_negative / expectancy）
- 方案仓储同名覆盖语义
- date filter 严格按 start_time 落地（回归测试，修复 signals 页面筛选器
  对进行中段失效的 bug）
"""

import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from strategy_studio.domains.signals.segment_queries import fetch_recent_signal_segment_trade_records, fetch_recent_signal_segments
from strategy_studio.domains.signals.equity_queries import _resolve_equity_point_bucket_days
from strategy_studio.domains.signals.equity_calculation import _build_signal_equity_curve, _downsample_equity_points
from strategy_studio.domains.signals.segment_statistics import _build_recent_signal_segment_summary, _build_long_trade_amount_summaries, _build_symbol_asset_delta_map, _single_asset_delta_summary, _build_trade_records, _delta_amount, _filter_items_by_capital_limit, _sort_recent_signal_segments
from strategy_studio.domains.signals.query_parameters import _normalize_recent_segment_direction, _normalize_recent_segment_sort, _resolve_recent_segment_time_window

from sqlalchemy import event


def _fetch_signal_segment_summary(**kwargs):
    return fetch_recent_signal_segments(
        **kwargs,
        page=1,
        page_size=1,
        include_summary=True,
        force_full_fetch=True,
    )


def _make_sqlite_session_factory():
    """构造 SQLite 内存会话工厂，绕开 PostgreSQL 依赖。

    复用 ``strategy_studio.persistence.engine.Base`` 的全部表结构；将
    ``JSONB`` 列降级为 ``JSON`` 以匹配 SQLite 语法，确保无 PG 环境
    （本地开发 / CI 缺失数据库）也能跑这套单测。
    """

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from strategy_studio.persistence import models  # noqa: F401
    from strategy_studio.persistence.engine import Base

    engine = create_engine("sqlite:///:memory:", future=True)
    for table in Base.metadata.tables.values():
        for col in table.columns:
            col_type = str(col.type).lower()
            if "jsonb" in col_type:
                from sqlalchemy import JSON
                col.type = JSON()

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


class RecentSegmentTimeWindowTests(unittest.TestCase):
    def test_year_window_overrides_days(self) -> None:
        window = _resolve_recent_segment_time_window(days=60, start_year=2023, end_year=2025)
        self.assertEqual(window["mode"], "year_range")
        self.assertEqual(window["cutoff_start"], datetime(2023, 1, 1))
        self.assertEqual(window["cutoff_end"], datetime(2026, 1, 1))
        self.assertEqual(window["label"], {"start_year": 2023, "end_year": 2025})

    def test_only_start_year_uses_single_year(self) -> None:
        window = _resolve_recent_segment_time_window(days=60, start_year=2024, end_year=None)
        self.assertEqual(window["mode"], "year_range")
        self.assertEqual(window["label"], {"start_year": 2024, "end_year": 2024})

    def test_only_end_year_uses_single_year(self) -> None:
        window = _resolve_recent_segment_time_window(days=60, start_year=None, end_year=2025)
        self.assertEqual(window["mode"], "year_range")
        self.assertEqual(window["label"], {"start_year": 2025, "end_year": 2025})

    def test_no_year_falls_back_to_days(self) -> None:
        window = _resolve_recent_segment_time_window(days=30, start_year=None, end_year=None)
        self.assertEqual(window["mode"], "rolling_days")
        self.assertEqual(window["label"], {"days": 30})

    def test_end_year_before_start_year_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "结束年份"):
            _resolve_recent_segment_time_window(days=60, start_year=2025, end_year=2024)

    def test_future_year_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "开始年份不能晚于"):
            _resolve_recent_segment_time_window(days=60, start_year=2099, end_year=None)

    def test_rolling_days_supports_multi_year_window(self) -> None:
        """signals 工具栏新增 1/3/5/10 年选项：days 上限放宽到 3650 之后
        需要原样回传，不再被静默截断到 365。
        """

        window = _resolve_recent_segment_time_window(
            days=1825, start_year=None, end_year=None
        )
        self.assertEqual(window["mode"], "rolling_days")
        self.assertEqual(window["label"], {"days": 1825})

    def test_rolling_days_above_ceiling_is_capped(self) -> None:
        """超过 3650 天仍按上限截断，避免 ``pd.Timedelta`` / SQL 范围爆炸。"""

        window = _resolve_recent_segment_time_window(
            days=4000, start_year=None, end_year=None
        )
        self.assertEqual(window["label"], {"days": 3650})

    def test_date_range_window_endpoints_are_end_exclusive(self) -> None:
        """start_date / end_date 给定时走 date_range 分支，端点为
        ``[start_date, end_date + 1 day)``，覆盖 end_date 当天的闭环。"""

        window = _resolve_recent_segment_time_window(
            days=60, start_year=None, end_year=None,
            start_date="2023-06-01", end_date="2024-06-30",
        )
        self.assertEqual(window["mode"], "date_range")
        self.assertEqual(window["cutoff_start"], datetime(2023, 6, 1))
        # 右端开区间：end_date 6 月 30 日的 23:59:59 段仍要落入；扩到 7 月 1 日 0 点。
        self.assertEqual(window["cutoff_end"], datetime(2024, 7, 1))
        self.assertEqual(
            window["label"],
            {"start_date": "2023-06-01", "end_date": "2024-06-30"},
        )

    def test_date_range_overrides_year_and_days(self) -> None:
        """date 参数优先级最高：同时给 start_date / start_year / days 时
        date_range 生效，year 和 days 被忽略。"""

        window = _resolve_recent_segment_time_window(
            days=1825, start_year=2020, end_year=2025,
            start_date="2024-01-01", end_date="2024-12-31",
        )
        self.assertEqual(window["mode"], "date_range")
        self.assertEqual(window["label"]["start_date"], "2024-01-01")
        self.assertNotIn("start_year", window["label"])

    def test_date_range_only_start_date_collapses_to_single_day(self) -> None:
        """只给 start_date 时与 year_range「单年窗口」语义保持一致：
        end_date 默认等于 start_date，形成单日窗口；用户后续可单独调整一端。"""

        window = _resolve_recent_segment_time_window(
            days=60, start_year=None, end_year=None,
            start_date="2024-01-15",
        )
        self.assertEqual(window["mode"], "date_range")
        self.assertEqual(window["label"]["start_date"], "2024-01-15")
        self.assertEqual(window["label"]["end_date"], "2024-01-15")
        # 右端开区间仍是 end_date + 1 day
        self.assertEqual(window["cutoff_end"], datetime(2024, 1, 16))

    def test_date_range_rejects_invalid_format(self) -> None:
        with self.assertRaisesRegex(ValueError, "开始日期格式错误"):
            _resolve_recent_segment_time_window(
                days=60, start_year=None, end_year=None,
                start_date="2024/01/01",
            )
        with self.assertRaisesRegex(ValueError, "结束日期格式错误"):
            _resolve_recent_segment_time_window(
                days=60, start_year=None, end_year=None,
                end_date="not-a-date",
            )

    def test_date_range_rejects_future_start_date(self) -> None:
        with self.assertRaisesRegex(ValueError, "开始日期不能晚于今天"):
            _resolve_recent_segment_time_window(
                days=60, start_year=None, end_year=None,
                start_date="2999-01-01",
            )

    def test_date_range_rejects_start_after_end(self) -> None:
        with self.assertRaisesRegex(ValueError, "不能早于开始日期"):
            _resolve_recent_segment_time_window(
                days=60, start_year=None, end_year=None,
                start_date="2024-06-30", end_date="2024-01-01",
            )


class RecentSegmentDirectionTests(unittest.TestCase):
    def test_default_is_all(self) -> None:
        self.assertEqual(_normalize_recent_segment_direction(None), "all")
        self.assertEqual(_normalize_recent_segment_direction(""), "all")
        self.assertEqual(_normalize_recent_segment_direction("all"), "all")

    def test_buy_and_sell_aliases(self) -> None:
        self.assertEqual(_normalize_recent_segment_direction("buy"), "buy")
        self.assertEqual(_normalize_recent_segment_direction("long"), "buy")
        self.assertEqual(_normalize_recent_segment_direction("sell"), "sell")
        self.assertEqual(_normalize_recent_segment_direction("short"), "sell")

    def test_invalid_direction_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "不支持的方向"):
            _normalize_recent_segment_direction("xx")


class RecentSegmentSortTests(unittest.TestCase):
    def test_default_sort_is_latest_closed_loop_first(self) -> None:
        self.assertEqual(_normalize_recent_segment_sort(None, None), ("start_time", "desc"))

    def test_closed_loop_interval_sort_descends_by_start_time(self) -> None:
        items = [
            {"segment_id": 1, "start_time": "2026-01-05 00:00:00"},
            {"segment_id": 2, "start_time": "2026-06-28 00:00:00"},
            {"segment_id": 3, "start_time": "2026-03-10 00:00:00"},
        ]

        sorted_items = _sort_recent_signal_segments(items, sort_by="start_time", sort_order="desc")

        self.assertEqual([item["segment_id"] for item in sorted_items], [2, 3, 1])

    def test_sort_uses_symbol_summary_and_keeps_missing_values_last(self) -> None:
        items = [
            {"segment_id": 3, "symbol": "MISSING"},
            {"segment_id": 2, "symbol": "LOW"},
            {"segment_id": 1, "symbol": "HIGH"},
        ]
        summaries = {
            "LOW": {"win_rate_pct": 25.0},
            "HIGH": {"win_rate_pct": 75.0},
        }

        sorted_items = _sort_recent_signal_segments(
            items,
            sort_by="win_rate",
            sort_order="desc",
            symbol_summaries=summaries,
        )

        self.assertEqual([item["symbol"] for item in sorted_items], ["HIGH", "LOW", "MISSING"])

    def test_sort_uses_segment_id_as_stable_tiebreaker(self) -> None:
        items = [
            {"segment_id": 2, "direction_return": 0.1},
            {"segment_id": 1, "direction_return": 0.1},
        ]

        sorted_items = _sort_recent_signal_segments(items, sort_by="direction_return", sort_order="desc")

        self.assertEqual([item["segment_id"] for item in sorted_items], [1, 2])


class RecentSegmentSummaryTests(unittest.TestCase):
    def test_expectancy_sums_positive_and_negative(self) -> None:
        items = [
            {"direction_return": 0.10, "signal_status": 0, "is_win": True, "holding_days": 10},
            {"direction_return": 0.05, "signal_status": 0, "is_win": True, "holding_days": 20},
            {"direction_return": -0.03, "signal_status": 0, "is_win": False, "holding_days": 5},
            {"direction_return": -0.02, "signal_status": 0, "is_win": False, "holding_days": 5},
            {"direction_return": 0.0, "signal_status": 1, "is_win": False, "holding_days": 1},
        ]
        summary = _build_recent_signal_segment_summary(items)
        self.assertEqual(summary["sum_positive_return"], 0.15)
        self.assertEqual(summary["sum_negative_return"], -0.05)
        self.assertEqual(summary["avg_win_return"], 0.075)
        self.assertEqual(summary["avg_loss_return"], -0.025)
        self.assertEqual(summary["expectancy"], 0.02)
        self.assertEqual(summary["annualized_direction_return"], 0.890244)
        self.assertEqual(summary["profit_factor"], 3.0)
        # 已闭合 vs 进行中按 status 区分，不影响累计
        self.assertEqual(summary["closed_count"], 4)
        self.assertEqual(summary["open_count"], 1)

    def test_empty_summary_returns_null_accumulators(self) -> None:
        summary = _build_recent_signal_segment_summary([])
        self.assertIsNone(summary["expectancy"])
        self.assertIsNone(summary["sum_positive_return"])
        self.assertIsNone(summary["sum_negative_return"])
        self.assertEqual(summary["segment_count"], 0)

    def test_summary_counts_signal_segments_by_start_year(self) -> None:
        items = [
            {"start_time": "2024-01-02 00:00:00"},
            {"start_time": "2024-12-31 00:00:00"},
            {"start_time": "2025-01-03 00:00:00"},
            {"start_time": None},
        ]

        summary = _build_recent_signal_segment_summary(items)

        self.assertEqual(
            summary["segment_count_by_year"],
            [{"year": 2024, "count": 2}, {"year": 2025, "count": 1}],
        )

    def test_summary_builds_long_only_amount_and_minimum_capital_buckets(self) -> None:
        items = [
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2026-01-01 00:00:00",
                "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0,
                "end_price": 12.0,
                "currency": "USD",
                "market": "US",
                "direction_return": 0.20,
                "is_win": True,
            },
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2026-01-11 00:00:00",
                "end_time": "2026-01-12 00:00:00",
                "start_price": 20.0,
                "end_price": 18.0,
                "currency": "USD",
                "market": "US",
                "direction_return": -0.10,
                "is_win": False,
            },
            {
                "signal": 1,
                "signal_status": 1,
                "start_time": "2026-01-13 00:00:00",
                "end_time": "",
                "start_price": 30.0,
                "end_price": 33.0,
                "currency": "USD",
                "market": "US",
                "direction_return": 0.10,
                "is_win": True,
            },
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2026-01-01 00:00:00",
                "end_time": "2026-01-20 00:00:00",
                "start_price": 5.0,
                "end_price": 6.0,
                "currency": "HKD",
                "market": "HK",
                "direction_return": 0.20,
                "is_win": True,
            },
            {
                "signal": 0,
                "signal_status": 0,
                "start_time": "2026-01-02 00:00:00",
                "end_time": "2026-01-03 00:00:00",
                "start_price": 40.0,
                "end_price": 35.0,
                "currency": "USD",
                "market": "US",
                "direction_return": 0.125,
                "is_win": True,
            },
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2026-01-05 00:00:00",
                "end_time": "2026-01-06 00:00:00",
                "start_price": 7.0,
                "end_price": 8.0,
                "market": "CN",
                "direction_return": 0.142857,
                "is_win": True,
            },
        ]

        summary = _build_recent_signal_segment_summary(items)

        usd_delta = summary["asset_delta_by_currency"]["USD"]
        self.assertEqual(usd_delta["segment_count"], 3)
        self.assertEqual(usd_delta["invested_amount"], 30000.0)
        self.assertEqual(usd_delta["exit_or_mark_amount"], 32000.0)
        self.assertEqual(usd_delta["delta_amount"], 2000.0)

        usd_capital = summary["minimum_capital_by_currency"]["USD"]
        self.assertEqual(usd_capital["segment_count"], 3)
        self.assertEqual(usd_capital["minimum_capital"], 10000.0)
        self.assertEqual(usd_capital["gross_buy_amount"], 30000.0)
        self.assertEqual(usd_capital["gross_sell_amount"], 21000.0)
        self.assertEqual(usd_capital["open_position_cost"], 10000.0)
        self.assertEqual(usd_capital["return_pct"], 0.2)
        self.assertIsNone(usd_capital["annualized_return_pct"])

        hkd_delta = summary["asset_delta_by_currency"]["HKD"]
        self.assertEqual(hkd_delta["delta_amount"], 2000.0)
        hkd_capital = summary["minimum_capital_by_currency"]["HKD"]
        self.assertEqual(hkd_capital["minimum_capital"], 10000.0)
        self.assertEqual(hkd_capital["return_pct"], 0.2)
        self.assertIsNone(hkd_capital["annualized_return_pct"])

        self.assertEqual(summary["asset_delta_by_currency"]["CNY"]["delta_amount"], 1428.57)
        cny_capital = summary["minimum_capital_by_currency"]["CNY"]
        self.assertEqual(cny_capital["minimum_capital"], 10000.0)
        self.assertAlmostEqual(cny_capital["return_pct"], 0.142857, places=6)
        self.assertIsNone(cny_capital["annualized_return_pct"])

    def test_amount_annualized_return_uses_filter_window_and_exposes_yearly_details(self) -> None:
        items = [
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2024-01-01 00:00:00",
                "end_time": "2024-01-10 00:00:00",
                "start_price": 10.0,
                "end_price": 12.0,
                "currency": "USD",
                "market": "US",
                "direction_return": 0.20,
                "is_win": True,
            },
            {
                "signal": 1,
                "signal_status": 0,
                "start_time": "2025-01-01 00:00:00",
                "end_time": "2025-01-10 00:00:00",
                "start_price": 20.0,
                "end_price": 25.0,
                "currency": "USD",
                "market": "US",
                "direction_return": 0.25,
                "is_win": True,
            },
        ]

        summary = _build_recent_signal_segment_summary(
            items,
            annualization_start_date=date(2024, 1, 1),
            annualization_end_date=date(2025, 12, 31),
        )
        bucket = summary["minimum_capital_by_currency"]["USD"]

        self.assertEqual(bucket["minimum_capital"], 10000.0)
        self.assertEqual(bucket["annualization_days"], 731)
        self.assertEqual(bucket["annualized_return_pct"], 0.224692)
        self.assertEqual(
            bucket["annualized_by_year"],
            [
                {
                    "year": 2024,
                    "days": 366,
                    "segment_count": 1,
                    "delta_amount": 2000.0,
                    "minimum_capital": 10000.0,
                    "annualized_return_pct": 0.199454,
                },
                {
                    "year": 2025,
                    "days": 365,
                    "segment_count": 1,
                    "delta_amount": 2500.0,
                    "minimum_capital": 10000.0,
                    "annualized_return_pct": 0.25,
                },
            ],
        )

    def test_optimized_symbol_asset_delta_matches_amount_bucket_contract(self) -> None:
        """单遍聚合优化必须保留旧的逐合约金额桶口径。"""

        items = [
            {
                "symbol": "AAA", "signal": 1, "signal_status": 0,
                "start_time": "2025-01-01 00:00:00", "end_time": "2025-01-03 00:00:00",
                "start_price": 10.0, "end_price": 12.0, "currency": "USD", "market": "US",
            },
            {
                "symbol": "AAA", "signal": 1, "signal_status": 1,
                "start_time": "2025-01-04 00:00:00", "end_time": "",
                "start_price": 8.0, "end_price": 7.0, "currency": "USD", "market": "US",
            },
            {
                "symbol": "BBB", "signal": 1, "signal_status": 0,
                "start_time": "2025-01-02 00:00:00", "end_time": "2025-01-06 00:00:00",
                "start_price": 5.0, "end_price": 6.0, "currency": "HKD", "market": "HK",
            },
            {
                "symbol": "BBB", "signal": 0, "signal_status": 0,
                "start_time": "2025-01-05 00:00:00", "end_time": "2025-01-07 00:00:00",
                "start_price": 8.0, "end_price": 6.0, "currency": "HKD", "market": "HK",
            },
        ]
        expected = {}
        for symbol in {item["symbol"] for item in items}:
            symbol_items = [item for item in items if item["symbol"] == symbol]
            expected[symbol] = _single_asset_delta_summary(
                _build_long_trade_amount_summaries(symbol_items)[0]
            )

        self.assertEqual(_build_symbol_asset_delta_map(items), expected)

    def test_capital_limit_filters_items_basic(self) -> None:
        items = [
            {
                "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "direction_return": 0.20, "is_win": True,
            },
            {
                "signal": 1, "signal_status": 0,
                "start_time": "2026-01-02 00:00:00", "end_time": "2026-01-12 00:00:00",
                "start_price": 20.0, "end_price": 18.0,
                "currency": "USD", "market": "US",
                "direction_return": -0.10, "is_win": False,
            },
            {
                "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-20 00:00:00",
                "start_price": 5.0, "end_price": 6.0,
                "currency": "HKD", "market": "HK",
                "direction_return": 0.20, "is_win": True,
            },
        ]
        # 每段研究本金 10000：重叠的第二段资金不足。
        filtered, exc_count, exc_by_cur = _filter_items_by_capital_limit(
            items, {"US": 10000},
        )
        self.assertEqual(exc_count, 1)
        self.assertEqual(len(filtered), 2)
        self.assertIn("USD", exc_by_cur)
        self.assertEqual(exc_by_cur["USD"]["excluded_count"], 1)
        # 第二段研究盈亏 = 10000 * (18/20 - 1) = -1000
        self.assertEqual(exc_by_cur["USD"]["excluded_delta_amount"], -1000.0)
        # HK trade has no limit, should remain
        self.assertTrue(any(item.get("currency") == "HKD" for item in filtered))

    def test_capital_limit_no_limit_all_passed(self) -> None:
        items = [
            {
                "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "direction_return": 0.20, "is_win": True,
            },
        ]
        filtered, exc_count, exc_by_cur = _filter_items_by_capital_limit(items, {})
        self.assertEqual(exc_count, 0)
        self.assertEqual(len(filtered), 1)

    def test_capital_limit_skip_non_long(self) -> None:
        items = [
            {
                "signal": 0, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "direction_return": -0.20, "is_win": True,
            },
        ]
        # Short trade should always pass regardless of limit
        filtered, exc_count, exc_by_cur = _filter_items_by_capital_limit(items, {"US": 1.0})
        self.assertEqual(exc_count, 0)
        self.assertEqual(len(filtered), 1)

    def test_equity_curve_basic(self) -> None:
        items = [
            {
                "segment_id": 1, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "symbol": "AAPL", "name": "Apple", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.20, "is_win": True,
            },
            {
                "segment_id": 2, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-05 00:00:00", "end_time": "2026-01-15 00:00:00",
                "start_price": 20.0, "end_price": 18.0,
                "currency": "USD", "market": "US",
                "symbol": "MSFT", "name": "Microsoft", "direction": "buy", "direction_label": "做多",
                "direction_return": -0.10, "is_win": False,
            },
        ]
        curve, open_positions = _build_signal_equity_curve(items)
        self.assertEqual(len(curve), 4)  # 2 entries + 2 exits
        # 首次入场时各币种研究收益为零。
        self.assertEqual(curve[0]["time"], "2026-01-01 00:00:00")
        self.assertEqual(curve[0]["equity_returns"]["USD"], 0.0)
        # active_count / active_symbols 不再写入 response（前端未消费，省 ~37ms）
        self.assertNotIn("active_count", curve[0])
        self.assertNotIn("active_symbols", curve[0])
        # entries_here / exits_here：hover 详情字段
        self.assertIn("exits_here", curve[0])
        self.assertIn("entries_here", curve[0])
        # First exit (AAPL): cumulative return = 20%
        self.assertEqual(curve[2]["equity_returns"]["USD"], 10.0)
        self.assertEqual(len(curve[2]["exits_here"]), 1)
        self.assertEqual(curve[2]["exits_here"][0]["symbol"], "AAPL")
        # exits_here 现在含完整合约字段供 tooltip 展示
        self.assertEqual(curve[2]["exits_here"][0]["direction"], "buy")
        self.assertEqual(curve[2]["exits_here"][0]["start_price"], 10.0)
        self.assertEqual(curve[2]["exits_here"][0]["end_price"], 12.0)
        self.assertEqual(curve[2]["exits_here"][0]["holding_days"], 9)
        self.assertEqual(curve[2]["exits_here"][0]["direction_return"], 0.20)
        # AAPL delta: (12 - 10) * 100 = 200
        self.assertEqual(curve[2]["exits_here"][0]["delta_amount"], 2000.0)
        self.assertEqual(curve[2]["exits_here"][0]["currency"], "USD")
        # Second exit (MSFT): cumulative return = 20% + (-10%) = 10%
        self.assertEqual(curve[3]["equity_returns"]["USD"], 5.0)
        # MSFT delta: (18 - 20) * 100 = -200
        self.assertEqual(curve[3]["exits_here"][0]["delta_amount"], -1000.0)
        # 全部闭环，open_positions 应为空
        self.assertEqual(open_positions, [])

    def test_equity_curve_empty(self) -> None:
        curve, open_positions = _build_signal_equity_curve([])
        self.assertEqual(curve, [])
        self.assertEqual(open_positions, [])

    def test_resolve_equity_point_bucket_days(self) -> None:
        # <=3 年逐日；3~5 年每 3 天；>5 年每周
        self.assertEqual(_resolve_equity_point_bucket_days(0), 1)
        self.assertEqual(_resolve_equity_point_bucket_days(1095), 1)
        self.assertEqual(_resolve_equity_point_bucket_days(1096), 3)
        self.assertEqual(_resolve_equity_point_bucket_days(1826), 3)
        self.assertEqual(_resolve_equity_point_bucket_days(1827), 7)
        self.assertEqual(_resolve_equity_point_bucket_days(3650), 7)
        self.assertEqual(_resolve_equity_point_bucket_days(7300), 30)

    def test_downsample_equity_points_weekly_preserves_curve_and_counts(self) -> None:
        # 构造 3 个逐日点，落在同一周（周桶）；每点带若干开/平仓事件。
        def _entry(direction: str) -> dict:
            return {"symbol": "S", "name": "N", "direction": direction,
                    "direction_label": "做多" if direction == "buy" else "做空/避险",
                    "start_price": 10.0, "currency": "CNY"}

        def _exit(direction: str) -> dict:
            return {"symbol": "S", "name": "N", "direction": direction,
                    "direction_label": "做多" if direction == "buy" else "做空/避险",
                    "start_price": 10.0, "end_price": 11.0, "holding_days": 3,
                    "direction_return": 0.1, "delta_amount": 100.0, "currency": "CNY"}

        points = [
            {"time": "2026-01-05 00:00:00", "equity_returns": {"CNY": 1.0}, "equity_amounts": {"CNY": 100.0},
             "entries_here": [_entry("buy")] * 10, "exits_here": []},
            {"time": "2026-01-06 00:00:00", "equity_returns": {"CNY": 2.0}, "equity_amounts": {"CNY": 200.0},
             "entries_here": [], "exits_here": [_exit("buy")] * 3},
            {"time": "2026-01-07 00:00:00", "equity_returns": {"CNY": 3.5}, "equity_amounts": {"CNY": 350.0},
             "entries_here": [_entry("sell")], "exits_here": []},
        ]
        out = _downsample_equity_points(points, bucket_days=7, sample_cap=8)
        self.assertEqual(len(out), 1)  # 同一周合并成 1 个点
        pt = out[0]
        # 曲线值取桶内最后一天（累计值）
        self.assertEqual(pt["time"], "2026-01-07 00:00:00")
        self.assertEqual(pt["equity_returns"]["CNY"], 3.5)
        self.assertEqual(pt["equity_amounts"], {"CNY": 350.0})
        # 事件明细按 cap 截断
        self.assertEqual(len(pt["entries_here"]), 8)
        self.assertEqual(len(pt["exits_here"]), 3)
        # 计数保留真实总数（不受 cap 影响）
        self.assertEqual(pt["entries_count"], 11)
        self.assertEqual(pt["exits_count"], 3)
        # 热力图口径：buy = 做多开仓(10) + 做空开仓(0) + 平空(0)=10；
        # 另加 1 个做空开仓 → sell 侧；平多(3) → sell 侧。
        # buy_count = 做多开仓10 + 平空0 = 10；sell_count = 做空开仓1 + 平多3 = 4
        self.assertEqual(pt["buy_count"], 10)
        self.assertEqual(pt["sell_count"], 4)
        self.assertEqual(pt["buy_count"] + pt["sell_count"],
                         pt["entries_count"] + pt["exits_count"])

    def test_downsample_equity_points_daily_caps_events_only(self) -> None:
        # bucket_days=1：保持逐日点数，但仍截断单日事件明细并补计数。
        points = [
            {"time": "2026-01-05 00:00:00", "equity_returns": {"CNY": 1.0}, "equity_amounts": {"CNY": 100.0},
             "entries_here": [{"symbol": "S", "name": "N", "direction": "buy",
                               "direction_label": "做多", "start_price": 10.0, "currency": "CNY"}] * 20,
             "exits_here": []},
            {"time": "2026-01-06 00:00:00", "equity_returns": {"CNY": 2.0}, "equity_amounts": {"CNY": 200.0},
             "entries_here": [], "exits_here": []},
        ]
        out = _downsample_equity_points(points, bucket_days=1, sample_cap=8)
        self.assertEqual(len(out), 2)  # 逐日点数不变
        self.assertEqual(len(out[0]["entries_here"]), 8)  # 明细截断
        self.assertEqual(out[0]["entries_count"], 20)  # 计数保真
        self.assertEqual(out[0]["buy_count"], 20)

    def test_equity_curve_marks_active_positions_at_each_daily_close(self) -> None:
        items = [
            {
                "segment_id": 1, "series_id": 101, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-03 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "symbol": "AAPL", "name": "Apple", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.20, "is_win": True,
            },
            {
                "segment_id": 2, "series_id": 202, "signal": 1, "signal_status": 1,
                "start_time": "2026-01-02 00:00:00", "end_time": None,
                "start_price": 20.0, "end_price": 22.0, "latest_close": 22.0,
                "latest_date": "2026-01-03",
                "currency": "USD", "market": "US",
                "symbol": "MSFT", "name": "Microsoft", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.10, "is_win": True,
            },
        ]
        daily_closes = {
            101: [
                (datetime(2026, 1, 1), 10.0),
                (datetime(2026, 1, 2), 11.0),
                (datetime(2026, 1, 3), 12.0),
            ],
            202: [
                (datetime(2026, 1, 2), 20.0),
                (datetime(2026, 1, 3), 22.0),
            ],
        }

        curve, open_positions = _build_signal_equity_curve(items, daily_closes)

        self.assertEqual([point["time"] for point in curve], [
            "2026-01-01 00:00:00", "2026-01-02 00:00:00", "2026-01-03 00:00:00",
        ])
        # 1 月 2 日 AAPL 尚未卖出，但 +10% / +100 USD 浮盈已经进入曲线。
        self.assertEqual(curve[1]["equity_returns"]["USD"], 5.0)
        self.assertEqual(curve[1]["equity_amounts"]["USD"], 1000.0)
        self.assertEqual(curve[1]["entries_here"][0]["symbol"], "MSFT")
        # 1 月 3 日 AAPL 已实现 +200，MSFT 持仓浮盈 +200，合计 +400。
        self.assertEqual(curve[2]["equity_returns"]["USD"], 15.0)
        self.assertEqual(curve[2]["equity_amounts"]["USD"], 3000.0)
        self.assertEqual(curve[2]["exits_here"][0]["symbol"], "AAPL")
        self.assertEqual(open_positions[0]["symbol"], "MSFT")
        self.assertEqual(open_positions[0]["unrealized_amount"], 1000.0)

    def test_equity_curve_short_trade_delta(self) -> None:
        items = [
            {
                "segment_id": 1, "signal": 2, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 50.0, "end_price": 45.0,
                "currency": "USD", "market": "US",
                "symbol": "TSLA", "name": "Tesla", "direction": "sell", "direction_label": "做空",
                "direction_return": 0.10, "is_win": True,
            },
        ]
        curve, _ = _build_signal_equity_curve(items)
        self.assertEqual(len(curve), 2)
        # Short: delta = -(45 - 50) * 100 = 500
        self.assertEqual(curve[1]["exits_here"][0]["delta_amount"], 1000.0)
        self.assertEqual(curve[1]["exits_here"][0]["currency"], "USD")

    def test_equity_curve_amounts_align_with_summary_when_open_long_exists(self) -> None:
        items = [
            {
                "segment_id": 1, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "symbol": "AAPL", "name": "Apple", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.20, "is_win": True,
            },
            {
                "segment_id": 2, "signal": 1, "signal_status": 1,
                "start_time": "2026-01-05 00:00:00", "end_time": None,
                "start_price": 20.0, "end_price": 23.0,
                "currency": "USD", "market": "US",
                "latest_date": "2026-01-15",
                "symbol": "MSFT", "name": "Microsoft", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.15, "is_win": True,
            },
        ]
        summary = _build_recent_signal_segment_summary(items)
        curve, open_positions = _build_signal_equity_curve(items)
        self.assertEqual(summary["asset_delta_by_currency"]["USD"]["delta_amount"], 3500.0)
        self.assertEqual(curve[-1]["equity_amounts"]["USD"], 3500.0)
        self.assertEqual(curve[-1]["time"], "2026-01-15 00:00:00")
        # MSFT 未平仓，应出现在 open_positions top 1
        self.assertEqual(len(open_positions), 1)
        self.assertEqual(open_positions[0]["symbol"], "MSFT")
        self.assertEqual(open_positions[0]["mark_source"], "end_price")

    def test_equity_curve_amounts_ignore_short_for_kpi_alignment(self) -> None:
        items = [
            {
                "segment_id": 1, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "symbol": "AAPL", "name": "Apple", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.20, "is_win": True,
            },
            {
                "segment_id": 2, "signal": 2, "signal_status": 0,
                "start_time": "2026-01-03 00:00:00", "end_time": "2026-01-12 00:00:00",
                "start_price": 50.0, "end_price": 45.0,
                "currency": "USD", "market": "US",
                "symbol": "TSLA", "name": "Tesla", "direction": "sell", "direction_label": "做空",
                "direction_return": 0.10, "is_win": True,
            },
        ]
        summary = _build_recent_signal_segment_summary(items)
        curve, _ = _build_signal_equity_curve(items)
        self.assertEqual(summary["asset_delta_by_currency"]["USD"]["delta_amount"], 2000.0)
        self.assertEqual(curve[-1]["equity_amounts"]["USD"], 2000.0)

    def test_trade_records_basic(self) -> None:
        items = [
            {
                "segment_id": 1, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-10 00:00:00",
                "start_price": 10.0, "end_price": 12.0,
                "currency": "USD", "market": "US",
                "symbol": "AAPL", "name": "Apple", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.20,
            },
            {
                "segment_id": 2, "signal": 1, "signal_status": 0,
                "start_time": "2026-01-05 00:00:00", "end_time": "2026-01-15 00:00:00",
                "start_price": 20.0, "end_price": 18.0,
                "currency": "USD", "market": "US",
                "symbol": "MSFT", "name": "Microsoft", "direction": "buy", "direction_label": "做多",
                "direction_return": -0.10,
            },
            # open segment - should be excluded
            {
                "segment_id": 3, "signal": 1, "signal_status": 1,
                "start_time": "2026-01-01 00:00:00", "end_time": None,
                "start_price": 100.0, "end_price": None,
                "currency": "USD", "market": "US",
                "symbol": "GOOGL", "name": "Alphabet", "direction": "buy", "direction_label": "做多",
                "direction_return": 0.05,
            },
        ]
        records = _build_trade_records(items)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["symbol"], "AAPL")
        self.assertEqual(records[1]["symbol"], "MSFT")
        self.assertEqual(records[0]["entry_time"], "2026-01-01 00:00:00")
        self.assertEqual(records[0]["exit_time"], "2026-01-10 00:00:00")
        self.assertEqual(records[0]["direction_label"], "做多")
        # AAPL: 10000 * (12/10 - 1) = 2000
        self.assertEqual(records[0]["delta_amount"], 2000.0)
        self.assertEqual(records[0]["currency"], "USD")
        # MSFT: 10000 * (18/20 - 1) = -1000
        self.assertEqual(records[1]["delta_amount"], -1000.0)

    def test_trade_records_empty(self) -> None:
        self.assertEqual(_build_trade_records([]), [])

    def test_summary_builds_by_symbol_with_latest_segment_snapshot(self) -> None:
        items = [
            {
                "symbol": "510300.SS",
                "name": "沪深300ETF",
                "market": "CN",
                "market_label": "A股",
                "signal_key": "ema_cross_20_100",
                "signal_status": 0,
                "direction_return": 0.12,
                "is_win": True,
                "holding_days": 8,
                "max_gain": 0.15,
                "max_drawdown": -0.03,
                "start_time": "2026-06-01 00:00:00",
                "end_time": "2026-06-09 00:00:00",
                "direction": "buy",
                "direction_label": "做多",
                "entry_event_type": "golden_cross",
            },
            {
                "symbol": "510300.SS",
                "name": "沪深300ETF",
                "market": "CN",
                "market_label": "A股",
                "signal_key": "ema_cross_20_100",
                "signal_status": 1,
                "direction_return": None,
                "is_win": False,
                "holding_days": 3,
                "max_gain": 0.02,
                "max_drawdown": -0.01,
                "start_time": "2026-06-20 00:00:00",
                "end_time": "",
                "direction": "sell",
                "direction_label": "做空/避险",
                "entry_event_type": "death_cross",
            },
            {
                "symbol": "159915.SZ",
                "name": "创业板ETF",
                "market": "CN",
                "market_label": "A股",
                "signal_key": "ema_cross_20_100",
                "signal_status": 0,
                "direction_return": -0.05,
                "is_win": False,
                "holding_days": 5,
                "max_gain": 0.01,
                "max_drawdown": -0.07,
                "start_time": "2026-06-12 00:00:00",
                "end_time": "2026-06-17 00:00:00",
                "direction": "buy",
                "direction_label": "做多",
                "entry_event_type": "golden_cross",
            },
        ]
        summary = _build_recent_signal_segment_summary(items)
        by_symbol = summary["by_symbol"]
        self.assertIn("510300.SS", by_symbol)
        self.assertIn("159915.SZ", by_symbol)

        hs300 = by_symbol["510300.SS"]
        self.assertEqual(hs300["segment_count"], 2)
        self.assertEqual(hs300["closed_count"], 1)
        self.assertEqual(hs300["open_count"], 1)
        self.assertEqual(hs300["evaluable_count"], 1)
        self.assertEqual(hs300["win_count"], 1)
        self.assertEqual(hs300["win_rate_pct"], 100.0)
        self.assertEqual(hs300["avg_direction_return"], 0.12)
        self.assertEqual(hs300["annualized_direction_return"], 5.475)
        self.assertEqual(hs300["best_direction_return"], 0.12)
        self.assertEqual(hs300["worst_direction_return"], 0.12)
        self.assertEqual(hs300["sum_positive_return"], 0.12)
        self.assertEqual(hs300["sum_negative_return"], 0.0)
        self.assertEqual(hs300["avg_win_return"], 0.12)
        self.assertIsNone(hs300["avg_loss_return"])
        self.assertEqual(hs300["expectancy"], 0.12)
        self.assertIsNone(hs300["profit_factor"])
        self.assertEqual(hs300["avg_holding_days"], 5.5)
        self.assertEqual(hs300["avg_max_gain"], 0.085)
        self.assertEqual(hs300["avg_max_drawdown"], -0.02)
        self.assertEqual(hs300["latest_segment_start_time"], "2026-06-20 00:00:00")
        self.assertIsNone(hs300["latest_segment_end_time"])
        self.assertEqual(hs300["latest_signal_status"], 1)
        self.assertEqual(hs300["latest_direction"], "sell")
        self.assertEqual(hs300["latest_direction_label"], "做空/避险")
        self.assertEqual(hs300["latest_entry_event_type"], "death_cross")
        self.assertEqual(hs300["best_segment"]["direction_return"], 0.12)
        self.assertEqual(hs300["best_segment"]["start_time"], "2026-06-01 00:00:00")
        self.assertEqual(hs300["worst_segment"]["direction_return"], 0.12)
        self.assertEqual(hs300["worst_segment"]["start_time"], "2026-06-01 00:00:00")


class SignalFilterPresetRepositoryTests(unittest.TestCase):
    """对同名覆盖语义与最小 round-trip 行为做集成测试。

    使用 SQLite 内存库，与 ``RecentSegmentDateFilterTests`` 共享同一套
    会话工厂；这样在没有 PostgreSQL 的环境（本地 Windows / 缺失数据库
    服务的 CI runner）下也能跑，避免依赖真实 DB。
    """

    def test_upsert_overwrites_same_name_and_reports_overwritten(self) -> None:
        from strategy_studio.persistence.repositories.signal_filter_presets import (
            list_filter_presets,
            upsert_filter_preset,
            delete_filter_preset,
        )
        SessionLocal = _make_sqlite_session_factory()
        with SessionLocal() as session:
            first = upsert_filter_preset(session, name="美股趋势60天", payload={"days": 60})
            self.assertFalse(first["overwritten"])
            second = upsert_filter_preset(session, name="美股趋势60天", payload={"days": 30})
            self.assertTrue(second["overwritten"])
            self.assertEqual(second["id"], first["id"])
            self.assertEqual(second["payload"], {"days": 30})
            listed = list_filter_presets(session)
            self.assertEqual([item["name"] for item in listed], ["美股趋势60天"])
            delete_filter_preset(session, preset_id=first["id"])
            session.commit()


class RecentSegmentDateFilterTests(unittest.TestCase):
    """date filter 回归测试：rolling_days / year_range 都必须按
    ``start_time`` 严格过滤，对未闭合（``end_time IS NULL``）段同样生效。
    """

    def setUp(self) -> None:
        # 每个用例使用独立 SQLite 数据库；同步清理进程级 TTL，避免跨库命中。
        from strategy_studio.domains.signals.query_cache import invalidate_recent_segments_dataset_cache

        invalidate_recent_segments_dataset_cache()

    @staticmethod
    def _make_session_factory():
        """返回 ``SessionLocal``：复用模块级工厂，确保无 PostgreSQL
        依赖。调用方写入测试段后即可给 ``fetch_recent_signal_segments``
        当 session 用。"""

        return _make_sqlite_session_factory()

    def _seed(self, session_factory) -> None:
        from strategy_studio.persistence.models import (
            DataProvider,
            Instrument,
            MarketDataBar,
            MarketDataSeries,
            MarketDataSignalSegment,
        )

        provider = DataProvider(
            provider_key="yahoo",
            provider_name="Yahoo Finance",
            provider_type="market_data",
        )
        session_factory.add(provider)
        session_factory.flush()
        instrument = Instrument(
            symbol="688347.SS",
            exchange="SH",
            name="688347 测试品种",
            asset_type="etf",
        )
        session_factory.add(instrument)
        session_factory.flush()
        series = MarketDataSeries(
            instrument_id=instrument.id,
            provider_id=provider.id,
            interval="1d",
            market="CN",
            exchange="SH",
        )
        session_factory.add(series)
        session_factory.flush()

        # 4 个回归场景：
        #  - A: 100 天前开始，仍 open（end_time IS NULL）— 不应被 20 天窗口选中
        #  - B: 60 天前开始，已闭环                       — 不应被 20 天窗口选中
        #  - C: 10 天前开始，已闭环                       — 应被 20 天窗口选中
        #  - D: 3 天前开始，仍 open                       — 应被 20 天窗口选中
        reference_day = datetime.combine(datetime.now().date(), datetime.min.time())
        scenarios = [
            ("A-old-open", reference_day - timedelta(days=100), None, 1),
            ("B-old-closed", reference_day - timedelta(days=60), reference_day - timedelta(days=30), 0),
            ("C-recent-closed", reference_day - timedelta(days=10), reference_day - timedelta(days=2), 0),
            ("D-recent-open", reference_day - timedelta(days=3), None, 1),
        ]
        for label, start_time, end_time, status in scenarios:
            segment = MarketDataSignalSegment(
                series_id=series.id,
                signal_key="ema_cross_20_100",
                parameter_hash=f"hash-{label}",
                start_time=start_time,
                end_time=end_time,
                signal=1,
                start_price=100.0,
                end_price=110.0 if end_time else None,
                since_ret=0.10 if end_time else None,
                max_gain=0.10,
                max_time=start_time + timedelta(days=2),
                signal_status=status,
            )
            session_factory.add(segment)

        # 给 series 一个 last_bar_time，让 outer join 有可选项。
        session_factory.add(
            MarketDataBar(
                series_id=series.id,
                bar_time=reference_day,
                open=200.0,
                high=210.0,
                low=195.0,
                close=205.0,
                volume=1000,
            )
        )
        session_factory.commit()

    def test_rolling_days_filter_excludes_old_open_segments(self) -> None:
        """20 天窗口必须排除所有 start_time 距今 > 20 天的段，包括未闭合的。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            payload = fetch_recent_signal_segments(
                days=20,
                include_presets=False,
            )
            summary_payload = _fetch_signal_segment_summary(days=20)

        items = payload["items"]
        # 只有 10 天前和 3 天前的两条段应该返回
        self.assertEqual(len(items), 2)
        self.assertEqual(payload["count"], 2)
        symbols = sorted(item["symbol"] for item in items)
        self.assertEqual(symbols, ["688347.SS", "688347.SS"])
        # 留存的段必须是开始日期距今不超过 20 天的
        for item in items:
            start_day = datetime.fromisoformat(item["start_time"].split(" ")[0])
            self.assertLessEqual(
                (datetime(2026, 7, 2) - start_day).days,
                20,
                f"意外段：{item}",
            )
            details = item["calculation_details"]
            self.assertEqual(details["price_basis"], "AdjClose（分红及拆股复权收盘价）")
            self.assertEqual(details["direction_multiplier"], 1)
            self.assertEqual(details["max_gain"]["start_price"], 100.0)
            self.assertEqual(details["max_gain"]["extreme_price"], 110.0)
        self.assertEqual(summary_payload["summary"]["segment_count"], 2)
        self.assertEqual(summary_payload["summary"]["closed_count"], 1)
        self.assertEqual(summary_payload["summary"]["open_count"], 1)
        self.assertIn("CN", summary_payload["summary"]["by_market"])
        self.assertEqual(summary_payload["summary"]["by_market"]["CN"]["segment_count"], 2)

    def test_min_signal_count_filters_by_symbol_within_current_window(self) -> None:
        """信号出现次数按当前时间窗内同一 symbol 的 signal segment 数量过滤。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            matching = fetch_recent_signal_segments(
                days=30,
                min_signal_count=2,
                include_presets=False,
            )
            excluded = fetch_recent_signal_segments(
                days=30,
                min_signal_count=3,
                include_presets=False,
            )

        self.assertEqual(matching["count"], 2)
        self.assertEqual(excluded["count"], 0)

    def test_recent_segments_return_paginated_items_with_full_summary(self) -> None:
        """items 只返回当前页，count/summary 仍基于完整筛选结果。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

            from strategy_studio.persistence.models import (
                Instrument,
                MarketDataSeries,
                MarketDataSignalSegment,
            )

            instrument = session.query(Instrument).filter_by(symbol="688347.SS").one()
            series = session.query(MarketDataSeries).filter_by(instrument_id=instrument.id, interval="1d").one()
            session.add(
                MarketDataSignalSegment(
                    series_id=series.id,
                    signal_key="ema_cross_20_100",
                    parameter_hash="hash-extra-recent",
                    start_time=datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=5),
                    end_time=datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=4),
                    signal=1,
                    start_price=100.0,
                    end_price=109.0,
                    since_ret=0.09,
                    max_gain=0.09,
                    max_time=datetime(2026, 7, 2),
                    signal_status=0,
                )
            )
            session.commit()

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            payload = fetch_recent_signal_segments(
                days=20,
                page=2,
                page_size=2,
                include_presets=False,
            )
            summary_payload = _fetch_signal_segment_summary(days=20)

        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["total"], 3)
        self.assertEqual(payload["page"], 2)
        self.assertEqual(payload["page_size"], 2)
        self.assertEqual(payload["pages"], 2)
        self.assertEqual(summary_payload["summary"]["segment_count"], 3)
        self.assertEqual(summary_payload["summary"]["closed_count"], 2)
        self.assertEqual(summary_payload["summary"]["open_count"], 1)
        self.assertEqual(summary_payload["summary"]["by_market"]["CN"]["segment_count"], 3)

    def test_recent_segment_cache_isolated_by_page_for_calculation_details(self) -> None:
        """不同分页不能复用只回填了另一页明细的缓存数据。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            second_page = fetch_recent_signal_segments(
                days=20,
                page=2,
                page_size=1,
                include_presets=False,
            )
            first_page = fetch_recent_signal_segments(
                days=20,
                page=1,
                page_size=1,
                include_presets=False,
            )

        self.assertIsNotNone(second_page["items"][0]["calculation_details"])
        self.assertIsNotNone(first_page["items"][0]["calculation_details"])

    def test_trade_records_endpoint_like_service_returns_paginated_closed_records(self) -> None:
        """交易记录只返回已平仓段，并按服务端分页输出。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

            from strategy_studio.persistence.models import (
                Instrument,
                MarketDataSeries,
                MarketDataSignalSegment,
            )

            instrument = session.query(Instrument).filter_by(symbol="688347.SS").one()
            series = session.query(MarketDataSeries).filter_by(instrument_id=instrument.id, interval="1d").one()
            session.add(
                MarketDataSignalSegment(
                    series_id=series.id,
                    signal_key="ema_cross_20_100",
                    parameter_hash="hash-extra-closed",
                    start_time=datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=4),
                    end_time=datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=3),
                    signal=1,
                    start_price=100.0,
                    end_price=111.0,
                    since_ret=0.11,
                    max_gain=0.11,
                    max_time=datetime(2026, 6, 30),
                    signal_status=0,
                )
            )
            session.commit()

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            payload = fetch_recent_signal_segment_trade_records(
                days=20,
                page=2,
                page_size=1,
            )

        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["page"], 2)
        self.assertEqual(payload["page_size"], 1)
        self.assertEqual(payload["pages"], 2)
        self.assertEqual(len(payload["items"]), 1)
        expected_entry = datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=10)
        expected_exit = datetime.combine(datetime.now().date(), datetime.min.time()) - timedelta(days=2)
        self.assertEqual(payload["items"][0]["entry_time"], expected_entry.isoformat(sep=" "))
        self.assertEqual(payload["items"][0]["exit_time"], expected_exit.isoformat(sep=" "))

    def test_year_range_filter_excludes_segments_outside_window(self) -> None:
        """年份窗口同样按 start_time 严格过滤，未闭合段不在窗口内的必须排除。"""

        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

        # 选一个明显不覆盖任何测试段的窗口：所有测试段的 start_time 都在 2026 年，
        # 选 2024 年作为查询区间。
        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            payload = fetch_recent_signal_segments(
                days=20,
                start_year=datetime.now().year - 2,
                end_year=datetime.now().year - 2,
                include_presets=False,
            )

        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["count"], 0)

    def test_summary_exposes_all_time_symbol_rollup(self) -> None:
        SessionLocal = self._make_session_factory()
        with SessionLocal() as session:
            self._seed(session)

            from strategy_studio.persistence.models import (
                DataProvider,
                Instrument,
                MarketDataSeries,
                MarketDataSignalSegment,
            )

            provider = session.query(DataProvider).filter_by(provider_key="yahoo").one()
            instrument = session.query(Instrument).filter_by(symbol="510300.SS").one_or_none()
            if instrument is None:
                instrument = Instrument(
                    symbol="510300.SS",
                    exchange="SH",
                    name="沪深300ETF",
                    asset_type="etf",
                )
                session.add(instrument)
                session.flush()
                series = MarketDataSeries(
                    instrument_id=instrument.id,
                    provider_id=provider.id,
                    interval="1d",
                    market="CN",
                    exchange="SH",
                )
                session.add(series)
                session.flush()
            else:
                series = session.query(MarketDataSeries).filter_by(instrument_id=instrument.id, interval="1d").one()

            recent_start = datetime.combine(
                datetime.now().date() - timedelta(days=5), datetime.min.time()
            )
            historical_start = datetime.combine(
                datetime.now().date() - timedelta(days=120), datetime.min.time()
            )
            session.add_all([
                MarketDataSignalSegment(
                    series_id=series.id,
                    signal_key="merla_trend_sma_6_13",
                    parameter_hash="hash-510300-recent",
                    start_time=recent_start,
                    end_time=recent_start + timedelta(days=2),
                    signal=1,
                    start_price=100.0,
                    end_price=112.0,
                    since_ret=0.12,
                    max_gain=0.15,
                    max_time=recent_start + timedelta(days=1),
                    max_drawdown=-0.02,
                    max_drawdown_time=recent_start,
                    signal_status=0,
                ),
                MarketDataSignalSegment(
                    series_id=series.id,
                    signal_key="merla_trend_sma_6_13",
                    parameter_hash="hash-510300-history",
                    start_time=historical_start,
                    end_time=historical_start + timedelta(days=5),
                    signal=1,
                    start_price=100.0,
                    end_price=92.0,
                    since_ret=-0.08,
                    max_gain=0.03,
                    max_time=historical_start + timedelta(days=1),
                    max_drawdown=-0.10,
                    max_drawdown_time=historical_start + timedelta(days=4),
                    signal_status=0,
                ),
            ])
            session.commit()

        with (
            patch(
                "strategy_studio.domains.signals.segment_queries.open_session",
                side_effect=lambda: SessionLocal(),
            ),
            patch(
                "strategy_studio.domains.signals.segment_queries.ensure_fixed_symbol_pools",
                return_value={},
            ),
        ):
            payload = fetch_recent_signal_segments(
                days=20,
                signal_keys=["merla_trend_sma_6_13"],
                market="CN",
                include_presets=False,
            )
            summary_payload = _fetch_signal_segment_summary(
                days=20,
                signal_keys=["merla_trend_sma_6_13"],
                market="CN",
            )
            kline_summary_payload = _fetch_signal_segment_summary(
                signal_keys=["merla_trend_sma_6_13"],
                start_year=1970,
                end_year=2026,
                symbol="510300.SS",
            )

        current_summary = summary_payload["top_symbols"][0]
        page_summary = payload["page_symbol_summaries"]["510300.SS"]
        self.assertEqual(current_summary["segment_count"], 1)
        self.assertEqual(current_summary["win_count"], 1)
        self.assertEqual(kline_summary_payload["summary"]["segment_count"], 2)
        self.assertEqual(kline_summary_payload["summary"]["win_count"], 1)
        self.assertEqual(
            kline_summary_payload["summary"]["asset_delta_by_currency"]["CNY"]["delta_amount"],
            400.0,
        )
        self.assertEqual(page_summary["asset_delta_amount"], 1200.0)
        self.assertEqual(page_summary["asset_delta_currency"], "CNY")
        # 合约胜率已切到当前筛选：20 天滚动窗口内只剩最近段（2026-06-28 段），
        # 所以 win/evaluable 都是 1，win_rate_pct 应为 100。
        self.assertEqual(page_summary["segment_count"], 1)
        self.assertEqual(page_summary["win_count"], 1)
        self.assertEqual(page_summary["evaluable_count"], 1)
        self.assertEqual(page_summary["win_rate_pct"], 100.0)
        self.assertEqual(
            page_summary["first_segment_start_time"],
            recent_start.strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.assertEqual(
            page_summary["latest_segment_start_time"],
            recent_start.strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.assertEqual(
            page_summary["latest_segment_end_time"],
            (recent_start + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        # 历史最大/最小收益、avg_win_return 等与胜率无关的字段保持 all-time 不变。
        self.assertEqual(page_summary["sum_positive_return"], 0.12)
        self.assertEqual(page_summary["sum_negative_return"], -0.08)
        self.assertEqual(page_summary["avg_win_return"], 0.12)
        self.assertEqual(page_summary["avg_loss_return"], -0.08)
        self.assertEqual(page_summary["expectancy"], 0.02)
        self.assertEqual(page_summary["annualized_direction_return"], 2.085714)
        self.assertEqual(page_summary["profit_factor"], 1.5)
        self.assertEqual(page_summary["market"], "CN")
        self.assertEqual(page_summary["best_segment"]["direction_return"], 0.12)
        self.assertEqual(
            page_summary["best_segment"]["start_time"],
            recent_start.strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.assertEqual(page_summary["worst_segment"]["direction_return"], -0.08)
        self.assertEqual(
            page_summary["worst_segment"]["start_time"],
            historical_start.strftime("%Y-%m-%d %H:%M:%S"),
        )


if __name__ == "__main__":
    unittest.main()
