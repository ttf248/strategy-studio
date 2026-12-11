"""完整静态 HTML 报告渲染。"""
from __future__ import annotations

from strategy_studio.domains.reports.charts import (
    _html_chart,
    _html_chart_with_benchmarks,
    _html_kline_chart,
    _html_post_trade_charts,
)
from strategy_studio.domains.reports.formatting import (
    _as_float,
    _escape_html,
    _format_metric,
    _format_pct,
    _metric_display,
    _metric_lookup,
    _safe_first_time,
    _safe_last_time,
    _to_float_or_none,
    _truncate_text,
)
import math
import json
from typing import Any
from strategy_studio.domains.reports import _tokens
from strategy_studio.domains.reports._tokens import (
    BENCHMARK_COLORS,
    BENCHMARK_LABELS,
    FONT_FAMILY,
    MONO_FAMILY,
    PALETTE,
)

def _kpi_tone_for(label: str, raw_value: Any) -> str:
    """根据 KPI 标签语义和原始数值返回 tone（``pos / neg / neutral``）。"""

    if raw_value is None or raw_value == "":
        return "neutral"
    try:
        number = float(raw_value)
    except (TypeError, ValueError):
        return "neutral"
    if not math.isfinite(number):
        return "neutral"

    if label in ("累计收益", "年化收益"):
        if number > 0:
            return "pos"
        if number < 0:
            return "neg"
        return "neutral"
    if label == "最大回撤":
        # 回撤展示为负数；负数 = 真实回撤 = 偏红
        return "neg" if number < 0 else "neutral"
    if label == "夏普比率":
        if number >= 1.0:
            return "pos"
        if number < 0.0:
            return "neg"
        return "neutral"
    if label == "胜率":
        if number >= 50.0:
            return "pos"
        if number < 30.0:
            return "neg"
        return "neutral"
    return "neutral"

def _html_kv_table(payload: Any, *, skip_keys: tuple[str, ...] = ()) -> str:
    """把 dict 渲染成两列 KV 表格。

    - 嵌套 dict 用 ``<details>`` 折叠，默认收起；
    - 列表原地逗号拼接（标量列表）或 ``<ul>`` 展示（混合列表）；
    - 时间戳等值走 ``_format_metric``。
    """

    if not isinstance(payload, dict) or not payload:
        return '<div class="empty">暂无配置数据</div>'

    rows: list[str] = []
    for key, value in payload.items():
        if key in skip_keys:
            continue
        label_html = _escape_html(str(key))
        if isinstance(value, dict):
            inner = _html_kv_table(value) if value else '<div class="empty">空</div>'
            cell = (
                f'<details><summary>{label_html}（{len(value)} 项）</summary>'
                f"{inner}</details>"
            )
            rows.append(f"<tr><th>{label_html}</th><td>{cell}</td></tr>")
        elif isinstance(value, list):
            if not value:
                rows.append(f"<tr><th>{label_html}</th><td>-</td></tr>")
            elif all(not isinstance(v, (dict, list)) for v in value):
                joined = ", ".join("" if v is None else str(v) for v in value) or "-"
                rows.append(f"<tr><th>{label_html}</th><td>{_escape_html(joined)}</td></tr>")
            else:
                items = "".join(
                    f"<li><code>{_escape_html(json.dumps(v, ensure_ascii=False, default=str))}</code></li>"
                    for v in value
                )
                rows.append(f"<tr><th>{label_html}</th><td><ul>{items}</ul></td></tr>")
        elif value is None:
            rows.append(f"<tr><th>{label_html}</th><td>-</td></tr>")
        elif isinstance(value, bool):
            rows.append(f"<tr><th>{label_html}</th><td>{_escape_html('是' if value else '否')}</td></tr>")
        else:
            rows.append(
                f"<tr><th>{label_html}</th><td>{_escape_html(_format_metric(value))}</td></tr>"
            )

    return f'<table class="kv"><tbody>{"".join(rows)}</tbody></table>'

def render_report_html(report: dict[str, Any]) -> bytes:
    """把单份报告渲染成完全静态 HTML 字节。"""

    metrics = report.get("summary_metrics") or {}
    equity_curve = list(report.get("equity_curve") or [])
    price_bars = list(report.get("price_bars") or [])
    equity_points = [
        (str(item.get("curve_time") or "")[:10], float(item.get("equity") or 0.0))
        for item in equity_curve
    ]
    drawdown_points = [
        (str(item.get("curve_time") or "")[:10], float(item.get("drawdown_pct") or 0.0))
        for item in equity_curve
    ]

    benchmarks = report.get("benchmarks") or {}
    # 标签/颜色从 ``_tokens`` 共享常量读，实际只渲染 ``benchmarks`` 里存在的 key。
    benchmark_labels = dict(BENCHMARK_LABELS)
    benchmark_colors = dict(BENCHMARK_COLORS)
    if "buy_hold" in benchmark_colors:
        benchmark_colors["buy_hold"] = PALETTE["chart-baseline"]

    # KPI：每个标签拿到 raw 数值（用于 tone）与显示值（用于卡片）
    cum_ret_raw = _metric_lookup(
        metrics,
        ("performance", "cumulative_return_pct"),
        ("performance", "net_return_pct"),
        ("validation", "NetReturnPct"),
        "NetReturnPct",
        "net_return_pct",
    )
    annual_ret_raw = _metric_lookup(
        metrics,
        ("performance", "annual_return_pct"),
        ("validation", "AnnualReturnPct"),
        "AnnualReturnPct",
    )
    max_dd_raw = _metric_lookup(
        metrics,
        ("risk", "max_drawdown_pct"),
        ("validation", "MaxDrawdownPct"),
        "MaxDrawdown",
    )
    sharpe_raw = _metric_lookup(
        metrics,
        ("risk_adjusted", "sharpe_ratio"),
        ("validation", "SharpeRatio"),
        "SharpeRatio",
    )
    win_rate_raw = _metric_lookup(
        metrics,
        ("trade_quality", "win_rate_pct"),
        ("validation", "WinRatePct"),
        "WinRatePct",
    )
    trade_count_raw = _metric_lookup(
        metrics,
        ("trade_quality", "trade_count"),
        ("validation", "ClosedTrades"),
        "ClosedTrades",
    )
    # 新增金额类指标
    total_capital_raw = _metric_lookup(
        metrics,
        ("capital", "total_capital"),
        ("performance", "total_capital"),
        ("validation", "TotalCapital"),
        "TotalCapital",
    )
    final_equity_raw = _metric_lookup(
        metrics,
        ("capital", "final_equity"),
        ("performance", "final_equity"),
        ("validation", "FinalEquity"),
        "FinalEquity",
    )
    net_pnl_raw = _metric_lookup(
        metrics,
        ("capital", "net_pnl"),
        ("performance", "net_pnl"),
    )
    max_dd_amount_raw = _metric_lookup(metrics, ("risk", "max_drawdown_amount"))
    excess_ret_raw = _metric_lookup(
        metrics,
        ("performance", "excess_return_pct"),
        ("validation", "StrategyVsBuyHold"),
        "StrategyVsBuyHold",
    )
    gross_profit_raw = _metric_lookup(
        metrics,
        ("trade_quality", "gross_profit"),
        ("validation", "GrossProfit"),
        "GrossProfit",
    )
    profit_factor_raw = _metric_lookup(
        metrics,
        ("trade_quality", "profit_factor"),
        ("validation", "ProfitFactor"),
        "ProfitFactor",
    )

    def _format_amount(value: Any) -> str:
        """把金额格式化成带逗号的字符串（保留 2 位小数）。"""
        if value is None or value == "":
            return "-"
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        if not math.isfinite(number):
            return "-"
        return f"{number:,.2f}"

    kpis = [
        # 第一行：收益与风险
        (
            "累计收益",
            _metric_display(
                metrics,
                ("performance", "cumulative_return_pct"),
                ("performance", "net_return_pct"),
                ("validation", "NetReturnPct"),
                "NetReturnPct",
                "net_return_pct",
            ),
            _kpi_tone_for("累计收益", cum_ret_raw),
            "%",
        ),
        (
            "年化收益",
            _metric_display(
                metrics,
                ("performance", "annual_return_pct"),
                ("validation", "AnnualReturnPct"),
                "AnnualReturnPct",
            ),
            _kpi_tone_for("年化收益", annual_ret_raw),
            "%",
        ),
        (
            "超额收益",
            _metric_display(
                metrics,
                ("performance", "excess_return_pct"),
                ("validation", "StrategyVsBuyHold"),
                "StrategyVsBuyHold",
            ),
            _kpi_tone_for("累计收益", excess_ret_raw),
            "%",
        ),
        (
            "最大回撤",
            _metric_display(
                metrics,
                ("risk", "max_drawdown_pct"),
                ("validation", "MaxDrawdownPct"),
                "MaxDrawdown",
            ),
            _kpi_tone_for("最大回撤", max_dd_raw),
            "%",
        ),
        (
            "夏普比率",
            _metric_display(
                metrics,
                ("risk_adjusted", "sharpe_ratio"),
                ("validation", "SharpeRatio"),
                "SharpeRatio",
            ),
            _kpi_tone_for("夏普比率", sharpe_raw),
            "",
        ),
        (
            "胜率",
            _metric_display(
                metrics,
                ("trade_quality", "win_rate_pct"),
                ("validation", "WinRatePct"),
                "WinRatePct",
            ),
            _kpi_tone_for("胜率", win_rate_raw),
            "%",
        ),
        (
            "交易数",
            _metric_display(
                metrics,
                ("trade_quality", "trade_count"),
                ("validation", "ClosedTrades"),
                "ClosedTrades",
            ),
            _kpi_tone_for("交易数", trade_count_raw),
            "笔",
        ),
        # 第二行：资金与交易质量
        (
            "初始资金",
            _format_amount(total_capital_raw),
            "neutral",
            "",
        ),
        (
            "期末权益",
            _format_amount(final_equity_raw),
            _kpi_tone_for("累计收益", net_pnl_raw),
            "",
        ),
        (
            "净盈亏",
            _format_amount(net_pnl_raw),
            _kpi_tone_for("累计收益", net_pnl_raw),
            "",
        ),
        (
            "最大回撤额",
            _format_amount(max_dd_amount_raw),
            "neg",
            "",
        ),
        (
            "盈利因子",
            "" if profit_factor_raw is None or profit_factor_raw == "" else f"{float(profit_factor_raw):.2f}",
            "pos" if profit_factor_raw is not None and float(profit_factor_raw) >= 1.5 else "neutral",
            "",
        ),
        (
            "毛利",
            _format_amount(gross_profit_raw),
            "pos" if gross_profit_raw is not None and float(gross_profit_raw) > 0 else "neutral",
            "",
        ),
        (
            "总费用",
            _metric_display(
                metrics,
                ("trade_quality", "transaction_cost"),
                ("validation", "TransactionCost"),
                "TransactionCost",
            ),
            "neg",
            "",
        ),
    ]

    # Hero 大字：把累计收益做成 hero-aside 的 KPI chip（保留正文 6 卡）
    hero_headline_label = "累计收益"
    hero_headline_value = _metric_display(
        metrics,
        ("performance", "cumulative_return_pct"),
        ("performance", "net_return_pct"),
        ("validation", "NetReturnPct"),
        "NetReturnPct",
        "net_return_pct",
    )
    hero_headline_tone = _kpi_tone_for(hero_headline_label, cum_ret_raw)
    hero_aside = _html_kpi(
        hero_headline_label,
        hero_headline_value,
        tone=hero_headline_tone,
        suffix="%",
    )

    trades = list(report.get("trades") or [])
    events = list(report.get("events") or [])
    artifact_paths = report.get("artifact_paths")

    parts = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_escape_html(str(report.get('report_name') or 'Strategy Studio 回测报告'))}</title>",
        "<style>",
        _html_report_css(),
        "</style>",
        "</head>",
        "<body>",
        '<main class="report">',
        '<section class="hero">',
        '<div class="hero-row">',
        '<div class="hero-main">',
        '<div class="eyebrow">Strategy Studio CLI Report</div>',
        f"<h1>{_escape_html(str(report.get('report_name') or '未命名报告'))}</h1>",
        '<div class="meta-grid">',
        _html_meta_item("标的", report.get("symbol")),
        _html_meta_item("周期", report.get("interval")),
        _html_meta_item("策略", report.get("strategy_kind")),
        (_html_meta_item("研究口径", "复权价格模拟；信号次日开盘成交；数量为复权模拟单位") if (dict(metrics.get("extra") or {}).get("accounting_model") == "adjusted_research_units") else ""),
        _html_meta_item("生成时间", report.get("created_at")),
        _html_meta_item("数据开始", report.get("dataset_start")),
        _html_meta_item("数据结束", report.get("dataset_end")),
        _html_meta_item("验证开始", report.get("validation_start") or "-", sub="起点"),
        _html_meta_item("验证结束", report.get("validation_end") or "-", sub="终点"),
        "</div>",
        "</div>",
        '<aside class="hero-aside">',
        hero_aside,
        "</aside>",
        "</div>",
        "</section>",
        '<section class="kpis">',
        "".join(_html_kpi(label, value, tone=tone, suffix=suffix) for label, value, tone, suffix in kpis),
        "</section>",
        _html_investment_brief(report),
        _html_artifact_section(artifact_paths),
        _html_benchmark_comparison(report),
        '<section class="chart kline-chart">',
        "<h2>K线与交易点位</h2>",
        _html_kline_chart(price_bars, trades),
        "</section>",
        '<section class="charts">',
        _html_chart_with_benchmarks("权益曲线", equity_points, benchmarks, empty_text="暂无权益曲线数据", fill_below=True),
        _html_chart("回撤曲线", drawdown_points, empty_text="暂无回撤数据", value_format="pct", fill_below=False),
        "</section>",
        _html_post_trade_charts(trades),
        '<section class="grid-two">',
        _html_panel("参数", _html_kv_table(report.get("parameters") or {})),
        _html_panel("执行上下文", _html_kv_table(report.get("artifacts") or {})),
        "</section>",
        '<section class="grid-two">',
        _html_panel("成交摘要", _html_trades_table(trades[:50])),
        _html_panel("事件摘要", _html_events_table(events[:50])),
        "</section>",
        '<footer class="footer">',
        f'<span class="chip"><span class="chip-label">report_id</span>{_escape_html(str(report.get("id", "-")))}</span>',
        f'<span class="chip"><span class="chip-label">job_id</span>{_escape_html(str(report.get("job_id", "-")))}</span>',
        '<span class="chip"><span class="chip-label">导出格式</span>html</span>',
        '<span class="chip"><span class="chip-label">口径</span>CLI研究报告包</span>',
        "</footer>",
        "</main>",
        "</body>",
        "</html>",
    ]
    return "".join(parts).encode("utf-8")

def _html_report_css() -> str:
    """单合约 HTML 报告样式。色值统一走 ``_tokens.PALETTE``。"""

    css_vars = _tokens.palette_css_vars()
    radius_vars = _tokens.radius_css_vars()
    spacing_vars = _tokens.spacing_css_vars()
    return f"""
:root {{ color-scheme: light; {css_vars} {radius_vars} {spacing_vars} }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--text); font-family: {FONT_FAMILY}; font-size: 14px; line-height: 1.55; }}
.report {{ max-width: 1180px; margin: 0 auto; padding: 32px 28px 48px; }}

/* ----- Hero ----- */
.hero {{ position: relative; background: linear-gradient(135deg, var(--hero-grad-from) 0%, var(--hero-grad-to) 65%); border: 1px solid var(--line); border-left: 4px solid var(--brand); border-radius: var(--r-lg); padding: 30px 36px; overflow: hidden; }}
.hero::before {{ content: ""; position: absolute; left: 36px; top: 32px; width: 8px; height: 8px; border-radius: 50%; background: var(--gold); }}
.hero-row {{ display: flex; gap: 24px; align-items: stretch; }}
.hero-main {{ flex: 1 1 auto; min-width: 0; }}
.hero-aside {{ flex: 0 0 220px; display: flex; align-items: stretch; }}
.eyebrow {{ color: var(--gold); font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; padding-left: 16px; margin-bottom: 4px; }}
.hero h1 {{ margin: 4px 0 22px; font-size: 30px; font-weight: 750; letter-spacing: -.01em; color: var(--text); }}
.meta-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
.meta-item {{ background: var(--card); border: 1px solid var(--line); border-radius: var(--r-sm); padding: 12px 14px; }}
.meta-item .label {{ color: var(--gold); font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 6px; }}
.meta-item .value {{ color: var(--text); font-weight: 650; font-size: 14px; overflow-wrap: anywhere; }}
.meta-item .meta-sub {{ color: var(--muted); font-size: 11px; margin-top: 2px; }}

/* ----- KPI strip ----- */
.kpis {{ display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 12px; margin-top: 24px; }}
.kpi {{ background: var(--card); border: 1px solid var(--line); border-radius: var(--r-md); padding: 12px 14px; transition: background .15s ease; }}
.kpi .label {{ color: var(--muted); font-size: 12px; font-weight: 600; margin-bottom: 4px; }}
.kpi .kpi-row {{ display: flex; align-items: baseline; gap: 4px; margin-top: 4px; }}
.kpi strong {{ font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--text); line-height: 1.1; }}
.kpi-suffix {{ font-size: 12px; color: var(--muted); margin-left: 2px; }}
.kpi.tone-pos {{ background: var(--pos-bg); border-color: var(--pos-line); }}
.kpi.tone-pos strong {{ color: var(--pos); }}
.kpi.tone-neg {{ background: var(--neg-bg); border-color: var(--neg-line); }}
.kpi.tone-neg strong {{ color: var(--neg); }}
.kpi.tone-neutral {{ background: var(--card); }}
.kpi.tone-neutral strong {{ color: var(--text); }}
.hero-aside .kpi {{ padding: 14px 16px; }}
.hero-aside .kpi .label {{ font-size: 11px; }}
.hero-aside .kpi strong {{ font-size: 30px; }}

/* ----- Charts ----- */
.charts {{ display: grid; grid-template-columns: 1fr; gap: 16px; margin-top: 24px; }}
.chart {{ background: var(--card); border: 1px solid var(--line); border-radius: var(--r-lg); padding: 18px 18px 14px; }}
.chart h2 {{ margin: 0 0 6px; font-size: 17px; font-weight: 700; color: var(--brand); }}
.chart .chart-caption {{ color: var(--muted); font-size: 12px; margin-bottom: 10px; }}
.chart svg {{ display: block; width: 100%; height: 280px; }}
.kline-chart {{ margin-top: 24px; }}
.kline-chart svg {{ height: 340px; }}
.chart-pair {{ margin-top: 24px; }}
.chart-pair > h2 {{ color: var(--brand); }}
.chart-split-caption {{ display: flex; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 8px; color: var(--muted); font-size: 12px; }}
.chart-split-caption .caption-left {{ color: var(--neg); font-weight: 600; }}
.chart-split-caption .caption-right {{ color: var(--brand); font-weight: 600; }}

/* ----- Executive brief / artifacts ----- */
.brief, .artifacts {{ margin-top: 24px; background: var(--card); border: 1px solid var(--line); border-radius: var(--r-lg); padding: 20px 22px; }}
.brief h2, .artifacts h2 {{ margin: 0 0 14px; font-size: 17px; color: var(--brand); }}
.brief ul, .artifacts ul {{ margin: 0; padding: 0; list-style: none; display: grid; gap: 10px; }}
.brief li {{ display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 14px; padding: 10px 0; border-top: 1px solid var(--line); }}
.brief li:first-child {{ border-top: 0; padding-top: 0; }}
.brief li span {{ color: var(--gold); font-size: 12px; font-weight: 700; }}
.brief li strong {{ color: var(--text); font-size: 14px; font-weight: 550; overflow-wrap: anywhere; }}
.brief p, .artifacts p {{ margin: 12px 0 0; color: var(--muted); font-size: 12px; }}
.artifacts ul {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.artifacts li {{ border: 1px solid var(--line); border-radius: var(--r-sm); padding: 10px 12px; background: var(--card); }}
.artifacts li span {{ display: block; color: var(--muted); font-size: 12px; }}
.artifacts li code {{ display: block; margin-top: 4px; font-family: {MONO_FAMILY}; font-size: 12px; white-space: normal; overflow-wrap: anywhere; color: var(--text); }}

/* ----- Panels ----- */
.grid-two {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 24px; }}
.panel {{ background: var(--card); border: 1px solid var(--line); border-radius: var(--r-lg); padding: 18px 20px; }}
.panel h2 {{ margin: 0 0 12px; font-size: 17px; font-weight: 700; color: var(--brand); }}

/* ----- KV table ----- */
.kv {{ width: 100%; border-collapse: collapse; }}
.kv th, .kv td {{ padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: top; text-align: left; }}
.kv th {{ width: 36%; color: var(--muted); font-weight: 600; background: transparent; font-size: 12px; white-space: nowrap; }}
.kv td {{ font-family: {MONO_FAMILY}; font-size: 12px; color: var(--text); word-break: break-all; }}
.kv tr:last-child th, .kv tr:last-child td {{ border-bottom: 0; }}
.kv details {{ margin-top: 4px; }}
.kv details summary {{ cursor: pointer; color: var(--brand); font-size: 12px; padding: 2px 0; }}
.kv details[open] summary {{ margin-bottom: 6px; }}
.kv details table {{ margin-top: 6px; width: 100%; }}

/* ----- Data tables (trades / events) ----- */
.table-wrap {{ width: 100%; overflow: auto; border: 1px solid var(--line); border-radius: var(--r-sm); background: var(--card); }}
table.data {{ width: 100%; border-collapse: collapse; background: var(--card); }}
table.data th, table.data td {{ padding: 9px 12px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }}
table.data th {{ color: #fff; background: var(--brand); font-size: 12px; font-weight: 700; white-space: nowrap; position: sticky; top: 0; }}
table.data td {{ font-size: 13px; overflow-wrap: anywhere; }}
table.data td.num {{ text-align: right; font-variant-numeric: tabular-nums; font-family: {MONO_FAMILY}; }}
table.data td.tone-pos {{ color: var(--pos); background: var(--pos-bg); }}
table.data td.tone-neg {{ color: var(--neg); background: var(--neg-bg); }}
table.data tbody tr:hover td {{ background: var(--neutral-bg); }}
table.data tbody tr:hover td.tone-pos, table.data tbody tr:hover td.tone-neg {{ filter: brightness(.97); }}
table.data td code {{ font-family: {MONO_FAMILY}; font-size: 12px; color: var(--text); background: transparent; padding: 0; }}

/* ----- Empty / footer ----- */
.empty {{ color: var(--muted); padding: 18px; background: var(--card); border: 1px dashed var(--line); border-radius: var(--r-sm); }}
.footer {{ color: var(--muted); font-size: 12px; margin-top: 24px; padding-top: 14px; border-top: 1px solid var(--line); display: flex; gap: 14px; flex-wrap: wrap; align-items: center; }}
.footer .chip {{ display: inline-block; padding: 4px 10px; border-radius: 999px; background: var(--neutral-bg); border: 1px solid var(--line); font-family: {MONO_FAMILY}; color: var(--text); }}
.footer .chip-label {{ color: var(--gold); font-weight: 700; margin-right: 4px; }}

@media (max-width: 900px) {{ .report {{ padding: 18px 14px; }} .hero-row {{ flex-direction: column; }} .hero-aside {{ flex: 0 0 auto; }} .meta-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} .kpis {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }} .grid-two, .artifacts ul {{ grid-template-columns: 1fr; }} }}
@media (max-width: 560px) {{ .meta-grid, .kpis {{ grid-template-columns: 1fr 1fr; }} h1 {{ font-size: 24px; }} }}
"""

def _html_meta_item(label: str, value: Any, *, sub: str | None = None) -> str:
    parts = [
        '<div class="meta-item">',
        f'<div class="label">{_escape_html(label)}</div>',
        f'<div class="value">{_escape_html(_format_metric(value))}</div>',
    ]
    if sub:
        parts.append(f'<div class="meta-sub">{_escape_html(sub)}</div>')
    parts.append("</div>")
    return "".join(parts)

def _html_kpi(label: str, value: str, *, tone: str = "neutral", suffix: str = "") -> str:
    """单张 KPI 卡。

    ``tone`` 取值 ``pos / neg / neutral``，驱动背景与文字着色；
    ``suffix`` 显示在 ``<strong>`` 之外（百分号 / 单位等），不影响
    ``KpiDisplaySchemaTests`` 的正则匹配（``<div class="label">…</div><strong>…</strong>``
    必须相邻，suffix 作为 ``<strong>`` 之后的 sibling 节点）。
    """

    tone_class = tone if tone in {"pos", "neg", "neutral"} else "neutral"
    return (
        f'<div class="kpi tone-{tone_class}">'
        f'<div class="label">{_escape_html(label)}</div>'
        f"<strong>{_escape_html(value)}</strong>"
        + (f'<span class="kpi-suffix">{_escape_html(suffix)}</span>' if suffix else "")
        + "</div>"
    )

def _html_panel(title: str, body: str) -> str:
    return f'<section class="panel"><h2>{_escape_html(title)}</h2><div class="panel-body">{body}</div></section>'

def _html_investment_brief(report: dict[str, Any]) -> str:
    """机构报告风格的执行摘要：先给结论，再给风险和样本口径。"""

    metrics = dict(report.get("summary_metrics") or {})
    cum_ret = _metric_lookup(metrics, ("performance", "cumulative_return_pct"), ("performance", "net_return_pct"), "NetReturnPct")
    annual = _metric_lookup(metrics, ("performance", "annual_return_pct"), "AnnualReturnPct")
    excess = _metric_lookup(metrics, ("performance", "excess_return_pct"), "StrategyVsBuyHold")
    drawdown = _metric_lookup(metrics, ("risk", "max_drawdown_pct"), "MaxDrawdownPct", "MaxDrawdown")
    sharpe = _metric_lookup(metrics, ("risk_adjusted", "sharpe_ratio"), "SharpeRatio")
    win_rate = _metric_lookup(metrics, ("trade_quality", "win_rate_pct"), "WinRatePct")
    trade_count = _metric_lookup(metrics, ("trade_quality", "trade_count"), "ClosedTrades")
    total_capital = _metric_lookup(metrics, ("capital", "total_capital"), ("performance", "total_capital"), "TotalCapital")
    final_equity = _metric_lookup(metrics, ("capital", "final_equity"), ("performance", "final_equity"), "FinalEquity")
    net_pnl = _metric_lookup(metrics, ("capital", "net_pnl"), ("performance", "net_pnl"))
    max_dd_amount = _metric_lookup(metrics, ("risk", "max_drawdown_amount"))
    fee = _metric_lookup(metrics, ("trade_quality", "transaction_cost"), "TransactionCost")
    profit_factor = _metric_lookup(metrics, ("trade_quality", "profit_factor"), "ProfitFactor")
    bars = list(report.get("price_bars") or [])
    first_bar = _safe_first_time(bars, "bar_time")
    last_bar = _safe_last_time(bars, "bar_time")
    conclusion = "策略表现中性，需结合样本外和成本敏感性继续复核。"
    cum_number = _to_float_or_none(cum_ret)
    dd_number = _to_float_or_none(drawdown)
    sharpe_number = _to_float_or_none(sharpe)
    if cum_number is not None and sharpe_number is not None:
        if cum_number > 0 and sharpe_number >= 1 and (dd_number is None or abs(dd_number) <= 20):
            conclusion = "策略在当前验证区间表现较稳健，可进入参数稳健性与样本外复核。"
        elif cum_number < 0 or sharpe_number < 0:
            conclusion = "策略在当前验证区间未形成有效风险补偿，不建议直接沿用。"

    def _fmt_amt(value: Any) -> str:
        try:
            number = float(value)
            if not math.isfinite(number):
                return "-"
            return f"¥{number:,.2f}"
        except (TypeError, ValueError):
            return "-"

    items = [
        ("核心结论", conclusion),
        ("收益概况", f"初始资金 {_fmt_amt(total_capital)}，期末权益 {_fmt_amt(final_equity)}，净盈亏 {_fmt_amt(net_pnl)}（{_format_pct(cum_number)}）。年化 {_format_pct(annual)}，超额 {_format_pct(excess)}。"),
        ("风险暴露", f"最大回撤 {_format_pct(-abs(dd_number) if dd_number is not None else None)}（{_fmt_amt(max_dd_amount)}），夏普 {_format_metric(sharpe)}，胜率 {_format_pct(win_rate)}，成交 {_format_metric(trade_count)} 笔。"),
        ("成本与质量", f"总费用 {_fmt_amt(fee)}，盈利因子 {_format_metric(profit_factor)}。"),
        ("数据口径", f"K线区间 {first_bar} 至 {last_bar}；报告区间 {report.get('validation_start') or report.get('dataset_start') or '-'} 至 {report.get('validation_end') or report.get('dataset_end') or '-'}。"),
    ]
    rows = "".join(
        f'<li><span>{_escape_html(label)}</span><strong>{_escape_html(text)}</strong></li>'
        for label, text in items
    )
    return (
        '<section class="brief">'
        "<h2>执行摘要</h2>"
        f"<ul>{rows}</ul>"
        '<p>本报告为 CLI 研究口径产物，主要用于策略复盘、样本检查和二次分析，不构成交易建议。</p>'
        "</section>"
    )

def _html_artifact_section(paths: object) -> str:
    if not isinstance(paths, dict) or not paths:
        return ""
    labels = {
        "summary": "总览 HTML",
        "kline_csv": "K线明细 CSV",
        "equity_csv": "权益曲线 CSV",
        "drawdown_csv": "回撤曲线 CSV",
        "trades_csv": "成交明细 CSV",
        "events_csv": "事件明细 CSV",
        "charts_svg": "图表摘要 SVG",
    }
    ordered_keys = ("summary", "kline_csv", "equity_csv", "drawdown_csv", "trades_csv", "events_csv", "charts_svg")
    items = []
    for key in ordered_keys:
        value = paths.get(key)
        if value:
            items.append(f"<li><span>{_escape_html(labels[key])}</span><code>{_escape_html(value)}</code></li>")
    if not items:
        return ""
    return (
        '<section class="artifacts">'
        "<h2>报告附件</h2>"
        "<p>HTML 用于阅读复盘；CSV 和 SVG 用于审计、筛选、制图和二次分析。</p>"
        f"<ul>{''.join(items)}</ul>"
        "</section>"
    )

def _html_benchmark_comparison(report: dict[str, Any]) -> str:
    """基准对比表：本策略 vs 任务配置里跑了的对照基准。"""
    benchmarks = report.get("benchmarks") or {}
    if not benchmarks:
        return ""

    metrics = dict(report.get("summary_metrics") or {})
    capital = _metric_lookup(metrics, ("capital", "total_capital"), ("performance", "total_capital"), "TotalCapital") or 200000.0

    def _bm_val(bm_key: str, field: str, default: Any = None) -> Any:
        bm = benchmarks.get(bm_key, {})
        summary = bm.get("summary", {}) if isinstance(bm, dict) else {}
        return summary.get(field, default)

    def _fmt(value: Any, as_pct: bool = False) -> str:
        if value is None or value == "":
            return "-"
        try:
            num = float(value)
        except (TypeError, ValueError):
            return "-"
        if not math.isfinite(num):
            return "-"
        if as_pct:
            return f"{num:+.2f}%"
        return f"¥{num:,.2f}"

    strat_final = _metric_lookup(metrics, ("capital", "final_equity"), ("performance", "final_equity"), "FinalEquity")
    strat_return = _metric_lookup(metrics, ("performance", "cumulative_return_pct"), ("performance", "net_return_pct"), "NetReturnPct")
    strat_dd = _metric_lookup(metrics, ("risk", "max_drawdown_pct"), "MaxDrawdownPct")
    strat_sharpe = _metric_lookup(metrics, ("risk_adjusted", "sharpe_ratio"), "SharpeRatio")
    strat_trades = _metric_lookup(metrics, ("trade_quality", "trade_count"), "ClosedTrades")
    strat_fee = _metric_lookup(metrics, ("trade_quality", "transaction_cost"), "TransactionCost")

    benchmark_keys = tuple(benchmarks.keys())
    header = ["指标", "本策略"] + [BENCHMARK_LABELS.get(k, k) for k in benchmark_keys]

    rows = [
        header,
        ["初始资金"] + [_fmt(capital)] * (1 + len(benchmark_keys)),
        [
            "期末资产",
            _fmt(strat_final),
            *[_fmt(_bm_val(k, "FinalEquity")) for k in benchmark_keys],
        ],
        [
            "收益率",
            _fmt(strat_return, as_pct=True),
            *[_fmt(_bm_val(k, "NetReturnPct"), as_pct=True) for k in benchmark_keys],
        ],
        [
            "最大回撤",
            _fmt(strat_dd, as_pct=True),
            *[_fmt(_bm_val(k, "MaxDrawdownPct"), as_pct=True) for k in benchmark_keys],
        ],
        [
            "夏普比率",
            _fmt(strat_sharpe),
            *[_fmt(_bm_val(k, "SharpeRatio")) for k in benchmark_keys],
        ],
        [
            "交易次数",
            str(strat_trades if strat_trades is not None else "-"),
            *[
                str(_bm_val(k, "TradeCount", 1 if k == "buy_hold" else "-"))
                for k in benchmark_keys
            ],
        ],
        [
            "总费用",
            _fmt(strat_fee),
            *[_fmt(_bm_val(k, "TransactionCost")) for k in benchmark_keys],
        ],
    ]

    thead = "".join(f"<th>{_escape_html(cell)}</th>" for cell in rows[0])
    tbody = ""
    for r in rows[1:]:
        tbody += "<tr>" + "".join(f"<td class=\"num\">{_escape_html(cell)}</td>" for cell in r) + "</tr>"

    return (
        '<section class="chart benchmark-comparison">'
        "<h2>基准对比</h2>"
        '<p class="section-note">买持 = 窗口首日全仓买入并持有至结束；定投(周/月) = 每周/月第一个交易日定额买入，窗口末强制清仓。</p>'
        '<div class="table-wrap">'
        '<table class="data"><thead><tr>'
        + thead
        + "</tr></thead><tbody>"
        + tbody
        + "</tbody></table></div>"
        + "</section>"
    )

def _html_trades_table(trades: list[dict[str, Any]]) -> str:
    if not trades:
        return '<div class="empty">暂无成交记录</div>'

    def _tone_for(value: Any) -> str:
        """数值 → tone CSS class。"""
        if value is None or value == "":
            return ""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return ""
        if not math.isfinite(number):
            return ""
        if number > 0:
            return " tone-pos"
        if number < 0:
            return " tone-neg"
        return ""

    rows = [
        '<div class="table-wrap">',
        '<table class="data">',
        "<thead><tr>"
        "<th>时间</th><th>方向</th><th>价格</th><th>数量</th><th>金额</th>"
        "<th>本次盈亏</th><th>累计盈亏</th><th>累计收益</th>"
        "<th>本次回撤</th><th>本次夏普</th>"
        "</tr></thead><tbody>",
    ]
    for row in trades:
        pnl = row.get("pnl")
        cum_pnl = row.get("cumulative_pnl")
        cum_ret = row.get("cumulative_return_pct")
        dd = row.get("drawdown_at_trade_pct")
        sh = row.get("rolling_sharpe_at_trade")
        # 回撤永远展示为负向色；夏普按正负着色。
        dd_tone = " tone-neg" if dd is not None and _as_float(dd) < 0 else ""
        sh_tone = ""
        if sh is not None:
            sh_num = _as_float(sh)
            if sh_num >= 1.0:
                sh_tone = " tone-pos"
            elif sh_num < 0.0:
                sh_tone = " tone-neg"

        rows.append(
            "<tr>"
            f"<td>{_escape_html(row.get('trade_time', '-'))}</td>"
            f"<td>{_escape_html(row.get('side', '-'))}</td>"
            f"<td class=\"num\">{_escape_html(_format_metric(row.get('price')))}</td>"
            f"<td class=\"num\">{_escape_html(_format_metric(row.get('quantity')))}</td>"
            f"<td class=\"num\">{_escape_html(_format_metric(row.get('amount')))}</td>"
            f"<td class=\"num{_tone_for(pnl)}\">{_escape_html(_format_metric(pnl))}</td>"
            f"<td class=\"num{_tone_for(cum_pnl)}\">{_escape_html(_format_metric(cum_pnl))}</td>"
            f"<td class=\"num{_tone_for(cum_ret)}\">{_escape_html(_format_pct(cum_ret))}</td>"
            f"<td class=\"num{dd_tone}\">{_escape_html(_format_pct(dd))}</td>"
            f"<td class=\"num{sh_tone}\">{_escape_html(_format_metric(sh))}</td>"
            "</tr>"
        )
    rows.append("</tbody></table></div>")
    return "".join(rows)

def _html_events_table(events: list[dict[str, Any]]) -> str:
    if not events:
        return '<div class="empty">暂无事件记录</div>'

    def _payload_text(payload: Any) -> str:
        if payload is None:
            return "-"
        if isinstance(payload, str):
            return payload
        if isinstance(payload, dict):
            return ", ".join(f"{k}={v}" for k, v in payload.items())
        if isinstance(payload, list):
            return ", ".join(str(item) for item in payload)
        return str(payload)

    rows = [
        '<div class="table-wrap">',
        '<table class="data">',
        "<thead><tr><th>时间</th><th>类型</th><th>价格</th><th>载荷</th></tr></thead><tbody>",
    ]
    for row in events:
        payload_text = _truncate_text(_payload_text(row.get("payload")), limit=200)
        rows.append(
            "<tr>"
            f"<td>{_escape_html(row.get('event_time', '-'))}</td>"
            f"<td>{_escape_html(row.get('event_type', '-'))}</td>"
            f"<td class=\"num\">{_escape_html(_format_metric(row.get('price')))}</td>"
            f"<td><code>{_escape_html(payload_text)}</code></td>"
            "</tr>"
        )
    rows.append("</tbody></table></div>")
    return "".join(rows)
