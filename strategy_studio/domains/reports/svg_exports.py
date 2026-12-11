"""SVG 摘要和图表附件渲染。"""
from __future__ import annotations

from strategy_studio.domains.reports.html_exports import _kpi_tone_for
from strategy_studio.domains.reports.charts import _build_svg_grid, _html_kline_chart, _render_axes_and_curve
from strategy_studio.domains.reports.formatting import (
    _escape_svg,
    _metric_display,
    _metric_lookup,
    _safe_first_time,
    _safe_last_time,
    _truncate_text,
)
import json
from typing import Any
from strategy_studio.domains.reports._tokens import FONT_FAMILY, PALETTE

def render_report_svg(report: dict[str, Any]) -> bytes:
    """把单份报告渲染成单页 SVG 摘要卡片。色值统一走 ``_tokens.PALETTE``。"""

    width = 1440
    height = 960
    metrics = report.get("summary_metrics") or {}
    equity_curve = list(report.get("equity_curve") or [])
    drawdown_values = [float(item.get("drawdown_pct") or 0.0) for item in equity_curve]
    equity_values = [float(item.get("equity") or 0.0) for item in equity_curve]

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

    kpis: list[tuple[str, str, str]] = [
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
        ),
    ]

    header_lines = [
        "Strategy Studio CLI 报告",
        f"{report.get('report_name') or '未命名报告'}",
        f"{report.get('symbol', '-')} / {report.get('interval', '-')}",
        f"{report.get('strategy_kind', '-')}",
        f"{report.get('dataset_start', '-')} -> {report.get('dataset_end', '-')}",
    ]
    trade_count = len(report.get("trades") or [])
    event_count = len(report.get("events") or [])
    parameter_text = _truncate_text(
        json.dumps(report.get("parameters") or {}, ensure_ascii=False, separators=(",", ":")),
        limit=180,
    )
    chart_equity = _build_svg_polyline(equity_values, x=70, y=270, width=930, height=260)
    chart_drawdown = _build_svg_polyline(drawdown_values, x=70, y=610, width=930, height=160)
    chart_background = PALETTE["card"]
    svg_font = FONT_FAMILY.split(",")[0].strip().strip('"') + ", Arial, sans-serif"

    def _tone_palette(tone: str) -> tuple[str, str, str]:
        """根据 tone 返回 (背景填充, 描边色, 文字色)。"""
        if tone == "pos":
            return PALETTE["pos-bg"], PALETTE["pos-line"], PALETTE["pos"]
        if tone == "neg":
            return PALETTE["neg-bg"], PALETTE["neg-line"], PALETTE["neg"]
        return PALETTE["card"], PALETTE["line"], PALETTE["brand-600"]

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Strategy Studio 回测报告">',
        f'<rect width="100%" height="100%" fill="{PALETTE["bg"]}"/>',
        # Hero 卡片（带左侧品牌绿条 + 金色圆点）
        f'<rect x="32" y="24" width="1376" height="912" rx="18" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>',
        f'<rect x="32" y="24" width="6" height="912" fill="{PALETTE["brand"]}"/>',
        f'<circle cx="60" cy="60" r="5" fill="{PALETTE["gold"]}"/>',
        f'<text x="78" y="68" font-size="14" font-family="{svg_font}" fill="{PALETTE["gold"]}" font-weight="700" letter-spacing="2">STRATEGY STUDIO CLI REPORT</text>',
    ]
    # header_lines[0] = "Strategy Studio CLI 报告"（作为页面主标题，金色 eyebrow）
    for idx, line in enumerate(header_lines):
        if idx == 0:
            continue  # 已作为下方主标题单独渲染
        parts.append(
            f'<text x="70" y="{110 + idx * 28}" font-size="{22 if idx == 1 else 14}" '
            f'font-family="{svg_font}" fill="{PALETTE["text"] if idx == 1 else PALETTE["muted"]}" '
            f'font-weight="{"700" if idx == 1 else "400"}">{_escape_svg(line)}</text>'
        )
    # 主标题（中文）
    parts.append(
        f'<text x="70" y="110" font-size="28" font-family="{svg_font}" fill="{PALETTE["brand-600"]}" '
        f'font-weight="700">Strategy Studio CLI 报告</text>'
    )
    parts.append(
        f'<text x="70" y="252" font-size="13" font-family="{svg_font}" fill="{PALETTE["muted"]}">'
        f'生成时间: {_escape_svg(str(report.get("created_at", "-")))}'
        "</text>"
    )

    for idx, (label, value, tone) in enumerate(kpis):
        col = idx % 3
        row = idx // 3
        x = 1040 + col * 118
        y = 100 + row * 130
        fill_color, stroke_color, text_color = _tone_palette(tone)
        parts.extend(
            [
                f'<rect x="{x}" y="{y}" width="102" height="110" rx="10" fill="{fill_color}" stroke="{stroke_color}"/>',
                f'<text x="{x + 12}" y="{y + 28}" font-size="13" font-family="{svg_font}" fill="{PALETTE["muted"]}">{_escape_svg(label)}</text>',
                f'<text x="{x + 12}" y="{y + 70}" font-size="24" font-family="{svg_font}" fill="{text_color}" font-weight="700">{_escape_svg(value)}</text>',
            ]
        )

    parts.extend(
        [
            f'<rect x="56" y="280" width="962" height="284" rx="14" fill="{chart_background}" stroke="{PALETTE["line"]}"/>',
            f'<text x="76" y="318" font-size="18" font-family="{svg_font}" fill="{PALETTE["brand"]}" font-weight="700">权益曲线</text>',
            _build_svg_grid(x=70, y=332, width=930, height=210, rows=4),
            chart_equity or f'<text x="76" y="442" font-size="14" font-family="{svg_font}" fill="{PALETTE["muted"]}">暂无权益曲线数据</text>',
            f'<rect x="56" y="584" width="962" height="240" rx="14" fill="{chart_background}" stroke="{PALETTE["line"]}"/>',
            f'<text x="76" y="622" font-size="18" font-family="{svg_font}" fill="{PALETTE["brand"]}" font-weight="700">回撤曲线</text>',
            _build_svg_grid(x=70, y=640, width=930, height=120, rows=3),
            chart_drawdown or f'<text x="76" y="720" font-size="14" font-family="{svg_font}" fill="{PALETTE["muted"]}">暂无回撤数据</text>',
            f'<rect x="1040" y="280" width="324" height="220" rx="14" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>',
            f'<text x="1060" y="316" font-size="18" font-family="{svg_font}" fill="{PALETTE["brand"]}" font-weight="700">执行摘要</text>',
            f'<text x="1060" y="350" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">成交笔数: {trade_count}</text>',
            f'<text x="1060" y="376" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">事件数量: {event_count}</text>',
            f'<text x="1060" y="402" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">首笔成交: {_escape_svg(_safe_first_time(report.get("trades") or [], "trade_time"))}</text>',
            f'<text x="1060" y="428" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">最后事件: {_escape_svg(_safe_last_time(report.get("events") or [], "event_time"))}</text>',
            f'<text x="1060" y="454" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">信号参数: {_escape_svg(parameter_text or "{}")}</text>',
            f'<rect x="1040" y="520" width="324" height="304" rx="14" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>',
            f'<text x="1060" y="556" font-size="18" font-family="{svg_font}" fill="{PALETTE["brand"]}" font-weight="700">配置与范围</text>',
            f'<text x="1060" y="592" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">验证起点: {_escape_svg(str(report.get("validation_start", "-") or "-"))}</text>',
            f'<text x="1060" y="618" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">验证终点: {_escape_svg(str(report.get("validation_end", "-") or "-"))}</text>',
            f'<text x="1060" y="644" font-size="14" font-family="{svg_font}" fill="{PALETTE["text"]}">策略参数: {_escape_svg(_truncate_text(parameter_text or "{}", limit=90))}</text>',
            f'<text x="1060" y="670" font-size="14" font-family="{svg_font}" fill="{PALETTE["muted"]}">导出建议: SVG 单页摘要，适合终端与 IM 分发</text>',
            f'<text x="70" y="884" font-size="13" font-family="{svg_font}" fill="{PALETTE["muted"]}">说明: SVG 报告为 CLI 模式摘要版，数据库中仍保留完整权益、成交与事件明细。</text>',
        ]
    )
    parts.append("</svg>")
    return "".join(parts).encode("utf-8")

def _extract_first_svg(fragment: str) -> str:
    start = fragment.find("<svg")
    end = fragment.find("</svg>", start)
    if start < 0 or end < 0:
        return ""
    return fragment[start : end + len("</svg>")]

def _svg_block(title: str, inner_svg: str, *, x: int, y: int, width: int, height: int) -> str:
    content = (
        f'<g transform="translate({x + 20},{y + 40}) scale({(width - 40) / 940:.4f},{(height - 58) / 340:.4f})">{inner_svg}</g>'
        if inner_svg
        else f'<text x="{x + 20}" y="{y + 80}" font-size="13" fill="{PALETTE["muted"]}">暂无图表数据</text>'
    )
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="12" fill="{PALETTE["card"]}" stroke="{PALETTE["line"]}"/>'
        f'<text x="{x + 20}" y="{y + 28}" font-size="16" fill="{PALETTE["brand"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_escape_svg(title)}</text>'
        f"{content}"
    )

def _build_svg_polyline(values: list[float], *, x: int, y: int, width: int, height: int) -> str:
    if not values:
        return ""
    minimum = min(values)
    maximum = max(values)
    span = maximum - minimum
    points: list[str] = []
    for index, value in enumerate(values):
        px = x + (width * index / max(len(values) - 1, 1))
        if span == 0:
            py = y + height / 2
        else:
            py = y + height - ((value - minimum) / span) * height
        points.append(f"{px:.2f},{py:.2f}")
    if values[-1] >= values[0]:
        stroke, fill = PALETTE["pos"], PALETTE["pos-bg"]
    else:
        stroke, fill = PALETTE["neg"], PALETTE["neg-bg"]
    return (
        f'<polyline fill="none" stroke="{stroke}" stroke-width="2.5" points="{" ".join(points)}"/>'
        f'<circle cx="{points[-1].split(",")[0]}" cy="{points[-1].split(",")[1]}" r="4" fill="{fill}" stroke="{stroke}"/>'
    )

def render_report_charts_svg(report: dict[str, Any]) -> bytes:
    """导出独立图表 SVG：K线、权益和回撤放在一张可嵌入图中。"""

    kline_html = _html_kline_chart(list(report.get("price_bars") or []), list(report.get("trades") or []))
    equity_points = [
        (str(item.get("curve_time") or "")[:10], float(item.get("equity") or 0.0))
        for item in report.get("equity_curve") or []
    ]
    drawdown_points = [
        (str(item.get("curve_time") or "")[:10], float(item.get("drawdown_pct") or 0.0))
        for item in report.get("equity_curve") or []
    ]
    # 复用 HTML 图表里的 SVG 片段，去掉外围 div，让附件保持纯 SVG。
    kline_svg = _extract_first_svg(kline_html)
    equity_svg = (
        '<svg viewBox="0 0 940 280">'
        + _render_axes_and_curve(equity_points, x=64, y=28, width=850, height=210, fill_below=True)
        + "</svg>"
        if equity_points
        else ""
    )
    drawdown_svg = (
        '<svg viewBox="0 0 940 280">'
        + _render_axes_and_curve(drawdown_points, x=64, y=28, width=850, height=210, value_format="pct", fill_below=False, color=PALETTE["neg"])
        + "</svg>"
        if drawdown_points
        else ""
    )
    width, height = 1080, 980
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="100%" height="100%" fill="{PALETTE["bg"]}"/>',
        f'<text x="40" y="48" font-size="22" fill="{PALETTE["text"]}" font-weight="700" font-family="Microsoft YaHei, Arial">{_escape_svg(str(report.get("report_name") or "Strategy Studio 图表附件"))}</text>',
        f'<text x="40" y="78" font-size="13" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">K线、权益曲线、回撤曲线；完整数据见 CSV 附件。</text>',
        _svg_block("K线与交易点位", kline_svg, x=40, y=105, width=1000, height=350),
        _svg_block("权益曲线", equity_svg, x=40, y=480, width=1000, height=230),
        _svg_block("回撤曲线", drawdown_svg, x=40, y=735, width=1000, height=210),
        "</svg>",
    ]
    return "".join(svg).encode("utf-8")
