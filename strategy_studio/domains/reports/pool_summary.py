from __future__ import annotations

"""合约池滚动回测汇总报告。"""

import html
import io
import json
import math
from pathlib import Path
from statistics import mean
from typing import Any

from strategy_studio.domains.reports import _tokens
from strategy_studio.domains.reports._tokens import (
    BENCHMARK_COLORS,
    BENCHMARK_LABELS,
    FONT_FAMILY,
    PALETTE,
    RADIUS,
)
from strategy_studio.domains.reports.svg_exports import _extract_first_svg
from strategy_studio.domains.reports.charts import _html_kline_chart, _render_post_trade_dual_axis


# 散点图按夏普分桶的 5 色图例（红→橙→金→中绿→深绿）。
# 与 PALETTE["neg"] / ["pos"] 对齐两端，中间三档保留语义化的中间色。
_SCATTER_SHARPE_COLORS = {
    "neg":    "#9b3a36",  # 夏普 < 0
    "weak":   "#cf7a3a",  # 0 <= 夏普 < 0.5
    "mid":    "#d7a93a",  # 0.5 <= 夏普 < 1.0
    "good":   "#5b8a5a",  # 1.0 <= 夏普 < 1.5
    "strong": "#2c7a5a",  # 夏普 >= 1.5
}


# 默认全部 3 组对照基准；与 ``strategy_studio.cli.task_config.DEFAULT_AUTO_BENCHMARKS``
# 保持同步。HTML / CSV / 渲染层都从 ``_resolve_benchmark_keys(payload)`` 拿到子集，
# 业务侧不直接硬编码这 3 个 key。
_DEFAULT_AUTO_BENCHMARK_KEYS: tuple[str, ...] = (
    "buy_hold",
    "dca_weekly",
    "dca_monthly",
)

# 表格里使用的短标签（不带括号）；与 ``_tokens.BENCHMARK_LABELS`` 同源。
# 这里重新声明一份短版（不带"周/月"括号）用于表格紧凑布局。
_BENCHMARK_TABLE_LABELS: dict[str, str] = {
    "buy_hold":    "买持",
    "dca_weekly":  "定投周",
    "dca_monthly": "定投月",
}


def _resolve_benchmark_keys(payload: dict[str, object]) -> tuple[str, ...]:
    """从 payload 里识别实际跑了的基准子集。

    优先级：
    1. ``payload["benchmark_keys"]`` 显式给出（executor 写入）；
       即便是空列表/空元组也按"用户主动关闭"处理，不再回退到默认 3 组。
    2. 任何 run 的 ``benchmarks`` dict 真实 keys。
    3. 默认全部 3 组（向后兼容：旧 payload 没 ``benchmark_keys`` 字段时跑全部）。
    """
    if "benchmark_keys" in payload:
        explicit = payload.get("benchmark_keys")
        if isinstance(explicit, (list, tuple)):
            return tuple(
                str(key) for key in explicit if isinstance(key, str) and key
            )
        return _DEFAULT_AUTO_BENCHMARK_KEYS
    runs = payload.get("runs")
    if isinstance(runs, list):
        for item in runs:
            if not isinstance(item, dict):
                continue
            benchmarks = item.get("benchmarks")
            if isinstance(benchmarks, dict) and benchmarks:
                return tuple(benchmarks.keys())
    return _DEFAULT_AUTO_BENCHMARK_KEYS


def build_pool_symbol_summary_rows(payload: dict[str, object]) -> list[dict[str, object]]:
    """按标的聚合批量回测结果，供 HTML 排名和 CSV 附件复用。"""

    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    succeeded = [item for item in runs if item.get("status") == "succeeded"]
    rows: dict[str, list[dict[str, object]]] = {}
    for item in succeeded:
        rows.setdefault(str(item.get("symbol") or ""), []).append(item)
    ranked: list[dict[str, object]] = []
    for symbol, items in rows.items():
        returns = _numbers(item.get("net_return_pct") for item in items)
        drawdowns = _numbers(item.get("max_drawdown_pct") for item in items)
        annual = _numbers(item.get("annual_return_pct") for item in items)
        sharpe = _numbers(item.get("sharpe_ratio") for item in items)
        win_rates = _numbers(item.get("win_rate_pct") for item in items)
        final_equities = _numbers(item.get("final_equity") for item in items)
        net_pnls = _numbers(item.get("net_pnl") for item in items)
        gross_profits = _numbers(item.get("gross_profit") for item in items)
        transaction_costs = _numbers(item.get("transaction_cost") for item in items)
        ranked.append(
            {
                "symbol": symbol,
                "name": str(items[0].get("name") or symbol),
                "sample_count": len(items),
                "avg_return_pct": mean(returns) if returns else None,
                "avg_annual_return_pct": mean(annual) if annual else None,
                "avg_max_drawdown_pct": mean(drawdowns) if drawdowns else None,
                "avg_sharpe_ratio": mean(sharpe) if sharpe else None,
                "avg_win_rate_pct": mean(win_rates) if win_rates else None,
                "positive_ratio_pct": sum(1 for value in returns if value > 0) / len(returns) * 100 if returns else None,
                "avg_final_equity": round(mean(final_equities), 2) if final_equities else None,
                "avg_net_pnl": round(mean(net_pnls), 2) if net_pnls else None,
                "avg_gross_profit": round(mean(gross_profits), 2) if gross_profits else None,
                "avg_transaction_cost": round(mean(transaction_costs), 2) if transaction_costs else None,
            }
        )
    ranked.sort(
        key=lambda item: (
            _safe_float(item.get("avg_sharpe_ratio")) or -999999,
            _safe_float(item.get("avg_annual_return_pct")) or -999999,
        ),
        reverse=True,
    )
    return ranked


def build_pool_window_summary_rows(payload: dict[str, object]) -> list[dict[str, object]]:
    """按滚动窗口聚合批量回测结果，供稳定性表和 CSV 附件复用。"""

    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    succeeded = [item for item in runs if item.get("status") == "succeeded"]
    rows: dict[str, list[dict[str, object]]] = {}
    for item in succeeded:
        rows.setdefault(str(item.get("window_label") or ""), []).append(item)
    summary_rows: list[dict[str, object]] = []
    previous_return: float | None = None
    previous_drawdown: float | None = None
    previous_sharpe: float | None = None
    for label, items in sorted(rows.items()):
        returns = _numbers(item.get("net_return_pct") for item in items)
        drawdowns = _numbers(item.get("max_drawdown_pct") for item in items)
        annual = _numbers(item.get("annual_return_pct") for item in items)
        sharpe = _numbers(item.get("sharpe_ratio") for item in items)
        final_equities = _numbers(item.get("final_equity") for item in items)
        net_pnls = _numbers(item.get("net_pnl") for item in items)
        transaction_costs = _numbers(item.get("transaction_cost") for item in items)
        # 子任务 2：聚合买入持有 / 超额 / 窗口级峰值等列，给窗口表与
        # 解读表使用。基准组 key 优先取任务配置的 ``buy_hold``，否则
        # 退回 ``benchmark_return_pct`` 字段。
        buy_holds = _numbers(item.get("buy_hold_return_pct") for item in items)
        if not buy_holds:
            buy_holds = _numbers(item.get("benchmark_return_pct") for item in items)
        win_rates = _numbers(item.get("win_rate_pct") for item in items)
        peak_returns = _numbers(item.get("peak_return_pct_in_window") for item in items)
        trough_returns = _numbers(item.get("trough_return_pct_in_window") for item in items)
        avg_return = mean(returns) if returns else None
        avg_drawdown = mean(drawdowns) if drawdowns else None
        avg_sharpe = mean(sharpe) if sharpe else None
        avg_buy_hold = mean(buy_holds) if buy_holds else None
        avg_excess_vs_bh = (
            avg_return - avg_buy_hold
            if avg_return is not None and avg_buy_hold is not None
            else None
        )
        avg_win_rate = mean(win_rates) if win_rates else None
        avg_peak_return = mean(peak_returns) if peak_returns else None
        avg_trough_return = mean(trough_returns) if trough_returns else None
        summary_rows.append(
            {
                "window_label": label,
                "sample_count": len(items),
                "avg_return_pct": avg_return,
                "avg_annual_return_pct": mean(annual) if annual else None,
                "avg_max_drawdown_pct": avg_drawdown,
                "avg_sharpe_ratio": avg_sharpe,
                "avg_buy_hold_return_pct": avg_buy_hold,
                "avg_excess_return_pct": avg_excess_vs_bh,
                "avg_win_rate_pct": avg_win_rate,
                "avg_peak_return_pct_in_window": avg_peak_return,
                "avg_trough_return_pct_in_window": avg_trough_return,
                "window_regime": classify_window_regime(avg_buy_hold, avg_return),
                "positive_ratio_pct": sum(1 for value in returns if value > 0) / len(returns) * 100 if returns else None,
                "return_delta_pct": (
                    avg_return - previous_return
                    if avg_return is not None and previous_return is not None
                    else None
                ),
                "drawdown_delta_pct": (
                    avg_drawdown - previous_drawdown
                    if avg_drawdown is not None and previous_drawdown is not None
                    else None
                ),
                "sharpe_delta": (
                    avg_sharpe - previous_sharpe
                    if avg_sharpe is not None and previous_sharpe is not None
                    else None
                ),
                "avg_final_equity": round(mean(final_equities), 2) if final_equities else None,
                "avg_net_pnl": round(mean(net_pnls), 2) if net_pnls else None,
                "avg_transaction_cost": round(mean(transaction_costs), 2) if transaction_costs else None,
            }
        )
        if avg_return is not None:
            previous_return = avg_return
        if avg_drawdown is not None:
            previous_drawdown = avg_drawdown
        if avg_sharpe is not None:
            previous_sharpe = avg_sharpe
    return summary_rows


def classify_window_regime(
    avg_buy_hold_return_pct: float | None,
    avg_net_return_pct: float | None,
) -> str:
    """根据窗口内"买入持有"与"策略"平均收益自动分类市场环境。

    规则（与截图样表的"牛市 / 牛市+疫情反弹 / 震荡市 / 熊市"语义对齐）：

    - 买持 > 30% → 牛市
    - 买持 > 10% → 震荡上行
    - 买持 ∈ [-10%, 10%] → 震荡市
    - 买持 < -10% → 熊市
    - 策略显著跑赢（net - buy_hold > 20pp）→ 在上述标签后追加 "+跑赢"
    - 策略显著跑输（net - buy_hold < -20pp）→ 在上述标签后追加 "+跑输"
    - 数据缺失时返回 ``"-"`` 占位。
    """

    if avg_buy_hold_return_pct is None:
        return "-"
    base: str
    if avg_buy_hold_return_pct > 30:
        base = "牛市"
    elif avg_buy_hold_return_pct > 10:
        base = "震荡上行"
    elif avg_buy_hold_return_pct >= -10:
        base = "震荡市"
    else:
        base = "熊市"
    if avg_net_return_pct is None:
        return base
    diff = avg_net_return_pct - avg_buy_hold_return_pct
    if diff > 20:
        return f"{base}+策略跑赢"
    if diff < -20:
        return f"{base}+策略跑输"
    return base


def build_pool_portfolio_curve(payload: dict[str, object]) -> list[dict[str, object]]:
    """用成功样本的归一权益曲线合成等权研究组合。

    这是横截面研究口径：每个样本在自身窗口内归一到 1.0，同一日期对可用样本
    简单平均；它不代表真实可交易指数或组合。
    """

    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    buckets: dict[str, list[float]] = {}
    for item in runs:
        if item.get("status") != "succeeded":
            continue
        curve = item.get("equity_curve")
        if not isinstance(curve, list):
            continue
        first_equity: float | None = None
        for row in curve:
            if not isinstance(row, dict):
                continue
            label = str(row.get("curve_time") or "")[:10]
            if not label:
                continue
            normalized = _safe_float(row.get("normalized_equity"))
            if normalized is None:
                equity = _safe_float(row.get("equity"))
                if equity is None or equity <= 0:
                    continue
                if first_equity is None:
                    first_equity = equity
                normalized = equity / first_equity if first_equity else None
            if normalized is None:
                continue
            buckets.setdefault(label, []).append(normalized)

    rows: list[dict[str, object]] = []
    running_peak = 1.0
    for label in sorted(buckets):
        values = buckets[label]
        normalized_equity = mean(values)
        running_peak = max(running_peak, normalized_equity)
        return_pct = (normalized_equity - 1.0) * 100
        drawdown_pct = (normalized_equity / running_peak - 1.0) * 100 if running_peak else 0.0
        rows.append(
            {
                "curve_time": label,
                "normalized_equity": normalized_equity,
                "return_pct": return_pct,
                "drawdown_pct": drawdown_pct,
                "sample_coverage": len(values),
            }
        )
    return rows


def build_pool_portfolio_metrics(payload: dict[str, object]) -> dict[str, object]:
    curve = build_pool_portfolio_curve(payload)
    if not curve:
        return {
            "cumulative_return_pct": None,
            "annual_return_pct": None,
            "max_drawdown_pct": None,
            "sharpe_ratio": None,
            "sample_coverage_avg": None,
        }
    cumulative = _safe_float(curve[-1].get("return_pct"))
    drawdowns = _numbers(row.get("drawdown_pct") for row in curve)
    max_drawdown = min(drawdowns) if drawdowns else None
    first_date = curve[0]["curve_time"]
    last_date = curve[-1]["curve_time"]
    annual = _annualized_return(cumulative, str(first_date), str(last_date))
    normalized = [_safe_float(row.get("normalized_equity")) for row in curve]
    normalized = [value for value in normalized if value is not None]
    daily_returns = [
        normalized[index] / normalized[index - 1] - 1
        for index in range(1, len(normalized))
        if normalized[index - 1] not in (0, None)
    ]
    sharpe = _series_sharpe(daily_returns)
    coverages = _numbers(row.get("sample_coverage") for row in curve)
    return {
        "cumulative_return_pct": cumulative,
        "annual_return_pct": annual,
        "max_drawdown_pct": max_drawdown,
        "sharpe_ratio": sharpe,
        "sample_coverage_avg": mean(coverages) if coverages else None,
    }


def render_pool_backtest_summary_html(payload: dict[str, object]) -> bytes:
    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    succeeded = [item for item in runs if item.get("status") == "succeeded"]
    failed = [item for item in runs if item.get("status") != "succeeded"]
    returns = [_safe_float(item.get("net_return_pct")) for item in succeeded]
    returns = [item for item in returns if item is not None]
    drawdowns = [_safe_float(item.get("max_drawdown_pct")) for item in succeeded]
    drawdowns = [item for item in drawdowns if item is not None]
    annual_returns = [_safe_float(item.get("annual_return_pct")) for item in succeeded]
    annual_returns = [item for item in annual_returns if item is not None]
    sharpe_ratios = [_safe_float(item.get("sharpe_ratio")) for item in succeeded]
    sharpe_ratios = [item for item in sharpe_ratios if item is not None]
    win_rates = [_safe_float(item.get("win_rate_pct")) for item in succeeded]
    win_rates = [item for item in win_rates if item is not None]
    positive_count = sum(1 for value in returns if value > 0)
    best_sharpe = max(sharpe_ratios) if sharpe_ratios else None
    worst_drawdown = max((abs(value) for value in drawdowns), default=None)
    best_annual = max(annual_returns) if annual_returns else None
    symbol_count = len(set(str(item.get("symbol") or "") for item in runs if item.get("symbol")))
    window_count = len(set(str(item.get("window_label") or "") for item in runs if item.get("window_label")))

    # 基准汇总指标；按 ``benchmark_keys``（任务配置 + payload 注入）动态展开。
    # 不在 keys 里的基准不会进入 KPI 组 / 样本明细表 / 最新窗口表。
    benchmark_keys = _resolve_benchmark_keys(payload)
    benchmark_avg_returns: dict[str, float | None] = {}
    benchmark_positive_ratios: dict[str, float | None] = {}
    benchmark_return_lists: dict[str, list[float]] = {}
    for bm_key in benchmark_keys:
        bm_returns = _numbers(item.get(f"{bm_key}_return_pct") for item in succeeded)
        benchmark_return_lists[bm_key] = bm_returns
        benchmark_avg_returns[bm_key] = mean(bm_returns) if bm_returns else None
        benchmark_positive_ratios[bm_key] = (
            sum(1 for v in bm_returns if v > 0) / len(bm_returns) * 100
            if bm_returns else None
        )
    # 「策略 vs 买持」固定存在：超额 = 策略收益 - 买持收益。
    bh_returns = benchmark_return_lists.get("buy_hold", [])
    avg_excess_vs_bh = (
        mean(r - b for r, b in zip(returns, bh_returns) if r is not None and b is not None)
        if returns and bh_returns else None
    )
    bh_positive = benchmark_positive_ratios.get("buy_hold")

    single_rolling = _is_single_symbol_rolling(payload)
    title = str(payload.get("title") or ("单合约滚动窗口报告" if single_rolling else "合约池信号回测汇总报告"))
    artifact_section = _artifact_section(payload.get("artifact_paths"))
    portfolio_curve = build_pool_portfolio_curve(payload)
    portfolio_metrics = build_pool_portfolio_metrics(payload)
    latest_run = _latest_succeeded_run(succeeded)

    scatter_section = _render_pool_scatter(succeeded)
    report_eyebrow = "Strategy Studio CLI Rolling Report" if single_rolling else "Strategy Studio CLI Pool Report"
    primary_scope_label = "标的" if single_rolling else "合约池"
    primary_scope_value = payload.get("symbol_pool") if single_rolling else payload.get("pool_name") or payload.get("symbol_pool")
    window_note = "滚动窗口，每次向前递进" if single_rolling else "每次向前递进一年"
    portfolio_title = "窗口重叠研究曲线" if single_rolling else "等权组合研究曲线"
    portfolio_note = (
        "该曲线把同一标的的成功窗口权益曲线归一到 1.0 后按日期简单平均，用于观察滚动样本的一致性，不代表真实组合净值。"
        if single_rolling
        else "该曲线把成功样本的权益曲线归一到 1.0 后按日期简单平均，只用于横截面稳定性研究，不代表可交易指数或真实组合。"
    )

    positive_ratio_pct = positive_count / len(returns) * 100 if returns else None
    avg_return = mean(returns) if returns else None
    avg_annual = mean(annual_returns) if annual_returns else None
    avg_drawdown = mean(drawdowns) if drawdowns else None
    avg_sharpe = mean(sharpe_ratios) if sharpe_ratios else None
    avg_win_rate = mean(win_rates) if win_rates else None

    # 资金与盈亏均值，供「汇总结论」第 6 组与每 run 资产卡复用。
    total_capitals = _numbers(item.get("total_capital") for item in succeeded)
    final_equities = _numbers(item.get("final_equity") for item in succeeded)
    net_pnls = _numbers(item.get("net_pnl") for item in succeeded)
    transaction_costs = _numbers(item.get("transaction_cost") for item in succeeded)
    avg_total_capital = round(mean(total_capitals), 2) if total_capitals else None
    avg_final_equity = round(mean(final_equities), 2) if final_equities else None
    avg_net_pnl = round(mean(net_pnls), 2) if net_pnls else None
    avg_transaction_cost = round(mean(transaction_costs), 2) if transaction_costs else None

    artifact_paths = payload.get("artifact_paths") or {}
    # 找出每窗口 SVG 文件的目录路径，用于 Tab 4 附件清单。
    summary_stem = Path(str(artifact_paths.get("summary") or "")).stem if artifact_paths.get("summary") else ""
    run_dir_relative = ""
    if summary_stem:
        run_dir_relative = f"{summary_stem}.per_window"

    # 顶部 KPI「基准对比」组的卡片项；按任务配置动态生成。
    _benchmark_kpi_items = []
    for bm_key in benchmark_keys:
        label = f"{BENCHMARK_LABELS.get(bm_key, bm_key)}平均"
        note = f"{BENCHMARK_LABELS.get(bm_key, bm_key)} 简单平均"
        _benchmark_kpi_items.append((label, _pct(benchmark_avg_returns.get(bm_key)), note))
    _benchmark_kpi_items.append(("策略 vs 买持", _pct(avg_excess_vs_bh), "净收益 − 买持收益"))

    summary_panel = [
        '<section class="section">',
        "<h2>汇总结论</h2>",
        _kpi_group(
            "样本执行",
            "覆盖的标的、窗口、成功率分布",
            [
                ("标的数", symbol_count, "代码数量"),
                ("滚动窗口", window_count, window_note),
                ("成功样本", f"{len(succeeded)}/{len(runs)}", "标的 × 窗口"),
                ("正收益样本", _pct(positive_ratio_pct), "净收益 > 0"),
            ],
        ),
        _kpi_group(
            "收益表现",
            "成功样本的收益、年化与胜率",
            [
                ("平均收益", _pct(avg_return), "成功样本平均"),
                ("平均年化", _pct(avg_annual), "AnnualReturnPct 平均"),
                ("最高年化", _pct(best_annual), "样本里年化最高"),
                ("平均胜率", _pct(avg_win_rate), "WinRatePct 平均"),
            ],
        ),
        _kpi_group(
            "风险与质量",
            "回撤与风险调整后的稳定性",
            [
                ("平均回撤", _drawdown_pct(avg_drawdown), "DrawdownPct 平均"),
                ("最差回撤", _drawdown_pct(worst_drawdown), "样本里回撤最深"),
                ("平均夏普", _num(avg_sharpe), "SharpeRatio 平均"),
                ("最佳夏普", _num(best_sharpe), "样本里夏普最高"),
            ],
        ),
        _kpi_group(
            "基准对比",
            "策略 vs 自动跑的对照基准（任务配置 benchmarks 决定出现的基准）",
            _benchmark_kpi_items,
        ),
        _kpi_group(
            "研究曲线",
            "成功样本归一合成的等权/重叠曲线",
            [
                ("买持正收益占比", _pct(bh_positive), "B&H 窗口 > 0 比例"),
                ("研究曲线收益", _pct(portfolio_metrics.get("cumulative_return_pct")), "累计收益"),
                ("研究曲线回撤", _drawdown_pct(portfolio_metrics.get("max_drawdown_pct")), "最大回撤"),
                ("研究曲线夏普", _num(portfolio_metrics.get("sharpe_ratio")), "归一日收益年化"),
            ],
        ),
        _kpi_group(
            "资金与盈亏",
            "成功样本的资金 / 收益金额均值（净盈亏正绿负红）",
            [
                ("平均初始资金", _format_amount(avg_total_capital), "TotalCapital 均值"),
                ("平均期末权益", _format_amount(avg_final_equity), "FinalEquity 均值"),
                ("平均净盈亏", _format_amount(avg_net_pnl), "NetPnL 均值"),
                ("平均总费用", _format_amount(avg_transaction_cost), "TransactionCost 均值"),
            ],
        ),
        "</section>",
        _artifact_section(artifact_paths, per_window_runs=succeeded),
    ]

    charts_panel = [
        '<section class="section">',
        f"<h2>{_e(portfolio_title)}</h2>",
        f'<p class="section-note">{_e(portfolio_note)}</p>',
        _portfolio_chart(portfolio_curve),
        "</section>",
        '<section class="section">',
        "<h2>回撤 vs 年化收益（按夏普着色）</h2>",
        scatter_section,
        "</section>",
        '<section class="section">',
        "<h2>每窗口图表画廊</h2>",
        f'<p class="section-note">下方 {len(succeeded)} 张卡对应 {len(succeeded)} 个成功窗口；每张卡内含 3 个 SVG 缩略图（收益曲线 / 回撤 vs 夏普 / K 线+买卖点），点击缩略图在新标签打开大图；完整附件清单见 Tab 4。</p>'
        + _render_run_chart_gallery(succeeded, stem=summary_stem, artifact_paths=artifact_paths),
        "</section>",
    ]

    samples_panel = [
        # 子任务 2：插入 A 股色"逐窗口对比表"（截图样表 1）放在最前；
        # 后面接"指标解读表"（截图样表 2），给阅读者一个"先看 7 列对
        # 比、再看 11 项解读"的递进式阅读体验。
        '<section class="section">',
        "<h2>逐窗口对比</h2>",
        f'<p class="section-note">每行一个窗口，按窗口聚合样本均值。颜色用 A 股惯例（涨红跌绿）；行级 <code>data-window-id</code> 供子任务 5 详情页滚动定位。</p>'
        + _window_regime_table(succeeded),
        "</section>",
        '<section class="section">',
        "<h2>指标解读</h2>",
        f'<p class="section-note">基于"逐窗口对比"做 4 档解读：远超 / 跑赢 / 持平 / 跑输。解读阈值参考 <code>realistic</code> 执行档位与 5 年窗口的常见范围。</p>'
        + _interpretation_table(succeeded),
        "</section>",
        '<section class="section">',
        "<h2>窗口稳定性</h2>",
        _window_table(succeeded),
        "</section>",
        '<section class="section">',
        "<h2>每 run 总资产卡</h2>",
        f'<p class="section-note">{len(succeeded)} 张卡对应 {len(succeeded)} 个成功窗口，每张卡显示初始资金 / 期末权益 / 净盈亏 / 总费用四项金额指标，并附窗口内权益 sparkline。净盈亏正绿负红。</p>'
        + _render_run_asset_cards(succeeded),
        "</section>",
    ]
    if single_rolling and latest_run:
        samples_panel.extend(
            [
                '<section class="section">',
                "<h2>最近窗口</h2>",
                _latest_window_table(latest_run),
                "</section>",
            ]
        )
    samples_panel.extend(
        [
            '<section class="section">',
            "<h2>标的排名</h2>",
            _symbol_table(succeeded),
            "</section>",
            '<section class="section">',
            f'<h2>样本明细（{min(len(runs), 500)} / {len(runs)}）</h2>',
            _run_table(runs[:500]),
            "</section>",
        ]
    )
    if failed:
        samples_panel.extend(
            [
                '<section class="section">',
                "<h2>失败明细</h2>",
                _failed_table(failed[:200]),
                "</section>",
            ]
        )

    attachments_panel = [
        '<section class="section">',
        "<h2>主报告与汇总附件</h2>",
        '<p class="section-note">HTML / CSV / 聚合 SVG 一份；点击路径复制即可在外部编辑器打开。</p>'
        + _artifact_section(artifact_paths, per_window_runs=succeeded),
        "</section>",
    ]
    per_window_lists = {
        "return": "每窗口收益曲线 SVG",
        "sharpe": "每窗口回撤 vs 夏普 SVG",
        "kline": "每窗口 K 线 + 买卖点 SVG",
    }
    per_window_paths: dict[str, list[str]] = {
        "return": list(artifact_paths.get("run_return_paths") or []),
        "sharpe": list(artifact_paths.get("run_sharpe_paths") or []),
        "kline": list(artifact_paths.get("run_kline_paths") or []),
    }
    if any(per_window_paths.values()):
        attachments_panel.append(
            '<section class="section">'
            "<h2>每窗口独立图表附件清单</h2>"
            '<p class="section-note">每个成功窗口 3 张 SVG（收益 / 回撤-夏普 / K 线）。点击文件名在浏览器或 IDE 打开。</p>'
        )
        for kind, label in per_window_lists.items():
            paths = per_window_paths.get(kind) or []
            if not paths:
                continue
            lis = "".join(f"<li><code>{_e(path)}</code></li>" for path in paths)
            attachments_panel.append(
                f'<section class="section"><h3>{_e(label)}（{len(paths)} 个）</h3>'
                f'<div class="table-wrap"><table><tbody>{lis}</tbody></table></div></section>'
            )
        attachments_panel.append("</section>")

    parts = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(title)}</title>",
        "<style>",
        _css(),
        "</style>",
        "</head>",
        "<body>",
        '<main class="report">',
        '<section class="hero">',
        '<div class="hero-top">',
        f'<div class="eyebrow">{_e(report_eyebrow)}</div>',
        _status_badge(succeeded, failed),
        "</div>",
        f"<h1>{_e(title)}</h1>",
        '<dl class="meta-strip">',
        _meta_pair(primary_scope_label, primary_scope_value),
        _meta_pair("信号", payload.get("signal_key")),
        _meta_pair("周期", payload.get("interval")),
        _meta_pair("窗口", f"{payload.get('window_years')} 年滚动 / 共 {payload.get('years_total')} 年"),
        _meta_pair("生成时间", payload.get("generated_at")),
        "</dl>",
        "</section>",
        '<nav class="tabs" role="tablist">',
        '<label for="tab-summary" class="tab">汇总</label>',
        '<label for="tab-charts" class="tab">图表</label>',
        '<label for="tab-samples" class="tab">样本</label>',
        '<label for="tab-attachments" class="tab">附件</label>',
        "</nav>",
        '<input type="radio" name="report-tab" id="tab-summary" class="tab-radio" checked>',
        '<input type="radio" name="report-tab" id="tab-charts" class="tab-radio">',
        '<input type="radio" name="report-tab" id="tab-samples" class="tab-radio">',
        '<input type="radio" name="report-tab" id="tab-attachments" class="tab-radio">',
        '<div class="tab-panels">',
        '<section class="tab-panel" id="panel-summary">',
        "".join(summary_panel),
        "</section>",
        '<section class="tab-panel" id="panel-charts">',
        "".join(charts_panel),
        "</section>",
        '<section class="tab-panel" id="panel-samples">',
        "".join(samples_panel),
        "</section>",
        '<section class="tab-panel" id="panel-attachments">',
        "".join(attachments_panel),
        "</section>",
        "</div>",
        "</main>",
        "</body>",
        "</html>",
    ]
    return "\n".join(parts).encode("utf-8")


def render_pool_backtest_summary_svg(payload: dict[str, object]) -> bytes:
    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    succeeded = [item for item in runs if item.get("status") == "succeeded"]
    returns = [_safe_float(item.get("net_return_pct")) for item in succeeded]
    returns = [item for item in returns if item is not None]
    drawdowns = [_safe_float(item.get("max_drawdown_pct")) for item in succeeded]
    drawdowns = [item for item in drawdowns if item is not None]
    annual_returns = [_safe_float(item.get("annual_return_pct")) for item in succeeded]
    annual_returns = [item for item in annual_returns if item is not None]
    sharpe_ratios = [_safe_float(item.get("sharpe_ratio")) for item in succeeded]
    sharpe_ratios = [item for item in sharpe_ratios if item is not None]
    single_rolling = _is_single_symbol_rolling(payload)
    title = str(payload.get("title") or ("单合约滚动窗口报告" if single_rolling else "合约池信号回测汇总报告"))
    symbol_count = len(set(str(item.get("symbol") or "") for item in runs if item.get("symbol")))
    window_count = len(set(str(item.get("window_label") or "") for item in runs if item.get("window_label")))
    positive_ratio = sum(1 for value in returns if value > 0) / len(returns) * 100 if returns else None
    metrics = [
        ("标的数", str(symbol_count)),
        ("滚动窗口", str(window_count)),
        ("成功样本", f"{len(succeeded)}/{len(runs)}"),
        ("正收益占比", _pct(positive_ratio)),
        ("平均收益", _pct(mean(returns) if returns else None)),
        ("平均年化", _pct(mean(annual_returns) if annual_returns else None)),
        ("平均回撤", _drawdown_pct(mean(drawdowns) if drawdowns else None)),
        ("平均夏普", _num(mean(sharpe_ratios) if sharpe_ratios else None)),
    ]
    cards = []
    for index, (label, value) in enumerate(metrics):
        x = 54 + index % 3 * 360
        y = 210 + index // 3 * 150
        cards.append(
            f'<rect x="{x}" y="{y}" width="320" height="110" rx="{RADIUS["md"]}" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>'
            f'<text x="{x + 24}" y="{y + 36}" font-size="14" fill="{PALETTE["gold"]}" font-weight="700" letter-spacing="1">{_e(label)}</text>'
            f'<text x="{x + 24}" y="{y + 82}" font-size="32" fill="{PALETTE["text"]}" font-weight="700">{_e(value)}</text>'
        )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="620" viewBox="0 0 1200 620">
<rect width="1200" height="620" fill="{PALETTE["bg"]}"/>
<rect x="20" y="20" width="1160" height="580" rx="{RADIUS["lg"]}" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>
<rect x="20" y="20" width="6" height="580" fill="{PALETTE["brand"]}"/>
<circle cx="48" cy="58" r="5" fill="{PALETTE["gold"]}"/>
<text x="64" y="66" font-size="14" fill="{PALETTE["gold"]}" font-weight="700" letter-spacing="2" font-family="Microsoft YaHei, Arial">{'STRATEGY STUDIO CLI ROLLING REPORT' if single_rolling else 'STRATEGY STUDIO CLI POOL REPORT'}</text>
<text x="54" y="120" font-size="34" fill="{PALETTE["text"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_e(title)}</text>
<text x="54" y="162" font-size="18" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">{'标的' if single_rolling else '合约池'}：{_e(payload.get("symbol_pool") if single_rolling else payload.get("pool_name") or payload.get("symbol_pool"))} ｜ 信号：{_e(payload.get("signal_key"))} ｜ 周期：{_e(payload.get("interval"))}</text>
{''.join(cards)}
<text x="54" y="560" font-size="14" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">生成时间：{_e(payload.get("generated_at"))}。SVG 为摘要版，完整明细请导出 HTML 或 CSV。</text>
</svg>"""
    return svg.encode("utf-8")


def render_pool_backtest_summary_csv(payload: dict[str, object]) -> bytes:
    runs = [dict(item) for item in payload.get("runs") or [] if isinstance(item, dict)]
    benchmark_keys = _resolve_benchmark_keys(payload)
    buffer = io.StringIO()
    keys = [
        "symbol",
        "name",
        "window_label",
        "validation_start",
        "validation_end",
        "status",
        "net_return_pct",
        "annual_return_pct",
        "benchmark_return_pct",
        "excess_return_pct",
        "max_drawdown_pct",
        "sharpe_ratio",
        "win_rate_pct",
        "trade_count",
        "signal_event_count",
        "total_capital",
        "final_equity",
        "net_pnl",
        "gross_profit",
        "gross_loss",
        "transaction_cost",
        "slippage_cost",
        "position_sizing_kind",
        "risk_per_trade_pct",
    ]
    # 按 ``benchmark_keys`` 顺序展开基准列；6 列 × N 个 key = N*6 列。
    for bm_key in benchmark_keys:
        for suffix in (
            "return_pct",
            "final_equity",
            "max_drawdown_pct",
            "sharpe_ratio",
            "trade_count",
            "transaction_cost",
        ):
            keys.append(f"{bm_key}_{suffix}")
    keys.extend(
        [
            "entry_event_types",
            "exit_event_types",
            "execution_profile",
            "commission_bps",
            "slippage_bps",
            "job_id",
            "report_id",
            "error_message",
        ]
    )
    buffer.write(",".join(keys) + "\n")
    for item in runs:
        buffer.write(",".join(_csv_cell(_csv_value(item.get(key))) for key in keys))
        buffer.write("\n")
    return buffer.getvalue().encode("utf-8-sig")


def render_pool_symbol_summary_csv(payload: dict[str, object]) -> bytes:
    rows = build_pool_symbol_summary_rows(payload)
    buffer = io.StringIO()
    buffer.write(
        "symbol,name,sample_count,avg_return_pct,avg_annual_return_pct,"
        "avg_max_drawdown_pct,avg_sharpe_ratio,avg_win_rate_pct,positive_ratio_pct,"
        "avg_final_equity,avg_net_pnl,avg_gross_profit,avg_transaction_cost\n"
    )
    for item in rows:
        buffer.write(",".join(_csv_cell(item.get(key)) for key in [
            "symbol",
            "name",
            "sample_count",
            "avg_return_pct",
            "avg_annual_return_pct",
            "avg_max_drawdown_pct",
            "avg_sharpe_ratio",
            "avg_win_rate_pct",
            "positive_ratio_pct",
            "avg_final_equity",
            "avg_net_pnl",
            "avg_gross_profit",
            "avg_transaction_cost",
        ]))
        buffer.write("\n")
    return buffer.getvalue().encode("utf-8-sig")


def render_pool_window_summary_csv(payload: dict[str, object]) -> bytes:
    rows = build_pool_window_summary_rows(payload)
    buffer = io.StringIO()
    buffer.write(
        "window_label,sample_count,avg_return_pct,avg_annual_return_pct,"
        "avg_max_drawdown_pct,avg_sharpe_ratio,positive_ratio_pct,"
        "return_delta_pct,drawdown_delta_pct,sharpe_delta,"
        "avg_final_equity,avg_net_pnl,avg_transaction_cost\n"
    )
    for item in rows:
        buffer.write(",".join(_csv_cell(item.get(key)) for key in [
            "window_label",
            "sample_count",
            "avg_return_pct",
            "avg_annual_return_pct",
            "avg_max_drawdown_pct",
            "avg_sharpe_ratio",
            "positive_ratio_pct",
            "return_delta_pct",
            "drawdown_delta_pct",
            "sharpe_delta",
            "avg_final_equity",
            "avg_net_pnl",
            "avg_transaction_cost",
        ]))
        buffer.write("\n")
    return buffer.getvalue().encode("utf-8-sig")


def render_pool_backtest_portfolio_csv(payload: dict[str, object]) -> bytes:
    rows = build_pool_portfolio_curve(payload)
    buffer = io.StringIO()
    buffer.write("curve_time,normalized_equity,return_pct,drawdown_pct,sample_coverage\n")
    for item in rows:
        buffer.write(",".join(_csv_cell(item.get(key)) for key in [
            "curve_time",
            "normalized_equity",
            "return_pct",
            "drawdown_pct",
            "sample_coverage",
        ]))
        buffer.write("\n")
    return buffer.getvalue().encode("utf-8-sig")


def render_pool_backtest_rolling_curve_csv(payload: dict[str, object]) -> bytes:
    """单合约滚动报告的研究曲线 CSV；字段与旧 portfolio CSV 完全一致。"""

    return render_pool_backtest_portfolio_csv(payload)


def render_pool_backtest_manifest_json(payload: dict[str, object]) -> bytes:
    """导出报告复现所需的轻量 manifest，不携带完整曲线和样本明细。"""

    manifest = {
        "report_kind": payload.get("report_kind") or "symbol_pool_rolling",
        "title": payload.get("title"),
        "symbol": payload.get("symbol_pool") if _is_single_symbol_rolling(payload) else None,
        "symbol_pool": payload.get("symbol_pool"),
        "pool_name": payload.get("pool_name"),
        "signal_key": payload.get("signal_key"),
        "signal_parameters": payload.get("signal_parameters") or {},
        "signal_parameter_hash": payload.get("signal_parameter_hash"),
        "entry_event_types": payload.get("entry_event_types") or [],
        "exit_event_types": payload.get("exit_event_types") or [],
        "interval": payload.get("interval"),
        "provider": payload.get("provider") or payload.get("market_data_provider") or "yahoo",
        "adjustment_kind": payload.get("adjustment_kind") or payload.get("market_data_adjustment_kind") or "raw",
        "years_total": payload.get("years_total"),
        "window_years": payload.get("window_years"),
        "step_years": payload.get("step_years"),
        "execution_profile": payload.get("execution_profile"),
        "commission_bps": payload.get("commission_bps"),
        "slippage_bps": payload.get("slippage_bps"),
        "max_position_ratio": payload.get("max_position_ratio"),
        "stop_loss_pct": payload.get("stop_loss_pct"),
        "cooldown_bars": payload.get("cooldown_bars"),
        "benchmark": payload.get("benchmark"),
        "left_side_policy": payload.get("left_side_policy"),
        "force_exit_loss_pct": payload.get("force_exit_loss_pct"),
        "generated_at": payload.get("generated_at"),
        "elapsed_seconds": payload.get("elapsed_seconds"),
        "source_label": payload.get("data_source") or payload.get("source_label"),
        "source_kline_rows": payload.get("kline_rows"),
        "preloaded_signal_events": payload.get("preloaded_signal_events"),
        "run_count": len([item for item in payload.get("runs") or [] if isinstance(item, dict)]),
    }
    return json.dumps(manifest, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def render_pool_backtest_charts_svg(payload: dict[str, object]) -> bytes:
    portfolio = build_pool_portfolio_curve(payload)
    succeeded = [
        dict(item)
        for item in payload.get("runs") or []
        if isinstance(item, dict) and item.get("status") == "succeeded"
    ]
    scatter = _render_pool_scatter_svg(succeeded, width=960, height=180)
    return_points = [(str(row.get("curve_time")), float(row.get("return_pct") or 0.0)) for row in portfolio]
    drawdown_points = [(str(row.get("curve_time")), float(row.get("drawdown_pct") or 0.0)) for row in portfolio]
    width, height = 1080, 920
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="100%" height="100%" fill="{PALETTE["bg"]}"/>',
        f'<text x="40" y="48" font-size="22" fill="{PALETTE["text"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_e(payload.get("title") or "合约池图表附件")}</text>',
        f'<text x="40" y="76" font-size="13" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">等权组合曲线为研究口径，不代表可交易指数。</text>',
        _chart_card_svg("等权组合收益曲线", _svg_line_chart(return_points, width=960, height=210, value_format="pct", color=PALETTE["brand"]), x=40, y=105, width=1000, height=260),
        _chart_card_svg("等权组合回撤曲线", _svg_line_chart(drawdown_points, width=960, height=190, value_format="pct", color=PALETTE["neg"], baseline=0.0), x=40, y=390, width=1000, height=240),
        _chart_card_svg("回撤 vs 年化收益", scatter, x=40, y=655, width=1000, height=230),
        "</svg>",
    ]
    return "".join(svg).encode("utf-8")


def _window_table(runs: list[dict[str, object]]) -> str:
    body = []
    for item in build_pool_window_summary_rows({"runs": runs}):
        body.append(
            "<tr>"
            f"<td>{_e(item.get('window_label'))}</td>"
            f"<td class=\"num\">{_e(item.get('sample_count'))}</td>"
            f"<td class=\"num\">{_pct(item.get('avg_return_pct'))}</td>"
            f"<td class=\"num\">{_pct(item.get('avg_annual_return_pct'))}</td>"
            f"<td class=\"num\">{_drawdown_pct(item.get('avg_max_drawdown_pct'))}</td>"
            f"<td class=\"num\">{_num(item.get('avg_sharpe_ratio'))}</td>"
            f"<td class=\"num\">{_pct(item.get('positive_ratio_pct'))}</td>"
            f"<td class=\"num\">{_pct(item.get('return_delta_pct'))}</td>"
            f"<td class=\"num\">{_drawdown_delta(item.get('drawdown_delta_pct'))}</td>"
            f"<td class=\"num\">{_num(item.get('sharpe_delta'))}</td>"
            "</tr>"
        )
    return _table(
        ["窗口", "成功样本", "平均收益", "平均年化", "平均回撤", "平均夏普", "正收益占比", "收益变化", "回撤变化", "夏普变化"],
        body,
    )


# 子任务 2：A 股色板（涨红跌绿），仅用于新窗口对比表与解读表，与旧
# ``tone-pos / tone-neg``（绿涨红跌）共存不互相覆盖。
WIN_TONE_UP = "#c0392b"          # +xxx% 红
WIN_TONE_UP_BG = "#fbeae8"       # 涨背景
WIN_TONE_DOWN = "#1e8449"        # -xxx% 绿
WIN_TONE_DOWN_BG = "#e7f3ec"     # 跌背景


def _win_tone_class(value: float | None) -> str:
    """A 股惯例：正数 / 涨 → 红，负数 / 跌 → 绿。"""

    if value is None:
        return ""
    if value > 0:
        return "win-up"
    if value < 0:
        return "win-down"
    return ""


def _render_window_regime_rows(rows: list[dict[str, object]]) -> list[str]:
    """渲染 A 股色的逐窗口对比表行，行可点击（行级 ``data-window-id``）。

    列：窗口 / 市场环境 / 买入持有 / 策略收益 / 超额收益 / 年化 / 胜率。
    颜色：A 股惯例（+红 -绿）。
    """

    body: list[str] = []
    for item in rows:
        label = str(item.get("window_label") or "")
        regime = str(item.get("window_regime") or "-")
        buy_hold = _safe_float(item.get("avg_buy_hold_return_pct"))
        net = _safe_float(item.get("avg_return_pct"))
        excess = _safe_float(item.get("avg_excess_return_pct"))
        annual = _safe_float(item.get("avg_annual_return_pct"))
        win_rate = _safe_float(item.get("avg_win_rate_pct"))
        body.append(
            "<tr"
            f' data-window-id="{_e(label)}"'
            f' data-run-id="{_e(str(item.get("window_label") or ""))}"'
            ' class="window-regime-row"'
            ' tabindex="0"'
            ' role="button"'
            ' aria-label="点击跳转到对应窗口的解读与图表"'
            ">"
            f"<td>{_e(label)}</td>"
            f"<td>{_e(regime)}</td>"
            f'<td class="num {_win_tone_class(buy_hold)}">{_pct(buy_hold)}</td>'
            f'<td class="num {_win_tone_class(net)}">{_pct(net)}</td>'
            f'<td class="num {_win_tone_class(excess)}">{_pct(excess)}</td>'
            f'<td class="num {_win_tone_class(annual)}">{_pct(annual)}</td>'
            f'<td class="num">{_pct(win_rate)}</td>'
            "</tr>"
        )
    return body


def _window_regime_table(runs: list[dict[str, object]]) -> str:
    """A 股色逐窗口对比表（截图样表 1）。

    复用了 ``build_pool_window_summary_rows`` 的字段，新增：
    - 整行可点击（行级 ``data-window-id``，纯展示，详情入口留待子任务 5）；
    - A 股色涨红跌绿（与原 ``tone-pos / tone-neg`` 互不影响）。
    """

    rows = build_pool_window_summary_rows({"runs": runs})
    body = _render_window_regime_rows(rows)
    return _table(
        ["窗口", "市场环境", "买入持有", "策略收益", "超额收益", "年化", "胜率"],
        body,
    )


def _interpret_value(
    value: float | None,
    higher_is_better: bool,
    thresholds: tuple[float, float] = (0.0, 0.0),
) -> tuple[str, str]:
    """根据数值 + 方向 + 阈值返回 ``(label, detail)``。

    解读档位固定 4 档：远超 / 跑赢 / 持平 / 跑输。``higher_is_better`` 控
    制方向，``thresholds`` 给"持平"的中性区间（默认 0 / 0 表示按符号
    切分）。
    """

    if value is None:
        return "持平", "数据缺失，按持平处理。"
    upper, lower = thresholds
    if higher_is_better:
        if value >= upper:
            return "远超", f"高于阈值 {upper:g}，显著超过基准。"
        if value > lower:
            return "跑赢", f"在 {lower:g} ~ {upper:g} 之间，略有优势。"
        if value == 0:
            return "持平", "与基准持平。"
        return "跑输", f"低于 {lower:g}，相对基准落后。"
    # 越低越好（如最大回撤、风险敞口）；value 越负越好。
    if value <= lower:
        return "远超", f"低于阈值 {lower:g}，风险控制显著好于基准。"
    if value < upper:
        return "跑赢", f"在 {lower:g} ~ {upper:g} 之间，风险略低。"
    if value == 0:
        return "持平", "与基准持平。"
    return "跑输", f"高于 {upper:g}，风险显著偏大。"


def _interpretation_table(runs: list[dict[str, object]]) -> str:
    """指标解读表（截图样表 2）：11 个核心指标 + 4 档解读。

    列：指标 / 数值 / 解读。
    行：7 个收益与质量 + 4 个风险与稳定性。
    颜色：数值列用 A 股色（涨红跌绿），解读列按"远超 / 跑赢 / 持平 /
    跑输"打 tone-up / tone-down 标签。
    """

    rows = build_pool_window_summary_rows({"runs": runs})
    if not rows:
        return _table(
            ["指标", "数值", "解读"],
            ['<tr><td colspan="3" class="empty">无成功窗口，跳过解读。</td></tr>'],
        )

    avg_return = _safe_float(_aggregate(rows, "avg_return_pct"))
    avg_buy_hold = _safe_float(_aggregate(rows, "avg_buy_hold_return_pct"))
    avg_excess = _safe_float(_aggregate(rows, "avg_excess_return_pct"))
    avg_annual = _safe_float(_aggregate(rows, "avg_annual_return_pct"))
    avg_win_rate = _safe_float(_aggregate(rows, "avg_win_rate_pct"))
    avg_drawdown = _safe_float(_aggregate(rows, "avg_max_drawdown_pct"))
    avg_sharpe = _safe_float(_aggregate(rows, "avg_sharpe_ratio"))
    avg_peak = _safe_float(_aggregate(rows, "avg_peak_return_pct_in_window"))
    avg_trough = _safe_float(_aggregate(rows, "avg_trough_return_pct_in_window"))
    positive_ratio = _safe_float(_aggregate(rows, "positive_ratio_pct"))
    avg_final_equity = _safe_float(_aggregate(rows, "avg_final_equity"))

    # 4 档解读：阈值与基准参考执行档位 = realistic, 5 年窗口。
    interpretation: list[tuple[str, str | None, tuple[str, str], bool]] = [
        # (label, value, (interpret_label, detail), higher_is_better)
        ("平均买入持有收益", avg_buy_hold, _interpret_value(avg_buy_hold, higher_is_better=True, thresholds=(20.0, 0.0)), True),
        ("平均策略收益", avg_return, _interpret_value(avg_return, higher_is_better=True, thresholds=(20.0, 0.0)), True),
        ("平均超额收益", avg_excess, _interpret_value(avg_excess, higher_is_better=True, thresholds=(10.0, -10.0)), True),
        ("平均年化", avg_annual, _interpret_value(avg_annual, higher_is_better=True, thresholds=(8.0, 0.0)), True),
        ("平均胜率", avg_win_rate, _interpret_value(avg_win_rate, higher_is_better=True, thresholds=(50.0, 30.0)), True),
        ("正收益样本占比", positive_ratio, _interpret_value(positive_ratio, higher_is_better=True, thresholds=(70.0, 50.0)), True),
        ("平均期末权益", avg_final_equity, _interpret_value(avg_final_equity, higher_is_better=True, thresholds=(250000.0, 200000.0)), True),
        ("平均最大回撤", avg_drawdown, _interpret_value(avg_drawdown, higher_is_better=False, thresholds=(-25.0, -40.0)), False),
        ("平均夏普", avg_sharpe, _interpret_value(avg_sharpe, higher_is_better=True, thresholds=(0.5, 0.0)), True),
        ("窗口期最高浮盈", avg_peak, _interpret_value(avg_peak, higher_is_better=True, thresholds=(20.0, 5.0)), True),
        ("窗口期最深浮亏", avg_trough, _interpret_value(avg_trough, higher_is_better=False, thresholds=(-10.0, -25.0)), False),
    ]

    body: list[str] = []
    for label, value, (interp_label, detail), higher_is_better in interpretation:
        if value is None:
            value_cell = '<td class="num">—</td>'
            interp_cell = '<td>持平（数据缺失）</td>'
        else:
            value_cell = f'<td class="num {_win_tone_class(value)}">{_format_value_for_interpretation(label, value)}</td>'
            interp_cell = (
                f'<td><span class="interp-tag {interp_label}">{_e(interp_label)}</span>'
                f'<span class="interp-detail">{_e(detail)}</span></td>'
            )
        body.append(f"<tr><td>{_e(label)}</td>{value_cell}{interp_cell}</tr>")

    return _table(["指标", "数值", "解读"], body)


def _aggregate(rows: list[dict[str, object]], key: str) -> float | None:
    """对 ``build_pool_window_summary_rows`` 输出按 key 做整体均值。"""

    values = _numbers(item.get(key) for item in rows)
    return mean(values) if values else None


def _format_value_for_interpretation(label: str, value: float) -> str:
    """根据指标语义挑出"百分比"或"金额"两种格式。"""

    if "权益" in label or "盈亏" in label:
        return _format_amount(value)
    return _pct(value)


def _symbol_table(runs: list[dict[str, object]]) -> str:
    ranked = build_pool_symbol_summary_rows({"runs": runs})
    body = [
        "<tr>"
        f"<td>{_e(item['symbol'])}</td>"
        f"<td>{_e(item['name'])}</td>"
        f"<td class=\"num\">{item['sample_count']}</td>"
        f"<td class=\"num\">{_pct(item['avg_return_pct'])}</td>"
        f"<td class=\"num\">{_pct(item['avg_annual_return_pct'])}</td>"
        f"<td class=\"num\">{_drawdown_pct(item['avg_max_drawdown_pct'])}</td>"
        f"<td class=\"num\">{_num(item['avg_sharpe_ratio'])}</td>"
        f"<td class=\"num\">{_pct(item['positive_ratio_pct'])}</td>"
        "</tr>"
        for item in ranked[:100]
    ]
    return _table(
        ["代码", "名称", "成功窗口", "平均收益", "平均年化", "平均回撤", "平均夏普", "正收益占比"],
        body,
    )


def _run_asset_mini_kpi(label: str, value: object, *, tone: str = "") -> str:
    tone_class = f" {tone}" if tone else ""
    return (
        f'<div class="run-asset-mini">'
        f'<span class="run-asset-mini-label">{_e(label)}</span>'
        f'<strong class="run-asset-mini-value{tone_class}">{_format_amount(value)}</strong>'
        "</div>"
    )


def _render_run_asset_card(run: dict[str, object]) -> str:
    """单 run 总资产卡：标题 + 4 个金额 KPI + mini 权益曲线 sparkline。

    展示字段：初始资金 / 期末权益 / 净盈亏 / 总费用。期末权益与净盈亏按
    ``_asset_tone_class`` 着色（正绿负红），总费用保持中性。
    """

    symbol = _e(str(run.get("symbol") or ""))
    window_label = _e(str(run.get("window_label") or ""))
    return_pct = _safe_float(run.get("net_return_pct"))
    annual_return_pct = _safe_float(run.get("annual_return_pct"))
    equity_curve = run.get("equity_curve") or []
    sparkline_points: list[tuple[str, float]] = []
    last_curve_equity: float | None = None
    for row in equity_curve:
        if not isinstance(row, dict):
            continue
        equity = _safe_float(row.get("equity"))
        if equity is None or equity <= 0:
            continue
        time_label = str(row.get("curve_time") or "")[:10]
        if not time_label:
            continue
        sparkline_points.append((time_label, equity))
        last_curve_equity = equity
    sparkline_svg = ""
    if sparkline_points:
        sparkline_svg = (
            '<div class="run-asset-sparkline" aria-label="窗口权益走势">'
            + _svg_line_chart(
                sparkline_points,
                width=320,
                height=80,
                value_format="plain",
                color=PALETTE["brand"],
                baseline=None,
            )
            + "</div>"
        )
    elif last_curve_equity is not None:
        sparkline_svg = f'<div class="run-asset-sparkline empty">期末权益 {_format_amount(last_curve_equity)}</div>'

    subtitle = (
        f"{window_label} · 收益 {_pct(return_pct)} · 年化 {_pct(annual_return_pct)}"
        if return_pct is not None
        else window_label
    )
    return (
        '<article class="run-asset-card">'
        f'<header class="run-asset-head"><h4>{symbol}</h4><span class="run-asset-sub">{subtitle}</span></header>'
        '<div class="run-asset-grid">'
        + _run_asset_mini_kpi("初始资金", run.get("total_capital"))
        + _run_asset_mini_kpi(
            "期末权益",
            run.get("final_equity"),
            tone=_asset_tone_class("期末权益", run.get("final_equity")),
        )
        + _run_asset_mini_kpi(
            "净盈亏",
            run.get("net_pnl"),
            tone=_asset_tone_class("净盈亏", run.get("net_pnl")),
        )
        + _run_asset_mini_kpi("总费用", run.get("transaction_cost"))
        + "</div>"
        + sparkline_svg
        + "</article>"
    )


def _render_run_asset_cards(succeeded_runs: list[dict[str, object]]) -> str:
    """为所有成功 run 渲染一组总资产卡。"""

    if not succeeded_runs:
        return '<div class="empty">暂无成功 run 可展示。</div>'
    cards = "".join(_render_run_asset_card(run) for run in succeeded_runs)
    return f'<div class="run-asset-grid-wrapper">{cards}</div>'


def _run_chart_card(stem: str, run: dict[str, object], *, artifact_paths: dict[str, str] | None = None) -> str:
    """图表 Tab 里单窗口的缩略图卡片：标题 + 3 个 SVG 缩略图 + 跳转到附件链接。

    ``stem`` 参数目前保留仅为兼容旧调用方；新版产物目录布局下，per-window SVG 全部
    在 ``windows/<symbol>.<window_safe>/{kind}.svg``，主报告与附件在 ``<stem>/`` 根，
    因此卡片内的 ``<img>`` 走固定相对路径 ``windows/<symbol>.<window_safe>/<kind>.svg``。
    """

    symbol = _e(str(run.get("symbol") or ""))
    window_label = _e(str(run.get("window_label") or ""))
    return_pct = _safe_float(run.get("net_return_pct"))
    final_equity = _safe_float(run.get("final_equity"))
    window_safe = _safe_window_label_for_filename(str(run.get("window_label") or ""))
    symbol_safe = str(run.get("symbol") or "unknown").replace(".", "_").replace("/", "_")

    subtitle = (
        f"{window_label} · 收益 {_pct(return_pct)} · 期末权益 {_format_amount(final_equity)}"
        if return_pct is not None and final_equity is not None
        else window_label
    )
    thumbs = []
    chart_legend = [
        ("return", "收益曲线"),
        ("sharpe", "回撤 vs 夏普"),
        ("kline", "K 线 + 买卖点"),
    ]
    for kind, label in chart_legend:
        rel_path = f"windows/{symbol_safe}.{window_safe}/{kind}.svg"
        thumbs.append(
            f'<figure class="run-chart-thumb">'
            f'<figcaption>{_e(label)}</figcaption>'
            f'<img src="{_e(rel_path)}" alt="{_e(symbol)} · {_e(window_label)} · {_e(label)}" loading="lazy" />'
            "</figure>"
        )
    links: list[str] = []
    if artifact_paths:
        for key, label in (
            ("charts_svg", "聚合 charts.svg"),
            ("manifest_json", "复现清单 JSON"),
            ("runs_csv", "样本明细 CSV"),
        ):
            value = artifact_paths.get(key)
            if value:
                # artifact_paths 是绝对 / 相对报告根目录的路径，对 HTML 而言就是根相对 URL。
                # 卡片里只展示文本，不做跳转（实际下载可在外层附件 Tab 完成）。
                links.append(f'<li><span>{_e(label)}</span></li>')
    links_html = (
        f'<ul class="run-chart-links">{"".join(links)}</ul>'
        if links
        else ""
    )
    return (
        '<article class="run-chart-card">'
        f'<header class="run-chart-head"><h4>{symbol} · {window_label}</h4>'
        f'<span class="run-chart-sub">{subtitle}</span></header>'
        f'<div class="run-chart-thumbs">{"".join(thumbs)}</div>'
        + links_html +
        "</article>"
    )


def _render_run_chart_gallery(
    runs: list[dict[str, object]],
    *,
    stem: str,
    artifact_paths: dict[str, str] | None,
) -> str:
    """Tab 2 图表画廊：对每个成功 run 渲染一张缩略图卡。"""

    succeeded = [item for item in runs if item.get("status") == "succeeded"]
    if not succeeded:
        return '<div class="empty">暂无成功 run 可展示图表。</div>'
    cards = "".join(
        _run_chart_card(stem, run, artifact_paths=artifact_paths)
        for run in succeeded
    )
    return f'<div class="run-chart-gallery">{cards}</div>'


def _run_table(runs: list[dict[str, object]]) -> str:
    benchmark_keys = _resolve_benchmark_keys({"runs": runs})
    body = [
        "<tr>"
        f"<td>{_e(item.get('symbol'))}</td>"
        f"<td>{_e(item.get('window_label'))}</td>"
        f"<td>{_e(item.get('status'))}</td>"
        f"<td class=\"num\">{_pct(item.get('net_return_pct'))}</td>"
        f"<td class=\"num\">{_pct(item.get('annual_return_pct'))}</td>"
        + "".join(
            f"<td class=\"num\">{_pct(item.get(f'{bm_key}_return_pct'))}</td>"
            for bm_key in benchmark_keys
        )
        + f"<td class=\"num\">{_pct(item.get('excess_return_pct'))}</td>"
        f"<td class=\"num\">{_drawdown_pct(item.get('max_drawdown_pct'))}</td>"
        f"<td class=\"num\">{_num(item.get('sharpe_ratio'))}</td>"
        f"<td class=\"num\">{_pct(item.get('win_rate_pct'))}</td>"
        f"<td class=\"num\">{_e(item.get('signal_event_count') or '')}</td>"
        f"<td class=\"num\">{_e(item.get('trade_count'))}</td>"
        f"<td class=\"num\">{_format_amount(item.get('total_capital'))}</td>"
        f"<td class=\"num {_asset_tone_class('期末权益', item.get('final_equity'))}\">{_format_amount(item.get('final_equity'))}</td>"
        f"<td class=\"num {_asset_tone_class('净盈亏', item.get('net_pnl'))}\">{_format_amount(item.get('net_pnl'))}</td>"
        f"<td class=\"num\">{_format_amount(item.get('transaction_cost'))}</td>"
        f"<td class=\"num\">{_e(item.get('report_id') or '')}</td>"
        "</tr>"
        for item in runs
    ]
    benchmark_header_labels = [_BENCHMARK_TABLE_LABELS.get(k, k) for k in benchmark_keys]
    return _table(
        [
            "代码", "窗口", "状态",
            "收益", "年化", *benchmark_header_labels, "超额",
            "回撤", "夏普", "胜率", "事件数", "交易数",
            "初始资金", "期末权益", "净盈亏", "总费用",
            "报告ID",
        ],
        body,
    )


def _failed_table(runs: list[dict[str, object]]) -> str:
    body = [
        "<tr>"
        f"<td>{_e(item.get('symbol'))}</td>"
        f"<td>{_e(item.get('window_label'))}</td>"
        f"<td>{_e(item.get('error_message'))}</td>"
        "</tr>"
        for item in runs
    ]
    return _table(["代码", "窗口", "错误"], body)


def _portfolio_chart(rows: list[dict[str, object]]) -> str:
    if not rows:
        return '<div class="empty">暂无权益曲线数据，无法合成等权组合。</div>'
    return_points = [(str(row.get("curve_time")), float(row.get("return_pct") or 0.0)) for row in rows]
    drawdown_points = [(str(row.get("curve_time")), float(row.get("drawdown_pct") or 0.0)) for row in rows]
    coverage_points = [(str(row.get("curve_time")), float(row.get("sample_coverage") or 0.0)) for row in rows]
    return (
        '<div class="portfolio-grid">'
        f'<div class="portfolio-chart"><h3>组合收益</h3>{_html_line_chart(return_points, value_format="pct", color=PALETTE["brand"])}</div>'
        f'<div class="portfolio-chart"><h3>组合回撤</h3>{_html_line_chart(drawdown_points, value_format="pct", color=PALETTE["neg"], baseline=0.0)}</div>'
        f'<div class="portfolio-chart"><h3>样本覆盖</h3>{_html_line_chart(coverage_points, value_format="plain", color=PALETTE["gold"], baseline=None)}</div>'
        "</div>"
    )


def _html_line_chart(
    points: list[tuple[str, float]],
    *,
    value_format: str,
    color: str,
    baseline: float | None = 0.0,
) -> str:
    if not points:
        return '<div class="empty">暂无数据</div>'
    return f'<svg class="line-svg" viewBox="0 0 960 240" role="img">{_svg_line_chart(points, width=960, height=240, value_format=value_format, color=color, baseline=baseline)}</svg>'


def _svg_line_chart(
    points: list[tuple[str, float]],
    *,
    width: int,
    height: int,
    value_format: str,
    color: str,
    baseline: float | None = 0.0,
) -> str:
    if not points:
        return f'<text x="20" y="80" font-size="13" fill="{PALETTE["muted"]}">暂无数据</text>'
    margin_left, margin_right, margin_top, margin_bottom = 64, 24, 24, 42
    plot_w = width - margin_left - margin_right
    plot_h = height - margin_top - margin_bottom
    values = [float(value) for _, value in points]
    y_min, y_max = min(values), max(values)
    if baseline is not None:
        y_min = min(y_min, baseline)
        y_max = max(y_max, baseline)
    if y_min == y_max:
        y_min -= 1.0
        y_max += 1.0
    pad = (y_max - y_min) * 0.05
    y_min -= pad
    y_max += pad
    y_span = y_max - y_min or 1.0

    def px(index: int) -> float:
        return margin_left + plot_w * index / max(len(points) - 1, 1)

    def py(value: float) -> float:
        return margin_top + plot_h - ((value - y_min) / y_span) * plot_h

    parts: list[str] = []
    for idx in range(5):
        gy = margin_top + plot_h * idx / 4
        tick = y_max - y_span * idx / 4
        parts.append(f'<line x1="{margin_left}" y1="{gy:.2f}" x2="{margin_left + plot_w}" y2="{gy:.2f}" stroke="{PALETTE["line"]}" stroke-width="1"/>')
        parts.append(f'<text x="{margin_left - 8}" y="{gy + 4:.2f}" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">{_axis_value(tick, value_format)}</text>')
    if baseline is not None and y_min <= baseline <= y_max:
        by = py(baseline)
        parts.append(f'<line x1="{margin_left}" y1="{by:.2f}" x2="{margin_left + plot_w}" y2="{by:.2f}" stroke="{PALETTE["chart-baseline"]}" stroke-dasharray="4 4"/>')
    polyline = " ".join(f"{px(idx):.2f},{py(value):.2f}" for idx, (_, value) in enumerate(points))
    parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.2" points="{polyline}"/>')
    for tick_idx in sorted({0, len(points) // 2, len(points) - 1}):
        label = points[tick_idx][0][:10]
        parts.append(f'<text x="{px(tick_idx):.2f}" y="{height - 14}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">{_e(label)}</text>')
    last_value = points[-1][1]
    parts.append(f'<circle cx="{px(len(points) - 1):.2f}" cy="{py(last_value):.2f}" r="4" fill="{color}"/>')
    parts.append(f'<text x="{width - 28}" y="{py(last_value) - 8:.2f}" text-anchor="end" font-size="12" fill="{PALETTE["text"]}">终值 {_axis_value(last_value, value_format)}</text>')
    return "".join(parts)


def _render_pool_scatter_svg(succeeded: list[dict[str, object]], *, width: int, height: int) -> str:
    points = []
    for item in succeeded:
        drawdown = _safe_float(item.get("max_drawdown_pct"))
        annual = _safe_float(item.get("annual_return_pct"))
        sharpe = _safe_float(item.get("sharpe_ratio")) or 0.0
        if drawdown is None or annual is None:
            continue
        points.append({"x": abs(drawdown), "y": annual, "sharpe": sharpe, "label": f"{item.get('symbol', '-')} / {item.get('window_label', '-')}"})
    if not points:
        return f'<text x="20" y="80" font-size="13" fill="{PALETTE["muted"]}">暂无散点数据</text>'
    margin_left, margin_right, margin_top, margin_bottom = 64, 20, 18, 40
    plot_w = width - margin_left - margin_right
    plot_h = height - margin_top - margin_bottom
    x_max = max(float(p["x"]) for p in points) or 1.0
    ys = [float(p["y"]) for p in points]
    y_min, y_max = min(ys), max(ys)
    if y_min == y_max:
        y_min -= 1.0
        y_max += 1.0
    y_span = y_max - y_min or 1.0

    def x_to_px(value: float) -> float:
        return margin_left + value / x_max * plot_w

    def y_to_px(value: float) -> float:
        return margin_top + plot_h - (value - y_min) / y_span * plot_h

    parts: list[str] = []
    for idx in range(5):
        gy = margin_top + plot_h * idx / 4
        parts.append(f'<line x1="{margin_left}" y1="{gy:.2f}" x2="{margin_left + plot_w}" y2="{gy:.2f}" stroke="{PALETTE["line"]}" stroke-width="1"/>')
    for point in points:
        color = _sharpe_color(float(point["sharpe"]))
        parts.append(
            f'<circle cx="{x_to_px(float(point["x"])):.2f}" cy="{y_to_px(float(point["y"])):.2f}" r="4.5" fill="{color}" fill-opacity="0.72" stroke="{PALETTE["text"]}" stroke-width="0.7">'
            f'<title>{_e(point["label"])}</title></circle>'
        )
    parts.append(f'<text x="{margin_left + plot_w / 2:.2f}" y="{height - 10}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">最大回撤绝对值</text>')
    parts.append(f'<text x="12" y="{margin_top + plot_h / 2:.2f}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}" transform="rotate(-90 12 {margin_top + plot_h / 2:.2f})">年化收益</text>')
    return "".join(parts)


def _chart_card_svg(title: str, inner: str, *, x: int, y: int, width: int, height: int) -> str:
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="12" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>'
        f'<text x="{x + 18}" y="{y + 28}" font-size="16" fill="{PALETTE["brand"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_e(title)}</text>'
        f'<g transform="translate({x + 18},{y + 42})">{inner}</g>'
    )


def _per_window_card_svg(
    *,
    title: str,
    subtitle: str,
    inner_svg: str,
    width: int,
    height: int,
    empty_text: str = "暂无数据",
) -> str:
    """单窗口独立 SVG 的卡片外壳，标题 + 副标题 + 内嵌图。"""

    safe_inner = inner_svg or (
        f'<text x="50%" y="50%" text-anchor="middle" font-size="13" fill="{PALETTE["muted"]}">{_e(empty_text)}</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="{PALETTE["bg"]}"/>'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="{PALETTE["card"]}"/>'
        f'<rect x="0" y="0" width="6" height="{height}" fill="{PALETTE["brand"]}"/>'
        f'<text x="20" y="32" font-size="16" fill="{PALETTE["brand"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_e(title)}</text>'
        f'<text x="20" y="54" font-size="11" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">{_e(subtitle)}</text>'
        f"{safe_inner}"
        "</svg>"
    )


def _render_run_return_curve_svg(run: dict[str, object]) -> bytes:
    """单窗口收益曲线 SVG：横轴时间、纵轴权益金额 + 末点收益率与期末权益标注。"""

    curve = run.get("equity_curve") or []
    points: list[tuple[str, float]] = []
    last_return_pct: float | None = None
    last_equity: float | None = None
    last_time: str = ""
    for row in curve:
        if not isinstance(row, dict):
            continue
        equity = _safe_float(row.get("equity"))
        if equity is None or equity <= 0:
            continue
        time_label = str(row.get("curve_time") or "")[:10]
        if not time_label:
            continue
        points.append((time_label, equity))
        last_time = time_label
        last_equity = equity
        last_return_pct = _safe_float(row.get("return_pct"))

    width, height = 720, 300
    title = f"{_e(str(run.get('symbol') or ''))} · {_e(str(run.get('window_label') or ''))} · 权益曲线"
    if last_return_pct is not None:
        subtitle = f"窗口 {len(points)} 个交易日 · 终值收益率 {last_return_pct:+.2f}% · 期末权益 {last_equity:,.2f}"
    else:
        subtitle = f"窗口 {len(points)} 个交易日 · 期末权益 {last_equity or 0:,.2f}"
    inner = _svg_line_chart(
        points,
        width=width,
        height=height,
        value_format="plain",
        color=PALETTE["brand"],
        baseline=None,
    )
    return _per_window_card_svg(
        title=title,
        subtitle=subtitle,
        inner_svg=inner,
        width=width,
        height=height,
    ).encode("utf-8")


def _render_run_sharpe_drawdown_svg(run: dict[str, object]) -> bytes:
    """单窗口「每笔交易后：回撤 vs 滚动夏普」双轴 SVG 卡片。"""

    trades = run.get("trades") or []
    if not trades:
        width, height = 720, 300
        empty = _per_window_card_svg(
            title=f"{_e(str(run.get('symbol') or ''))} · {_e(str(run.get('window_label') or ''))} · 回撤 vs 滚动夏普",
            subtitle="该窗口暂无成交明细，跳过双轴图。",
            inner_svg="",
            width=width,
            height=height,
            empty_text="暂无成交明细",
        )
        return empty.encode("utf-8")

    drawdown_points: list[tuple[str, float]] = []
    sharpe_points: list[tuple[str, float]] = []
    for index, trade in enumerate(trades, start=1):
        if not isinstance(trade, dict):
            continue
        time_label = str(trade.get("trade_time") or "")[:10] or f"T{index}"
        dd = trade.get("drawdown_at_trade_pct")
        sh = trade.get("rolling_sharpe_at_trade")
        try:
            if dd is not None:
                drawdown_points.append((time_label, float(dd)))
        except (TypeError, ValueError):
            pass
        try:
            if sh is not None:
                sharpe_points.append((time_label, float(sh)))
        except (TypeError, ValueError):
            pass

    width, height = 720, 300
    title = f"{_e(str(run.get('symbol') or ''))} · {_e(str(run.get('window_label') or ''))} · 回撤 vs 滚动夏普"
    subtitle = f"{len(drawdown_points)} 笔成交 · 左轴回撤% / 右轴夏普（按成交序号）"
    if not drawdown_points and not sharpe_points:
        return _per_window_card_svg(
            title=title,
            subtitle="该窗口成交明细缺少 drawdown/rolling_sharpe 字段。",
            inner_svg="",
            width=width,
            height=height,
        ).encode("utf-8")

    inner = _render_post_trade_dual_axis(
        drawdown_points,
        sharpe_points,
        x=70,
        y=78,
        width=width - 100,
        height=height - 110,
    )
    return _per_window_card_svg(
        title=title,
        subtitle=subtitle,
        inner_svg=inner,
        width=width,
        height=height,
    ).encode("utf-8")


def _render_run_kline_svg(run: dict[str, object]) -> bytes:
    """单窗口 K 线 + 买卖点 SVG 附件。

    直接复用单合约报告的 ``_html_kline_chart`` 渲染 HTML 片段，
    再用 ``_extract_first_svg`` 把内嵌 ``<svg>`` 抠出来，外面包一层
    per-window 卡片外壳（标题 / 副标题 / 末值标注），避免在主 HTML 里
    把 K 线与上下文割裂。
    """

    price_bars = run.get("price_bars") or []
    trades = run.get("trades") or []
    width, height = 720, 360
    title = f"{_e(str(run.get('symbol') or ''))} · {_e(str(run.get('window_label') or ''))} · K 线 + 买卖点"
    last_equity = _safe_float(run.get("final_equity"))
    last_return_pct = _safe_float(run.get("net_return_pct"))
    if last_return_pct is not None and last_equity is not None:
        subtitle = f"{len(price_bars)} 根 K 线 / {len(trades)} 笔成交 · 终值 {last_return_pct:+.2f}% · 期末权益 {last_equity:,.2f}"
    else:
        subtitle = f"{len(price_bars)} 根 K 线 / {len(trades)} 笔成交"

    if not price_bars:
        return _per_window_card_svg(
            title=title,
            subtitle="该窗口无 K 线数据（可能行情缺失）。",
            inner_svg="",
            width=width,
            height=height,
        ).encode("utf-8")

    fragment = _html_kline_chart(list(price_bars), list(trades))
    inner = _extract_first_svg(fragment)
    return _per_window_card_svg(
        title=title,
        subtitle=subtitle,
        inner_svg=inner,
        width=width,
        height=height,
    ).encode("utf-8")

def _table(headers: list[str], body_rows: list[str]) -> str:
    head = "".join(f"<th>{_e(header)}</th>" for header in headers)
    body = "\n".join(body_rows) if body_rows else f"<tr><td colspan=\"{len(headers)}\">暂无数据</td></tr>"
    return f"<div class=\"table-wrap\"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _meta(label: str, value: object) -> str:
    return f'<div class="meta"><span>{_e(label)}</span><strong>{_e(value)}</strong></div>'


def _meta_pair(label: str, value: object) -> str:
    """水平 meta 条目：``label: value`` 单行布局，比卡片式 ``_meta`` 更紧凑。"""

    return (
        f'<div class="meta-pair"><span class="meta-pair-label">{_e(label)}</span>'
        f'<span class="meta-pair-value">{_e(value)}</span></div>'
    )


def _status_badge(succeeded: list[dict[str, object]], failed: list[dict[str, object]]) -> str:
    """顶部状态徽章：突出显示本次执行的成败分布，颜色与语义对齐 PALETTE。"""

    total = len(succeeded) + len(failed)
    fail_count = len(failed)
    if total == 0:
        return '<span class="status-badge status-neutral">无样本</span>'
    if fail_count == 0:
        return f'<span class="status-badge status-ok">全部成功 {total}/{total}</span>'
    return f'<span class="status-badge status-warn">失败 {fail_count}/{total}</span>'


def _kpi(label: str, value: object, note: str) -> str:
    return f'<div class="kpi"><span>{_e(label)}</span><strong>{_e(value)}</strong><em>{_e(note)}</em></div>'


def _kpi_group(title: str, summary: str, items: list[tuple[str, object, str]]) -> str:
    """渲染一整组（4 张）KPI 卡片，含子节标题和说明。"""

    cards = "".join(_kpi(label, value, note) for label, value, note in items)
    return (
        '<div class="kpi-group">'
        f'<div class="kpi-group-head"><h3>{_e(title)}</h3>'
        f'<span class="kpi-group-note">{_e(summary)}</span></div>'
        f'<div class="kpi-grid">{cards}</div>'
        "</div>"
    )


def _pct(value: object) -> str:
    number = _safe_float(value)
    if number is None:
        return "-"
    return f"{number:+.2f}%"


def _drawdown_pct(value: object) -> str:
    number = _safe_float(value)
    if number is None:
        return "-"
    return f"{-abs(number):.2f}%"


def _drawdown_delta(value: object) -> str:
    number = _safe_float(value)
    if number is None:
        return "-"
    return f"{number:+.2f}%"


def _num(value: object) -> str:
    """把夏普/胜率这类无量纲指标格式化成带正负号、固定 2 位小数的字符串。"""
    number = _safe_float(value)
    if number is None:
        return "-"
    return f"{number:+.2f}"


def _axis_value(value: float, value_format: str) -> str:
    if value_format == "pct":
        return f"{value:+.2f}%"
    return f"{value:,.2f}"


def _annualized_return(cumulative_return_pct: object, start: str, end: str) -> float | None:
    number = _safe_float(cumulative_return_pct)
    if number is None:
        return None
    try:
        from datetime import date

        start_date = date.fromisoformat(start[:10])
        end_date = date.fromisoformat(end[:10])
    except ValueError:
        return None
    days = max(1, (end_date - start_date).days)
    return (pow(1 + number / 100, 365 / days) - 1) * 100


def _series_sharpe(returns: list[float]) -> float | None:
    if len(returns) < 2:
        return None
    avg = mean(returns)
    variance = sum((value - avg) ** 2 for value in returns) / len(returns)
    std = math.sqrt(variance)
    if std == 0:
        return None
    return avg / std * math.sqrt(252)


def _sharpe_color(sharpe: float) -> str:
    if sharpe < 0:
        return _SCATTER_SHARPE_COLORS["neg"]
    if sharpe < 0.5:
        return _SCATTER_SHARPE_COLORS["weak"]
    if sharpe < 1.0:
        return _SCATTER_SHARPE_COLORS["mid"]
    if sharpe < 1.5:
        return _SCATTER_SHARPE_COLORS["good"]
    return _SCATTER_SHARPE_COLORS["strong"]


def _safe_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _is_single_symbol_rolling(payload: dict[str, object]) -> bool:
    return str(payload.get("report_kind") or "") == "single_symbol_rolling"


def _latest_succeeded_run(runs: list[dict[str, object]]) -> dict[str, object] | None:
    if not runs:
        return None
    return sorted(runs, key=lambda item: str(item.get("validation_end") or item.get("window_label") or ""))[-1]


def _format_amount(value: object) -> str:
    """把金额格式化成带千分位 + 2 位小数的字符串，无值时返回 '-'。"""

    number = _safe_float(value)
    if number is None:
        return "-"
    return f"{number:,.2f}"


def _asset_tone_class(label: str, raw_value: object) -> str:
    """根据金额 KPI 标签和数值返回 tone 类名。

    - ``total_capital / final_equity / gross_profit``：正绿负红
    - ``net_pnl / profit_factor``：正绿负红（盈亏方向）
    - ``transaction_cost / slippage_cost / gross_loss``：恒定 neutral（成本只是从初始资金扣除，不带方向）
    - 其它：中性
    """

    number = _safe_float(raw_value)
    if number is None:
        return ""
    pos_labels = {
        "初始资金",
        "期末权益",
        "毛利",
        "净盈亏",
        "净收益",
    }
    cost_labels = {
        "总费用",
        "手续费 + 滑点",
        "毛亏",
    }
    if label in pos_labels:
        if number > 0:
            return "tone-pos"
        if number < 0:
            return "tone-neg"
    if label in cost_labels:
        return ""
    return ""


def _safe_window_label_for_filename(window_label: str) -> str:
    """把 ``window_label`` 中的特殊字符替换成文件安全字符。"""

    cleaned = window_label.replace("~", "_").replace("/", "_").replace(" ", "_")
    return cleaned or "window"


def _numbers(values) -> list[float]:
    result: list[float] = []
    for value in values:
        number = _safe_float(value)
        if number is not None:
            result.append(number)
    return result


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    escaped = text.replace('"', '""')
    return f'"{escaped}"' if any(char in escaped for char in [",", '"', "\n", "\r"]) else escaped


def _csv_value(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return "|".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return value


def _first_present(*values: object) -> object:
    for value in values:
        if value is not None:
            return value
    return None


def _artifact_section(paths: object, *, per_window_runs: list[dict[str, object]] | None = None) -> str:
    if not isinstance(paths, dict) or not paths:
        return ""
    labels = {
        "summary": "总览报告",
        "runs_csv": "样本明细 CSV",
        "symbols_csv": "标的排行 CSV",
        "windows_csv": "窗口稳定性 CSV",
        "portfolio_csv": "研究曲线 CSV（兼容旧名）",
        "rolling_curve_csv": "滚动研究曲线 CSV",
        "manifest_json": "复现清单 JSON",
        "charts_svg": "图表附件 SVG",
        "run_return_curves_dir": "每窗口收益曲线（独立 SVG）",
        "run_sharpe_dir": "每窗口回撤 vs 夏普（独立 SVG）",
        "run_kline_dir": "每窗口 K 线 + 买卖点（独立 SVG）",
    }
    items = []
    for key in (
        "summary",
        "runs_csv",
        "symbols_csv",
        "windows_csv",
        "rolling_curve_csv",
        "portfolio_csv",
        "manifest_json",
        "charts_svg",
        "run_return_curves_dir",
        "run_sharpe_dir",
        "run_kline_dir",
    ):
        value = paths.get(key)
        if not value:
            continue
        if key.endswith("_dir") and isinstance(value, list):
            count = len(value)
            items.append(
                f"<li><span>{_e(labels.get(key, key))}</span>"
                f'<code>{count} 个文件（目录：{_e(value[0].rsplit("/", 1)[0])}）</code></li>'
            )
        else:
            items.append(f"<li><span>{_e(labels.get(key, key))}</span><code>{_e(str(value))}</code></li>")
    if not items:
        return ""
    return (
        '<section class="section artifact-section">'
        "<h2>报告附件</h2>"
        "<p>HTML 用于阅读总览；样本、窗口、每窗口图表、复现清单等请用 CSV/JSON/SVG 做筛选、排序和二次分析。</p>"
        f"<ul>{''.join(items)}</ul>"
        "</section>"
    )


def _latest_window_table(run: dict[str, object]) -> str:
    benchmark_keys = _resolve_benchmark_keys({"runs": [run]})
    # 最新窗口只展示 1 列「基准」：优先取第一个配置的基准的 return_pct，
    # 维持旧版「基准」列的语义；具体子集在样本明细表里展开。
    primary_bm_key = benchmark_keys[0] if benchmark_keys else None
    if primary_bm_key:
        primary_bm_value = _first_present(
            run.get(f"{primary_bm_key}_return_pct"),
            run.get("benchmark_return_pct"),
        )
    else:
        primary_bm_value = run.get("benchmark_return_pct")
    body = [
        "<tr>"
        f"<td>{_e(run.get('window_label'))}</td>"
        f"<td class=\"num\">{_pct(run.get('net_return_pct'))}</td>"
        f"<td class=\"num\">{_pct(run.get('annual_return_pct'))}</td>"
        f"<td class=\"num\">{_pct(primary_bm_value)}</td>"
        f"<td class=\"num\">{_pct(run.get('excess_return_pct'))}</td>"
        f"<td class=\"num\">{_drawdown_pct(run.get('max_drawdown_pct'))}</td>"
        f"<td class=\"num\">{_num(run.get('sharpe_ratio'))}</td>"
        f"<td class=\"num\">{_pct(run.get('win_rate_pct'))}</td>"
        f"<td class=\"num\">{_e(run.get('signal_event_count') or '')}</td>"
        f"<td class=\"num\">{_e(run.get('trade_count'))}</td>"
        f"<td class=\"num\">{_format_amount(run.get('total_capital'))}</td>"
        f"<td class=\"num {_asset_tone_class('期末权益', run.get('final_equity'))}\">{_format_amount(run.get('final_equity'))}</td>"
        f"<td class=\"num {_asset_tone_class('净盈亏', run.get('net_pnl'))}\">{_format_amount(run.get('net_pnl'))}</td>"
        f"<td class=\"num\">{_format_amount(run.get('transaction_cost'))}</td>"
        "</tr>"
    ]
    return _table(
        [
            "窗口", "收益", "年化", "基准", "超额", "回撤", "夏普", "胜率",
            "事件数", "交易数",
            "初始资金", "期末权益", "净盈亏", "总费用",
        ],
        body,
    )


def _css() -> str:
    """池级 HTML 报告样式。色值统一走 ``_tokens.PALETTE``。"""

    css_vars = _tokens.palette_css_vars()
    radius_vars = _tokens.radius_css_vars()
    spacing_vars = _tokens.spacing_css_vars()
    radius_lg = f"{RADIUS['lg']}px"
    radius_md = f"{RADIUS['md']}px"
    radius_sm = f"{RADIUS['sm']}px"
    return f"""
:root {{ color-scheme: light; {css_vars} {radius_vars} {spacing_vars} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font-family:{FONT_FAMILY}; font-size:14px; line-height:1.55; }}
.report {{ max-width:1280px; margin:0 auto; padding:28px 24px 48px; }}
.hero {{ position:relative; background:linear-gradient(135deg,var(--hero-grad-from) 0%,var(--hero-grad-to) 70%); border:1px solid var(--line); border-left:4px solid var(--brand); padding:22px 26px; border-radius:{radius_lg}; overflow:hidden; }}
.hero::before {{ content:""; position:absolute; left:26px; top:26px; width:8px; height:8px; border-radius:50%; background:var(--gold); }}
.hero-top {{ display:flex; align-items:center; justify-content:space-between; gap:14px; padding-left:14px; }}
.eyebrow {{ color:var(--gold); font-size:12px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; }}
.status-badge {{ display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700; letter-spacing:.02em; border:1px solid var(--line); background:var(--card); color:var(--text); }}
.status-badge::before {{ content:""; width:6px; height:6px; border-radius:50%; background:var(--muted); }}
.status-ok {{ color:var(--pos); border-color:var(--pos-line); background:var(--pos-bg); }}
.status-ok::before {{ background:var(--pos); }}
.status-warn {{ color:var(--neg); border-color:var(--neg-line); background:var(--neg-bg); }}
.status-warn::before {{ background:var(--neg); }}
.status-neutral {{ color:var(--muted); }}
h1 {{ margin:6px 0 14px; padding-left:14px; font-size:26px; font-weight:750; letter-spacing:-.01em; color:var(--text); }}
h2 {{ margin:0 0 14px; font-size:17px; color:var(--brand); font-weight:700; }}
h3 {{ margin:0; font-size:13px; font-weight:700; color:var(--brand); letter-spacing:.02em; }}
.section {{ margin-top:18px; background:var(--card); border:1px solid var(--line); border-radius:{radius_lg}; padding:20px 22px; }}
.meta-strip {{ display:flex; flex-wrap:wrap; column-gap:22px; row-gap:6px; margin:0; padding:0 0 0 14px; }}
.meta-pair {{ display:inline-flex; align-items:baseline; gap:6px; min-width:0; }}
.meta-pair-label {{ color:var(--gold); font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:.06em; }}
.meta-pair-value {{ color:var(--text); font-size:13px; font-variant-numeric:tabular-nums; }}
.kpi-group {{ margin-top:14px; }}
.kpi-group:first-child {{ margin-top:0; }}
.kpi-group-head {{ display:flex; align-items:baseline; justify-content:space-between; gap:14px; margin:0 0 8px; padding-left:2px; border-left:3px solid var(--brand); padding:2px 0 2px 10px; background:linear-gradient(90deg,var(--gold-50) 0%,transparent 100%); border-radius:0 {radius_sm}px {radius_sm}px 0; }}
.kpi-group-note {{ color:var(--muted); font-size:11px; }}
.kpi-grid {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; }}
.kpi {{ border:1px solid var(--line); border-radius:{radius_sm}; padding:10px 12px; background:var(--card); }}
.kpi span {{ display:block; color:var(--gold); font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:.06em; }}
.kpi strong {{ display:block; margin-top:4px; font-size:20px; line-height:1.2; font-variant-numeric:tabular-nums; color:var(--brand-600); }}
.kpi em {{ display:block; margin-top:3px; color:var(--muted); font-size:11px; font-style:normal; }}
.table-wrap {{ overflow:auto; border:1px solid var(--line); border-radius:{radius_sm}; background:var(--card); }}
table {{ width:100%; border-collapse:collapse; background:var(--card); }}
th {{ background:var(--brand); color:#fff; text-align:left; font-weight:700; padding:9px 12px; white-space:nowrap; font-size:12px; }}
td {{ border-top:1px solid var(--line); padding:9px 12px; white-space:nowrap; font-size:13px; }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; font-family:Consolas,"SFMono-Regular",monospace; }}
td.tone-pos {{ color:var(--pos); background:var(--pos-bg); }}
td.tone-neg {{ color:var(--neg); background:var(--neg-bg); }}
tbody tr:hover td {{ background:var(--neutral-bg); }}
.scatter-wrap {{ width:100%; overflow-x:auto; }}
.scatter-svg {{ display:block; max-width:100%; height:auto; }}
.scatter-legend {{ display:flex; flex-wrap:wrap; gap:12px; margin-top:8px; color:var(--muted); font-size:12px; }}
.scatter-legend .dot {{ display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; vertical-align:middle; }}
.section-note {{ margin:0 0 14px; color:var(--muted); font-size:12px; }}
.portfolio-grid {{ display:grid; grid-template-columns:1fr; gap:14px; }}
.portfolio-chart {{ border:1px solid var(--line); border-radius:{radius_sm}; padding:14px; background:var(--card); }}
.portfolio-chart h3 {{ margin:0 0 8px; font-size:14px; color:var(--text); }}
.portfolio-chart .line-svg {{ display:block; width:100%; height:240px; }}
.empty {{ color:var(--muted); padding:18px; background:var(--card); border:1px dashed var(--line); border-radius:{radius_sm}; }}
.artifact-section p {{ margin:0 0 12px; color:var(--muted); }}
.artifact-section ul {{ margin:0; padding:0; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; list-style:none; }}
.artifact-section li {{ border:1px solid var(--line); border-radius:{radius_sm}; padding:10px 12px; background:var(--card); }}
.artifact-section li span {{ display:block; color:var(--muted); font-size:12px; }}
.artifact-section li code {{ display:block; margin-top:4px; white-space:normal; overflow-wrap:anywhere; color:var(--text); font-family:Consolas,"SFMono-Regular",monospace; font-size:12px; }}

/* 子任务 2：A 股色"逐窗口对比表"与"指标解读表"。涨红跌绿与原
   ``tone-pos / tone-neg``（绿涨红跌）平行存在，不互相覆盖。 */
.win-up {{ color:{WIN_TONE_UP}; background:{WIN_TONE_UP_BG}; font-weight:600; }}
.win-down {{ color:{WIN_TONE_DOWN}; background:{WIN_TONE_DOWN_BG}; font-weight:600; }}
.window-regime-row {{ cursor:pointer; transition:background .15s ease; }}
.window-regime-row:hover td {{ background:var(--neutral-bg); }}
.window-regime-row:focus {{ outline:2px solid var(--brand); outline-offset:-2px; }}
.interp-tag {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; margin-right:8px; border:1px solid var(--line); background:var(--card); color:var(--text); }}
.interp-tag.远超, .interp-tag.跑赢 {{ color:{WIN_TONE_UP}; border-color:{WIN_TONE_UP}; background:{WIN_TONE_UP_BG}; }}
.interp-tag.跑输 {{ color:{WIN_TONE_DOWN}; border-color:{WIN_TONE_DOWN}; background:{WIN_TONE_DOWN_BG}; }}
.interp-tag.持平 {{ color:var(--muted); border-color:var(--line); background:var(--neutral-bg); }}
.interp-detail {{ color:var(--muted); font-size:12px; }}

/* 4 Tab CSS-only 切换（无 JS 依赖：基于 radio + :checked + ~ 兄弟选择器）。 */
.tab-radio {{ position:absolute; opacity:0; pointer-events:none; width:0; height:0; }}
.tabs {{ display:flex; gap:2px; margin:18px 0 0; padding:0 8px; border-bottom:2px solid var(--line); }}
.tabs .tab {{ padding:10px 18px; cursor:pointer; border-radius:8px 8px 0 0; font-weight:700; color:var(--muted); border:1px solid transparent; border-bottom:none; margin-bottom:-2px; user-select:none; transition:color .15s ease, background .15s ease; }}
.tabs .tab:hover {{ color:var(--text); background:var(--neutral-bg); }}
.tab-panels > .tab-panel {{ display:none; }}
#tab-summary:checked ~ .tab-panels > #panel-summary,
#tab-charts:checked ~ .tab-panels > #panel-charts,
#tab-samples:checked ~ .tab-panels > #panel-samples,
#tab-attachments:checked ~ .tab-panels > #panel-attachments {{ display:block; }}
#tab-summary:checked ~ .tabs label[for="tab-summary"],
#tab-charts:checked ~ .tabs label[for="tab-charts"],
#tab-samples:checked ~ .tabs label[for="tab-samples"],
#tab-attachments:checked ~ .tabs label[for="tab-attachments"] {{ color:var(--brand); background:var(--card); border-color:var(--line); border-bottom:2px solid var(--card); }}

/* 单 run 总资产卡 + sparkline。 */
.run-asset-grid-wrapper {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(280px,1fr)); gap:14px; margin-top:6px; }}
.run-asset-card {{ border:1px solid var(--line); border-radius:{radius_sm}; padding:14px 16px; background:var(--card); display:flex; flex-direction:column; gap:8px; }}
.run-asset-head {{ display:flex; flex-direction:column; gap:2px; border-bottom:1px solid var(--line); padding-bottom:8px; }}
.run-asset-head h4 {{ margin:0; font-size:14px; color:var(--text); font-weight:700; }}
.run-asset-sub {{ color:var(--muted); font-size:11px; }}
.run-asset-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px 10px; }}
.run-asset-mini {{ display:flex; flex-direction:column; gap:1px; padding:4px 6px; border-radius:6px; background:var(--neutral-bg); }}
.run-asset-mini-label {{ color:var(--gold); font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:.04em; }}
.run-asset-mini-value {{ color:var(--text); font-size:14px; font-weight:700; font-variant-numeric:tabular-nums; }}
.run-asset-mini-value.tone-pos {{ color:var(--pos); }}
.run-asset-mini-value.tone-neg {{ color:var(--neg); }}
.run-asset-sparkline {{ width:100%; height:80px; border-radius:6px; overflow:hidden; background:var(--bg); }}
.run-asset-sparkline.empty {{ display:flex; align-items:center; justify-content:center; color:var(--muted); font-size:11px; }}

/* 每窗口图表画廊（Tab 2）：3 张 SVG 缩略图并列展示。 */
.run-chart-gallery {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(360px,1fr)); gap:14px; margin-top:6px; }}
.run-chart-card {{ border:1px solid var(--line); border-radius:{radius_sm}; padding:14px; background:var(--card); }}
.run-chart-head {{ display:flex; flex-direction:column; gap:2px; margin-bottom:8px; border-bottom:1px solid var(--line); padding-bottom:8px; }}
.run-chart-head h4 {{ margin:0; font-size:13px; color:var(--text); font-weight:700; }}
.run-chart-sub {{ color:var(--muted); font-size:11px; }}
.run-chart-thumbs {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; }}
.run-chart-thumb {{ margin:0; display:flex; flex-direction:column; gap:4px; }}
.run-chart-thumb figcaption {{ font-size:10px; color:var(--muted); font-weight:700; letter-spacing:.04em; text-transform:uppercase; }}
.run-chart-thumb img {{ display:block; width:100%; height:120px; object-fit:contain; object-position:top center; border:1px solid var(--line); border-radius:6px; background:var(--bg); }}
.run-chart-links {{ margin:10px 0 0; padding:0; list-style:none; display:flex; flex-wrap:wrap; gap:6px; font-size:11px; }}
.run-chart-links li a {{ display:inline-block; padding:2px 8px; border-radius:999px; border:1px solid var(--line); color:var(--brand); background:var(--card); text-decoration:none; }}

@media (max-width: 900px) {{ .kpi-grid {{ grid-template-columns:1fr 1fr; }} .meta-strip {{ column-gap:14px; }} .report {{ padding:18px 12px; }} .tabs .tab {{ padding:8px 12px; }} }}
"""


def _render_pool_scatter(succeeded: list[dict[str, object]]) -> str:
    """池级散点图：X=最大回撤绝对值、Y=年化收益、颜色=夏普、点大小=交易数。

    - 把回撤绘制在 X 轴正向（取绝对值）便于阅读；
    - 颜色从红（夏普 < 0）→ 黄（0）→ 绿（> 1.5），便于一眼判断样本的"质量"。
    """
    points: list[dict[str, object]] = []
    sharpe_values: list[float] = []
    for item in succeeded:
        drawdown = _safe_float(item.get("max_drawdown_pct"))
        annual = _safe_float(item.get("annual_return_pct"))
        sharpe = _safe_float(item.get("sharpe_ratio"))
        trades = _safe_float(item.get("trade_count"))
        if drawdown is None or annual is None:
            continue
        sharpe_values.append(sharpe if sharpe is not None else 0.0)
        points.append(
            {
                "x": abs(drawdown),
                "y": annual,
                "sharpe": sharpe if sharpe is not None else 0.0,
                "trades": trades if trades is not None else 0.0,
                "label": f"{item.get('symbol', '-')} / {item.get('window_label', '-')}",
            }
        )

    if not points:
        return '<div class="empty">暂无回撤/年化数据可绘制散点图。</div>'

    width, height = 1080, 420
    margin_left, margin_right, margin_top, margin_bottom = 70, 30, 32, 60
    plot_w = width - margin_left - margin_right
    plot_h = height - margin_top - margin_bottom

    xs = [float(p["x"]) for p in points]
    ys = [float(p["y"]) for p in points]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    if x_min == x_max:
        x_max = x_min + 1.0
    if y_min == y_max:
        y_max = y_min + 1.0
    x_span = x_max - x_min
    y_span = y_max - y_min
    # X 轴至少覆盖 0 → x_max
    x_min = 0.0

    def x_to_px(value: float) -> float:
        return margin_left + (value - x_min) / (x_max - x_min or 1) * plot_w

    def y_to_px(value: float) -> float:
        return margin_top + plot_h - (value - y_min) / y_span * plot_h

    def color_for(sharpe: float) -> str:
        if sharpe is None or sharpe < 0:
            return _SCATTER_SHARPE_COLORS["neg"]
        if sharpe < 0.5:
            return _SCATTER_SHARPE_COLORS["weak"]
        if sharpe < 1.0:
            return _SCATTER_SHARPE_COLORS["mid"]
        if sharpe < 1.5:
            return _SCATTER_SHARPE_COLORS["good"]
        return _SCATTER_SHARPE_COLORS["strong"]

    def size_for(trades: float) -> float:
        if trades <= 0:
            return 3.0
        # 缩放到 3..9 像素半径
        return max(3.0, min(9.0, 3.0 + math.log10(max(trades, 1.0)) * 1.6))

    parts: list[str] = [
        f'<svg class="scatter-svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="回撤 vs 年化收益散点图">'
    ]
    # 网格
    for row in range(5):
        ratio = row / 4
        y_value = y_min + y_span * (1 - ratio)
        py = y_to_px(y_value)
        parts.append(
            f'<line x1="{margin_left}" y1="{py:.2f}" '
            f'x2="{margin_left + plot_w}" y2="{py:.2f}" '
            f'stroke="{PALETTE["line"]}" stroke-width="1"/>'
        )
    for col in range(6):
        ratio = col / 5
        x_value = x_min + (x_max - x_min) * ratio
        px = x_to_px(x_value)
        parts.append(
            f'<line x1="{px:.2f}" y1="{margin_top}" '
            f'x2="{px:.2f}" y2="{margin_top + plot_h}" '
            f'stroke="{PALETTE["line"]}" stroke-width="1"/>'
        )
    # 0% 基线（Y 轴）
    if y_min < 0 < y_max:
        py_zero = y_to_px(0.0)
        parts.append(
            f'<line x1="{margin_left}" y1="{py_zero:.2f}" '
            f'x2="{margin_left + plot_w}" y2="{py_zero:.2f}" '
            f'stroke="{PALETTE["neg"]}" stroke-width="1" stroke-dasharray="4 3"/>'
        )
    # 轴
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top + plot_h}" '
        f'x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" '
        f'stroke="{PALETTE["text"]}" stroke-width="1.2"/>'
    )
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top}" '
        f'x2="{margin_left}" y2="{margin_top + plot_h}" '
        f'stroke="{PALETTE["text"]}" stroke-width="1.2"/>'
    )
    # X 刻度
    for col in range(6):
        ratio = col / 5
        x_value = x_min + (x_max - x_min) * ratio
        px = x_to_px(x_value)
        parts.append(
            f'<text x="{px:.2f}" y="{margin_top + plot_h + 18}" '
            f'text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">'
            f"{x_value:+.1f}%</text>"
        )
    # Y 刻度
    for row in range(5):
        ratio = row / 4
        y_value = y_min + y_span * (1 - ratio)
        py = y_to_px(y_value)
        parts.append(
            f'<text x="{margin_left - 8}" y="{py + 4:.2f}" '
            f'text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">'
            f"{y_value:+.1f}%</text>"
        )
    # 轴标签
    parts.append(
        f'<text x="{margin_left + plot_w / 2:.2f}" y="{height - 12}" '
        f'text-anchor="middle" font-size="13" fill="{PALETTE["text"]}">'
        "最大回撤绝对值 (%)</text>"
    )
    parts.append(
        f'<text x="14" y="{margin_top + plot_h / 2:.2f}" '
        f'text-anchor="middle" font-size="13" fill="{PALETTE["text"]}" '
        f'transform="rotate(-90 14 {margin_top + plot_h / 2:.2f})">'
        "年化收益 (%)</text>"
    )
    # 数据点
    for point in points:
        px = x_to_px(float(point["x"]))
        py = y_to_px(float(point["y"]))
        radius = size_for(float(point["trades"]))
        color = color_for(float(point["sharpe"]))
        parts.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{radius:.1f}" '
            f'fill="{color}" fill-opacity="0.7" stroke="{PALETTE["text"]}" stroke-width="0.8">'
            f"<title>{_e(str(point['label']))} ｜ 年化 {float(point['y']):+.2f}% ｜ "
            f"回撤 {float(point['x']):.2f}% ｜ 夏普 {float(point['sharpe']):+.2f} ｜ "
            f"交易 {int(float(point['trades'])) if point['trades'] else 0}</title>"
            "</circle>"
        )
    parts.append("</svg>")

    legend = (
        '<div class="scatter-legend">'
        f'<span><span class="dot" style="background:{_SCATTER_SHARPE_COLORS["neg"]}"></span>夏普 &lt; 0</span>'
        f'<span><span class="dot" style="background:{_SCATTER_SHARPE_COLORS["weak"]}"></span>0 ≤ 夏普 &lt; 0.5</span>'
        f'<span><span class="dot" style="background:{_SCATTER_SHARPE_COLORS["mid"]}"></span>0.5 ≤ 夏普 &lt; 1.0</span>'
        f'<span><span class="dot" style="background:{_SCATTER_SHARPE_COLORS["good"]}"></span>1.0 ≤ 夏普 &lt; 1.5</span>'
        f'<span><span class="dot" style="background:{_SCATTER_SHARPE_COLORS["strong"]}"></span>夏普 ≥ 1.5</span>'
        "<span>点大小 = log10(交易数)</span>"
        "</div>"
    )
    return '<div class="scatter-wrap">' + "".join(parts) + legend + "</div>"
