from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from strategy_studio.domains.signals.query_api import fetch_signal_segment_search
from strategy_studio.domains.signals.read_model_queries import _build_equity_curve_from_daily_pnl, _equity_rollup_bucket_kind, fetch_signal_segment_search_read_model
from strategy_studio.domains.signals.segment_statistics import _build_long_trade_amount_summaries


def _row(**values):
    """构造 ``session.execute(...).one()`` 返回的 ORM 行，支持 ``row._mapping.get``。"""

    mapping = dict(values)
    return SimpleNamespace(_mapping=mapping)


def test_search_uses_fact_table_even_when_read_model_is_available() -> None:
    fact_payload = {
        "items": [{"segment_id": 1, "symbol": "SPY"}],
        "count": 1,
        "total": 1,
        "summary": {"segment_count": 1},
        "top_symbols": [],
        "capital_excluded_count": 0,
        "capital_excluded_by_currency": {},
    }
    with (
        patch(
            "strategy_studio.domains.signals.query_api.fetch_recent_signal_segments",
            return_value=fact_payload,
        ) as fact_search,
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=9),
    ):
        response = fetch_signal_segment_search({"signal_keys": ["ema_cross_20_100"]})

    assert response["items"] == fact_payload["items"]
    assert response["data_version"] == 9
    assert fact_search.call_args.kwargs["include_summary"] is True
    assert fact_search.call_args.kwargs["force_full_fetch"] is True


def test_search_uses_exact_path_for_capital_limits() -> None:
    fact_payload = {"items": [], "count": 0, "total": 0, "summary": {}, "top_symbols": []}
    with (
        patch("strategy_studio.domains.signals.query_api.fetch_recent_signal_segments", return_value=fact_payload) as fact_search,
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=0),
    ):
        fetch_signal_segment_search({"capital_limits": {"US": 10000}})

    assert fact_search.call_args.kwargs["force_full_fetch"] is True
    assert fact_search.call_args.kwargs["include_summary"] is True


def test_equity_bucket_uses_rollups_only_when_they_reduce_work() -> None:
    short_window = [
        {"start_time": "2025-01-01 00:00:00", "end_time": "2026-01-01 00:00:00"},
    ]
    medium_window = [
        {"start_time": "2019-01-01 00:00:00", "end_time": "2026-01-01 00:00:00"},
    ]
    long_window = [
        {"start_time": "2010-01-01 00:00:00", "end_time": "2026-01-01 00:00:00"},
    ]

    assert _equity_rollup_bucket_kind(short_window, resolution="auto") == "daily"
    assert _equity_rollup_bucket_kind(short_window * 2_001, resolution="auto") == "weekly"
    assert _equity_rollup_bucket_kind(medium_window, resolution="auto") == "weekly"
    assert _equity_rollup_bucket_kind(long_window, resolution="auto") == "monthly"
    assert _equity_rollup_bucket_kind(short_window, resolution="monthly") == "monthly"


def test_monthly_equity_uses_database_function_not_daily_python_aggregate() -> None:
    rows = [{
        "trade_date": date(2026, 1, 1), "currency": "USD",
        "pnl_delta": 42.0, "return_delta": 0.01,
        "entry_count": 1, "exit_count": 0, "buy_count": 1, "sell_count": 0,
    }]
    with (
        patch("strategy_studio.domains.signals.read_model_queries._aggregate_equity_pnl_via_pg_function", return_value=rows) as aggregate,
        patch("strategy_studio.domains.signals.read_model_queries.aggregate_daily_pnl_for_segments") as daily_aggregate,
    ):
        points = _build_equity_curve_from_daily_pnl([{"segment_id": 17}], bucket_kind="monthly")

    assert points is not None
    assert points[-1]["equity_amounts"] == {"USD": 42.0}
    aggregate.assert_called_once_with([17], bucket_kind="monthly")
    daily_aggregate.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# 以下回归测试锁定 2026-07-17 信号页面读模型改造留下的契约。
# 任何对 ``fetch_signal_segment_search_read_model`` 的 ``by_symbol`` / KPI 分组的
# 隐式删除都会被这些测试捕获，从而阻止前端 signal-workbench-main 列再次出现
# 「CSI 300 涨幅」、「历史最大/最小收益 tip」、「合约金额变动金额」空值缺失回归。
# ─────────────────────────────────────────────────────────────────────────────


def _stub_pg_session(
    *,
    total: int,
    page_rows,
    summary_row,
    symbol_rows,
    oldest_rows=None,
    latest_rows=None,
    best_rows=None,
    worst_rows=None,
    asset_input_rows=None,
):
    """构造可被 ``fetch_signal_segment_search_read_model`` 消费的 PG session。

    实际 SQL 调用顺序：

    1. ``total = int(session.scalar(...))`` → 取总数
    2. ``session.execute(select(filtered).order_by(...).limit(...).offset(...)).all()``
       → page_rows（用于 ``_read_model_item`` 序列化）
    3. ``session.execute(_read_model_summary_statement(filtered)).one()``
       → summary_row（用于 overall KPI）
    4. ``session.execute(_read_model_summary_statement(filtered, filtered.c.start_date ...))``
       → segment_count_by_year list
    5. ``session.execute(_read_model_summary_statement(filtered, ... filtered.c.signal_key))``
       → by_signal_key rows
    6. ``session.execute(_read_model_summary_statement(filtered, ... filtered.c.market))``
       → by_market rows
    7. ``session.execute(_read_model_summary_statement(filtered, ... filtered.c.symbol ...).order_by(...).limit(2000))``
       → symbol_rows（用于 by_symbol + 给后续 ``DISTINCT ON`` 标记唯一 symbol 集合）
    8. ``session.execute(select(filtered).distinct(filtered.c.symbol).order_by(symbol, start_date ASC)).all()``
       → oldest_rows
    9. ``session.execute(... .order_by(symbol, start_date DESC)).all()``
       → latest_rows
    10. ``session.execute(... .order_by(symbol, direction_return DESC NULLS LAST)).all()``
        → best_rows
    11. ``session.execute(... .order_by(symbol, direction_return ASC NULLS LAST)).all()``
        → worst_rows
    12. ``session.execute(select(filtered.c.segment_id, filtered.c.symbol, ...)).all()``
        → asset_input_rows（用于 ``_build_long_trade_amount_summaries``）

    这里按调用计数把输入桩路由到具体列表，确保 ``_read_model_item`` 不会撞到
    symbol_rows 上而报 segment_id 缺失。
    """

    session = MagicMock()
    bind = MagicMock()
    bind.dialect.name = "postgresql"
    session.get_bind.return_value = bind

    session.scalars.side_effect = lambda *_args, **_kwargs: iter(())

    def scalar_side_effect(_stmt, *_args, **_kwargs):
        return total

    session.scalar.side_effect = scalar_side_effect

    oldest_rows = oldest_rows or []
    latest_rows = latest_rows or []
    best_rows = best_rows or []
    worst_rows = worst_rows or []
    asset_input_rows = asset_input_rows or []

    # ``session.execute`` 返回值的预设序列：page / summary / year / signal / market /
    # symbol / oldest / latest / best / worst / asset_inputs
    planned = [
        ("all", page_rows),
        ("one", summary_row),
        ("all", []),  # segment_count_by_year
        ("all", []),  # by_signal_key
        ("all", []),  # by_market
        ("all", symbol_rows),
        ("all", oldest_rows),
        ("all", latest_rows),
        ("all", best_rows),
        ("all", worst_rows),
        ("all", asset_input_rows),
    ]
    state = {"index": 0}

    def execute_side_effect(_stmt, *args, **kwargs):
        result = MagicMock()
        if state["index"] >= len(planned):
            # 收尾阶段多余的 execute（如保险分支），统一返回空 list
            result.one.return_value = summary_row
            result.all.return_value = []
            return result
        kind, payload = planned[state["index"]]
        state["index"] += 1
        if kind == "one":
            result.one.return_value = payload
            result.all.return_value = []
        else:
            result.one.return_value = summary_row
            result.all.return_value = payload
        return result

    session.execute.side_effect = execute_side_effect
    return session


def _full_segment_row(
    *,
    segment_id: int = 10,
    direction_return: float = 0.12,
    signal: int = 1,
    signal_status: int = 0,
    start_date: date = date(2026, 6, 1),
    end_date: date = date(2026, 6, 28),
    start_price: float = 3.85,
    end_price: float = 4.31,
    is_win: bool = True,
    holding_days: int = 27,
    max_gain: float = 0.15,
    max_drawdown: float = -0.04,
    symbol: str = "510300.SS",
    market: str = "CN",
    currency: str = "CNY",
):
    """构造一个覆盖 PG 读模型全字段的段行，复用于 page / oldest / latest / best / worst 等桩。"""

    return _row(
        segment_id=segment_id,
        series_id=100,
        instrument_id=1,
        signal_key="merla_trend_sma_6_13",
        parameter_hash="deadbeef",
        market=market,
        currency=currency,
        symbol=symbol,
        instrument_name="沪深300ETF",
        sector="",
        market_cap=None,
        trailing_pe=None,
        signal=signal,
        signal_status=signal_status,
        start_date=start_date,
        end_date=end_date,
        holding_days=holding_days,
        direction_return=direction_return,
        is_win=is_win,
        start_price=start_price,
        end_price=end_price,
        max_gain=max_gain,
        max_drawdown=max_drawdown,
        data_version=42,
        calculated_at=date(2026, 7, 1),
    )


def _asset_input_row(
    *,
    segment_id: int = 10,
    symbol: str = "510300.SS",
    market: str = "CN",
    currency: str = "CNY",
    signal: int = 1,
    signal_status: int = 0,
    start_price: float = 3.85,
    end_price: float = 4.31,
    start_date: date = date(2026, 6, 1),
    end_date: date = date(2026, 6, 28),
):
    """构造 ``asset_inputs_rows`` 用的轻量行；字段集只够 ``_build_long_trade_amount_summaries``。"""

    return _row(
        segment_id=segment_id,
        symbol=symbol,
        market=market,
        currency=currency,
        signal=signal,
        signal_status=signal_status,
        start_price=start_price,
        end_price=end_price,
        start_date=start_date,
        end_date=end_date,
    )


def _make_summary_row(symbol_count: int = 1) -> _row:
    return _row(
        segment_count=symbol_count,
        closed_count=symbol_count,
        open_count=0,
        evaluable_count=symbol_count,
        win_count=symbol_count,
        loss_count=0,
        avg_direction_return=0.10,
        best_direction_return=0.12,
        worst_direction_return=-0.05,
        sum_positive_return=0.10,
        sum_negative_return=0.0,
        positive_count=symbol_count,
        negative_count=0,
        sum_direction_return=0.10,
        sum_holding_days=5,
        avg_holding_days=5.0,
        avg_max_gain=0.08,
        avg_max_drawdown=-0.02,
    )


def test_read_model_page_summary_populates_best_and_worst_segment_detail() -> None:
    """回归测试 1：历史最大/最小收益 tip 渲染依赖 ``best_segment`` / ``worst_segment``。"""

    symbol_rows = [_row(
        symbol="510300.SS",
        instrument_name="沪深300ETF",
        market="CN",
        segment_count=2,
        closed_count=2,
        open_count=0,
        evaluable_count=2,
        win_count=1,
        loss_count=1,
        avg_direction_return=0.03,
        best_direction_return=0.12,
        worst_direction_return=-0.08,
        sum_positive_return=0.12,
        sum_negative_return=-0.08,
        positive_count=1,
        negative_count=1,
        sum_direction_return=0.04,
        sum_holding_days=10,
        avg_holding_days=5.0,
        avg_max_gain=0.05,
        avg_max_drawdown=-0.10,
    )]
    summary_row = _row(
        segment_count=2,
        closed_count=2,
        open_count=0,
        evaluable_count=2,
        win_count=1,
        loss_count=1,
        avg_direction_return=0.03,
        best_direction_return=0.12,
        worst_direction_return=-0.08,
        sum_positive_return=0.12,
        sum_negative_return=-0.08,
        positive_count=1,
        negative_count=1,
        sum_direction_return=0.04,
        sum_holding_days=10,
        avg_holding_days=5.0,
        avg_max_gain=0.05,
        avg_max_drawdown=-0.10,
    )
    page_row = _full_segment_row(segment_id=10, end_date=date(2026, 6, 28))
    # 极值段 detail：oldest / latest 与 page 段一致；best / worst 用另一段以验证字段串联
    oldest_row = _full_segment_row(segment_id=10)
    latest_row = _full_segment_row(segment_id=10)
    best_row = _full_segment_row(
        segment_id=11,
        direction_return=0.18,
        start_date=date(2026, 5, 10),
        end_date=date(2026, 5, 22),
        start_price=3.40,
        end_price=4.01,
    )
    worst_row = _full_segment_row(
        segment_id=12,
        signal=0,
        direction_return=-0.08,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 20),
        start_price=4.20,
        end_price=3.86,
        is_win=False,
    )
    session = _stub_pg_session(
        total=1,
        page_rows=[page_row],
        summary_row=summary_row,
        symbol_rows=symbol_rows,
        oldest_rows=[oldest_row],
        latest_rows=[latest_row],
        best_rows=[best_row],
        worst_rows=[worst_row],
    )

    with (
        patch("strategy_studio.domains.signals.read_model_queries.open_session") as open_session_patch,
        patch("strategy_studio.domains.signals.read_model_queries.ensure_fixed_symbol_pools"),
        patch("strategy_studio.domains.signals.read_model_queries._normalize_recent_segment_symbol_pool", return_value=""),
        patch("strategy_studio.domains.signals.read_model_queries.get_signal_definition") as get_def,
    ):
        get_def.return_value = SimpleNamespace(key="merla_trend_sma_6_13", display_name="Merla SMA6/SMA13 趋势", event_types=["golden_cross", "death_cross"])
        open_session_patch.return_value.__enter__.return_value = session
        result = fetch_signal_segment_search_read_model(days=60, signal_keys=["merla_trend_sma_6_13"], sort_by="direction_return", sort_order="desc")

    assert result is not None, "PostgreSQL 读模型路径必须返回数据集，否则前端就走老路径但 KPI 行为也需保持一致"
    summaries = result["page_symbol_summaries"]
    assert "510300.SS" in summaries
    summary = summaries["510300.SS"]

    # 回归测试核心断言：
    # 2026-07-17 重构后 by_symbol 把这两个字段硬编码为 None，导致前端
    # SymbolSummaryPopover.best_return 走『暂无可评估历史信号』兜底文案。
    assert summary["best_segment"] is not None, (
        "best_segment 为 None 时，前端『历史最大收益』tip 会渲染『暂无可评估历史信号』"
    )
    assert summary["worst_segment"] is not None, (
        "worst_segment 为 None 时，前端『历史最小收益』tip 会渲染『暂无可评估历史信号』"
    )
    # 极值段 detail 必须与 4 次 DISTINCT ON 查询返回的段严格匹配（不能退化为 page_row 或默认 page 段）
    assert summary["best_segment"]["segment_id"] == 11, (
        "best_segment.segment_id 应等于 best_rows 的 DISTINCT ON 行（segment_id=11），"
        f"否则 4 次 distinct-on-symbol 查询未正确串联。实际={summary['best_segment']!r}"
    )
    assert summary["best_segment"]["direction_return"] == 0.18
    assert summary["worst_segment"]["segment_id"] == 12
    assert summary["worst_segment"]["direction_return"] == -0.08
    # 同步校验：首末 / 最新段描述不能为空，否则下方 caption（"yyyy/mm/dd · N 天"）退化为 "—"
    assert summary["first_segment_start_time"] is not None
    assert summary["latest_segment_start_time"] is not None
    assert summary["latest_signal_status"] is not None
    assert summary["latest_direction"] is not None
    assert summary["latest_entry_event_type"] is not None


def test_read_model_page_summary_populates_asset_delta_amount_and_currency() -> None:
    """回归测试 2：合约金额变动列 / tip 依赖 ``asset_delta_amount`` / ``asset_delta_currency``。

    期望：

    - ``asset_delta_amount``: 不为 None，对应 long-only × 固定研究本金的口径，与
      ``_build_long_trade_amount_summaries`` 在 Python 旧实现下产出的金额完全一致。
    - ``asset_delta_currency``: 非空字符串（"CNY" / "USD" 等），否则前端 tip 退化『金额』。
    """

    symbol_rows = [_row(
        symbol="510300.SS",
        instrument_name="沪深300ETF",
        market="CN",
        segment_count=2,
        closed_count=2,
        open_count=0,
        evaluable_count=2,
        win_count=1,
        loss_count=1,
        avg_direction_return=0.03,
        best_direction_return=0.12,
        worst_direction_return=-0.08,
        sum_positive_return=0.12,
        sum_negative_return=-0.08,
        positive_count=1,
        negative_count=1,
        sum_direction_return=0.04,
        sum_holding_days=10,
        avg_holding_days=5.0,
        avg_max_gain=0.05,
        avg_max_drawdown=-0.10,
    )]
    summary_row = _make_summary_row(symbol_count=2)
    page_row = _full_segment_row(
        segment_id=20,
        direction_return=0.12,
        end_date=date(2026, 6, 28),
        start_price=3.85,
        end_price=4.31,
    )
    # 长合约金额 = 100 × (4.31 - 3.85) = 46 CNY
    asset_input_rows = [
        _asset_input_row(
            segment_id=20,
            start_price=3.85,
            end_price=4.31,
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 28),
        ),
    ]
    session = _stub_pg_session(
        total=1,
        page_rows=[page_row],
        summary_row=summary_row,
        symbol_rows=symbol_rows,
        oldest_rows=[page_row],
        latest_rows=[page_row],
        best_rows=[page_row],
        worst_rows=[page_row],
        asset_input_rows=asset_input_rows,
    )

    with (
        patch("strategy_studio.domains.signals.read_model_queries.open_session") as open_session_patch,
        patch("strategy_studio.domains.signals.read_model_queries.ensure_fixed_symbol_pools"),
        patch("strategy_studio.domains.signals.read_model_queries._normalize_recent_segment_symbol_pool", return_value=""),
        patch("strategy_studio.domains.signals.read_model_queries.get_signal_definition") as get_def,
    ):
        get_def.return_value = SimpleNamespace(key="merla_trend_sma_6_13", display_name="Merla SMA6/SMA13 趋势", event_types=["golden_cross", "death_cross"])
        open_session_patch.return_value.__enter__.return_value = session
        result = fetch_signal_segment_search_read_model(days=60, signal_keys=["merla_trend_sma_6_13"], sort_by="direction_return", sort_order="desc")

    assert result is not None
    summary = result["page_symbol_summaries"]["510300.SS"]

    # 修复后 read model 必须把这两字段填进 page_summary，否则前端组件全部走 '—' 兜底。
    assert "asset_delta_amount" in summary, (
        "page_summary 必须暴露 asset_delta_amount 字段（即使修复后值可能为 0 也不能缺字段名）"
    )
    assert "asset_delta_currency" in summary, (
        "page_summary 必须暴露 asset_delta_currency 字段；缺字段会让 SymbolSummaryPopover.asset_delta 走空 tip"
    )
    # 当前（buggy）形态：asset_delta_amount 为 None。今天这条断言会失败，
    # 标记出 PG 函数路径必须实现 long-only × 固定研究本金金额聚合。
    assert summary["asset_delta_amount"] is not None, (
        "read model 路径把 asset_delta_amount 硬编码为空；请保持与 legacy 路径 "
        "_build_long_trade_amount_summaries 完全一致的口径后回归测试"
    )
    assert summary["asset_delta_amount"] == round(10000 * (4.31 / 3.85 - 1), 2)
    assert summary["asset_delta_currency"] == "CNY", (
        "asset_delta_currency 必须等于资产输入行的 currency 字段；当前实现错配会让 "
        "前端『¥46』或『$46』格式挂掉。"
    )


def test_amount_helper_matches_fixed_research_principal_contract() -> None:
    """回归测试 3：合约金额变动口径 = 做多 × 固定研究本金 × (期末价 - 买入价)。

    这是 signals 页『合约金额变动』列与 KPI 卡片统一口径的旧实现；
    PG 函数替代 Python 实现后必须保持完全一致，否则此断言会触发。
    """

    items = [
        {
            "symbol": "510300.SS", "market": "CN", "currency": "CNY",
            "signal": 1, "signal_status": 0,
            "start_price": 3.0, "end_price": 3.5,
            "start_time": "2026-06-01 00:00:00", "end_time": "2026-06-15 00:00:00",
        },
        {
            "symbol": "510300.SS", "market": "CN", "currency": "CNY",
            "signal": 1, "signal_status": 1,
            "start_price": 3.5, "end_price": 3.2,
            "start_time": "2026-06-16 00:00:00", "end_time": None,
        },
        {
            # 做空段不计入 long-only 合约金额，应被过滤
            "symbol": "510300.SS", "market": "CN", "currency": "CNY",
            "signal": 0, "signal_status": 0,
            "start_price": 4.0, "end_price": 3.7,
            "start_time": "2026-06-20 00:00:00", "end_time": "2026-06-30 00:00:00",
        },
    ]

    asset_buckets, _ = _build_long_trade_amount_summaries(items)
    cny_bucket = asset_buckets["CNY"]
    # 做多段：10000 * ((3.5/3.0 - 1) + (3.2/3.5 - 1)) = 809.52
    assert cny_bucket["delta_amount"] == 809.52
    assert cny_bucket["segment_count"] == 2


def test_search_endpoint_propagates_symbol_summaries_to_frontend() -> None:
    """回归测试 4：``page_symbol_summaries`` 必须端到端透传到前端，否则表格的多个 tip 列全空。"""

    # 完整 page_summary，模拟 PG 函数改造『修复后』应有的字段
    fake_summary = {
        "symbol": "510300.SS",
        "name": "沪深300ETF",
        "market": "CN",
        "market_label": "A股",
        "segment_count": 1, "closed_count": 1, "open_count": 0,
        "evaluable_count": 1, "win_count": 1, "loss_count": 0,
        "win_rate_pct": 100.0, "best_direction_return": 0.12, "worst_direction_return": 0.12,
        "asset_delta_amount": 1200.0, "asset_delta_currency": "CNY",
        "best_segment": {
            "segment_id": 1, "direction_return": 0.12, "start_time": "2026-06-28 00:00:00",
        },
        "worst_segment": {
            "segment_id": 1, "direction_return": 0.12, "start_time": "2026-06-28 00:00:00",
        },
        "first_segment_start_time": "2026-06-28 00:00:00",
        "latest_segment_start_time": "2026-06-28 00:00:00",
        "latest_segment_end_time": "2026-06-30 00:00:00",
    }
    read_model_payload = {
        "items": [{"segment_id": 1, "symbol": "510300.SS"}],
        "count": 1, "total": 1,
        "summary": {"segment_count": 1},
        "top_symbols": [],
        "page_symbol_summaries": {"510300.SS": fake_summary},
        "capital_excluded_count": 0, "capital_excluded_by_currency": {},
    }

    with (
        patch(
            "strategy_studio.domains.signals.query_api.fetch_recent_signal_segments",
            return_value=read_model_payload,
        ),
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=42),
    ):
        response = fetch_signal_segment_search({"signal_keys": ["merla_trend_sma_6_13"]})

    summaries = response["page_symbol_summaries"]
    assert "510300.SS" in summaries
    summary = summaries["510300.SS"]
    # 这是一组收紧后的契约断言：read model 路径修复后，page_summary 必须：
    #   1) 包含 best_segment/worst_segment（非 None），驱动历史最大/最小 tip
    #   2) 包含 asset_delta_amount/currency（非 None），驱动合约金额变动列
    #   3) 包含完整的 first/latest_segment_start_time，驱动『yyyy/mm/dd · N 天』caption
    for field in ("best_segment", "worst_segment"):
        assert summary.get(field) is not None, f"{field} 必须包含 extremum detail，否则对应 tip 退化为『暂无可评估历史信号』"
    assert summary.get("asset_delta_amount") is not None
    assert summary.get("asset_delta_currency"), "asset_delta_currency 必须为非空字符串，否则 tip 退化『金额』"
    assert summary.get("first_segment_start_time")
    assert summary.get("latest_segment_start_time")


def test_search_endpoint_keeps_fact_table_page_summary_fields() -> None:
    """事实表路径必须保留 Signals 表格消费的所有合约汇总字段。"""

    summary = {
        "symbol": "510300.SS",
        "name": "沪深300ETF",
        "market": "CN", "market_label": "A股",
        "segment_count": 1, "closed_count": 1, "open_count": 0,
        "evaluable_count": 1, "win_count": 1, "loss_count": 0,
        "win_rate_pct": 100.0, "best_direction_return": 0.12, "worst_direction_return": -0.08,
        "asset_delta_amount": 1200.0, "asset_delta_currency": "CNY",
        "best_segment": {"segment_id": 1},
        "worst_segment": {"segment_id": 1},
        "first_segment_start_time": "2026-06-28 00:00:00",
        "latest_segment_start_time": "2026-06-28 00:00:00",
        "latest_segment_end_time": "2026-06-30 00:00:00",
    }

    with (
        patch(
            "strategy_studio.domains.signals.query_api.fetch_recent_signal_segments",
            return_value={
                "items": [{"segment_id": 1, "symbol": "510300.SS"}],
                "count": 1, "total": 1,
                "summary": {"segment_count": 1}, "top_symbols": [],
                "page_symbol_summaries": {"510300.SS": summary},
                "capital_excluded_count": 0, "capital_excluded_by_currency": {},
            },
        ),
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=42),
    ):
        response = fetch_signal_segment_search({"signal_keys": ["merla_trend_sma_6_13"]})

    response_summary = response["page_symbol_summaries"]["510300.SS"]
    missing_fields = [
        key for key, value in response_summary.items()
        if key in {"best_segment", "worst_segment", "asset_delta_amount", "asset_delta_currency"}
        and value is None
    ]
    assert not missing_fields
