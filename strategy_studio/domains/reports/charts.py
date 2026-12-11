"""报告共享图表渲染。"""
from __future__ import annotations

from strategy_studio.domains.reports.formatting import _escape_html, _format_metric, _to_float_or_none
import math
import io
from typing import Any
from reportlab.lib import colors
from strategy_studio.domains.reports._tokens import BENCHMARK_COLORS, BENCHMARK_LABELS, PALETTE

def _render_axes_and_curve(
    points: list[tuple[str, float]],
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    value_format: str = "plain",
    baseline: float | None = 0.0,
    color: str | None = None,
    fill_below: bool = True,
    y_min: float | None = None,
    y_max: float | None = None,
) -> str:
    """绘制坐标轴 + 网格 + 刻度 + 0 基线 + polyline + 填充 + 末点标注。"""

    if not points:
        return ""

    line_color = color or PALETTE["chart-curve"]
    values = [v for _, v in points]
    if y_min is not None and y_max is not None:
        minimum = y_min
        maximum = y_max
    else:
        minimum = min(values)
        maximum = max(values)
        if minimum == maximum:
            minimum -= 1.0
            maximum += 1.0
    span = maximum - minimum
    # 给上下留 5% padding，避免折线贴边
    pad = span * 0.05
    y_min = minimum - pad
    y_max = maximum + pad
    y_span = y_max - y_min or 1.0

    n = len(points)
    x_step = width / max(n - 1, 1) if n > 1 else 0.0

    def px(idx: int) -> float:
        if n == 1:
            return x + width / 2
        return x + x_step * idx

    def py(v: float) -> float:
        return y + height - ((v - y_min) / y_span) * height

    parts: list[str] = []

    # 水平网格（4 行）
    for i in range(5):
        gy = y + height * i / 4
        parts.append(
            f'<line x1="{x}" y1="{gy:.2f}" x2="{x + width}" y2="{gy:.2f}" '
            f'stroke="{PALETTE["chart-grid"]}" stroke-width="1"/>'
        )
    # 0 基线
    if baseline is not None and y_min <= baseline <= y_max:
        by = py(baseline)
        parts.append(
            f'<line x1="{x}" y1="{by:.2f}" x2="{x + width}" y2="{by:.2f}" '
            f'stroke="{PALETTE["chart-baseline"]}" stroke-width="1.2" '
            f'stroke-dasharray="4 4"/>'
        )
    # 折线下方填充
    poly_pts: list[str] = []
    for idx, (_, value) in enumerate(points):
        poly_pts.append(f"{px(idx):.2f},{py(value):.2f}")
    if fill_below and baseline is not None and y_min <= baseline <= y_max:
        # 折线 → 右下 → 左下 → 闭合到 y_min
        baseline_y = py(baseline)
        fill_pts = poly_pts + [
            f"{px(n - 1):.2f},{baseline_y:.2f}",
            f"{px(0):.2f},{baseline_y:.2f}",
        ]
        parts.append(
            f'<polygon fill="{PALETTE["chart-fill"]}" fill-opacity="0.55" '
            f'stroke="none" points="{" ".join(fill_pts)}"/>'
        )
    # 折线本体
    parts.append(
        f'<polyline fill="none" stroke="{line_color}" stroke-width="2.2" '
        f'points="{" ".join(poly_pts)}"/>'
    )
    # 数据点圆圈
    for idx, (_, value) in enumerate(points):
        parts.append(
            f'<circle cx="{px(idx):.2f}" cy="{py(value):.2f}" r="2.4" '
            f'fill="{PALETTE["card"]}" stroke="{line_color}" stroke-width="1.2"/>'
        )
    # 末点强调
    last_px = px(n - 1)
    last_py = py(values[-1])
    parts.append(
        f'<circle cx="{last_px:.2f}" cy="{last_py:.2f}" r="4.2" '
        f'fill="{line_color}" stroke="{PALETTE["card"]}" stroke-width="1.5"/>'
    )
    # 末点数值标签（放到点的左侧，避开 X 轴 tick；末点在顶部时放到点下方）
    label_text = _format_axis_value(values[-1], value_format)
    if last_py < y + 18:
        label_y = last_py + 18
        label_anchor = "end"
        label_x = last_px
    else:
        label_y = last_py + 4
        label_anchor = "end"
        label_x = last_px - 8
    parts.append(
        f'<text x="{label_x:.2f}" y="{label_y:.2f}" text-anchor="{label_anchor}" '
        f'font-size="11" fill="{PALETTE["text"]}" font-weight="600">'
        f"终值 {label_text}</text>"
    )
    # Y 轴刻度（左 5 档）
    for i in range(5):
        ratio = i / 4
        value = y_max - y_span * ratio
        gy = y + height * ratio
        parts.append(
            f'<text x="{x - 8}" y="{gy + 4:.2f}" text-anchor="end" '
            f'font-size="11" fill="{PALETTE["muted"]}">{_format_axis_value(value, value_format)}</text>'
        )
    # X 轴刻度（start / mid / end）
    x_ticks = [0, n // 2, n - 1] if n >= 3 else list(range(n))
    for tick_idx in x_ticks:
        if tick_idx < 0 or tick_idx >= n:
            continue
        tx = px(tick_idx)
        label = points[tick_idx][0] or "-"
        # 太长就截到 10 字符
        if len(label) > 10:
            label = label[:10]
        parts.append(
            f'<text x="{tx:.2f}" y="{y + height + 16:.2f}" text-anchor="middle" '
            f'font-size="11" fill="{PALETTE["muted"]}">{_escape_html(label)}</text>'
        )
    return "".join(parts)

def _format_axis_value(value: float, fmt: str) -> str:
    """根据 ``value_format`` 格式化坐标轴数值。"""

    if fmt == "pct":
        return f"{value:+.2f}%"
    return f"{value:,.2f}"

def _build_equity_curve_png(equity_curve: list[dict[str, Any]]) -> bytes | None:
    """用 matplotlib 把权益曲线渲染成 PNG 字节。失败返回 None（PDF 仍可生成）。"""

    if not equity_curve:
        return None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        times = [row.get("curve_time", "") for row in equity_curve]
        equities = [float(row.get("equity", 0.0) or 0.0) for row in equity_curve]
        fig, axis = plt.subplots(figsize=(7.5, 3.0), dpi=120)
        axis.plot(range(len(equities)), equities, color=PALETTE["brand"], linewidth=1.4)
        axis.set_title("Equity Curve")
        axis.set_xlabel("bar index")
        axis.set_ylabel("equity")
        axis.grid(True, linestyle=":", linewidth=0.4, alpha=0.6)
        axis.set_xticks([])
        buf = io.BytesIO()
        fig.tight_layout()
        fig.savefig(buf, format="png")
        plt.close(fig)
        return buf.getvalue()
    except Exception:
        return None

def _html_kline_chart(price_bars: list[dict[str, Any]], trades: list[dict[str, Any]]) -> str:
    if not price_bars:
        return '<div class="empty">暂无K线数据；持久化报告需要在导出阶段重新读取行情快照。</div>'

    # 控制单文件 HTML 尺寸：最多取最近 220 根K线，交易点位仍按可见区间过滤。
    visible = price_bars[-220:]
    parsed: list[dict[str, Any]] = []
    for row in visible:
        open_v = _to_float_or_none(row.get("open") or row.get("Open"))
        high_v = _to_float_or_none(row.get("high") or row.get("High"))
        low_v = _to_float_or_none(row.get("low") or row.get("Low"))
        close_v = _to_float_or_none(row.get("close") or row.get("Close"))
        if None in (open_v, high_v, low_v, close_v):
            continue
        parsed.append(
            {
                "time": str(row.get("bar_time") or row.get("Date") or "")[:10],
                "open": open_v,
                "high": high_v,
                "low": low_v,
                "close": close_v,
                "volume": _to_float_or_none(row.get("volume") or row.get("Volume")) or 0.0,
            }
        )
    if not parsed:
        return '<div class="empty">K线数据字段不完整，无法绘制。</div>'

    width, height = 940, 340
    chart_x, chart_y, chart_w, chart_h = 64, 28, 850, 230
    values = [float(item["high"]) for item in parsed] + [float(item["low"]) for item in parsed]
    y_min = min(values)
    y_max = max(values)
    if y_min == y_max:
        y_min -= 1.0
        y_max += 1.0
    pad = (y_max - y_min) * 0.05
    y_min -= pad
    y_max += pad
    span = y_max - y_min or 1.0
    step = chart_w / max(len(parsed), 1)
    candle_w = max(2.0, min(8.0, step * 0.58))

    def py(value: float) -> float:
        return chart_y + chart_h - ((value - y_min) / span) * chart_h

    parts: list[str] = [f'<div class="chart-caption">显示最近 {len(parsed)} 根K线；买卖点按成交明细叠加。</div>']
    parts.append(f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="K线与买卖点">')
    for i in range(5):
        gy = chart_y + chart_h * i / 4
        parts.append(f'<line x1="{chart_x}" y1="{gy:.2f}" x2="{chart_x + chart_w}" y2="{gy:.2f}" stroke="{PALETTE["chart-grid"]}" stroke-width="1"/>')
        tick = y_max - span * i / 4
        parts.append(f'<text x="{chart_x - 8}" y="{gy + 4:.2f}" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">{tick:,.2f}</text>')
    time_to_x: dict[str, float] = {}
    for idx, row in enumerate(parsed):
        cx = chart_x + step * idx + step / 2
        time_to_x[str(row["time"])] = cx
        open_y = py(float(row["open"]))
        high_y = py(float(row["high"]))
        low_y = py(float(row["low"]))
        close_y = py(float(row["close"]))
        up = float(row["close"]) >= float(row["open"])
        color = PALETTE["pos"] if up else PALETTE["neg"]
        body_y = min(open_y, close_y)
        body_h = max(abs(close_y - open_y), 1.5)
        parts.append(f'<line x1="{cx:.2f}" y1="{high_y:.2f}" x2="{cx:.2f}" y2="{low_y:.2f}" stroke="{color}" stroke-width="1"/>')
        parts.append(f'<rect x="{cx - candle_w / 2:.2f}" y="{body_y:.2f}" width="{candle_w:.2f}" height="{body_h:.2f}" fill="{color}" fill-opacity="{0.75 if up else 0.6}"/>')
    for tick_idx in sorted({0, len(parsed) // 2, len(parsed) - 1}):
        label = str(parsed[tick_idx]["time"])
        cx = chart_x + step * tick_idx + step / 2
        parts.append(f'<text x="{cx:.2f}" y="{chart_y + chart_h + 18}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">{_escape_html(label)}</text>')

    trade_markers = 0
    buy_count = 0
    sell_count = 0
    for trade in trades:
        trade_day = str(trade.get("trade_time") or "")[:10]
        cx = time_to_x.get(trade_day)
        price = _to_float_or_none(trade.get("price"))
        if cx is None or price is None:
            continue
        trade_markers += 1
        side = str(trade.get("side") or "").upper()
        is_buy = side in {"BUY", "LONG", "ENTRY"}
        if is_buy:
            buy_count += 1
        else:
            sell_count += 1
        marker_y = py(price)
        # 1) 整列竖虚线 + 整行横虚线：把成交价 + 成交日同时高亮，方便读图时定位。
        parts.append(
            f'<line x1="{cx:.2f}" y1="{chart_y:.2f}" x2="{cx:.2f}" y2="{chart_y + chart_h:.2f}" '
            f'stroke="{PALETTE["gold"]}" stroke-width="0.6" stroke-dasharray="2 3" opacity="0.7"/>'
        )
        parts.append(
            f'<line x1="{chart_x:.2f}" y1="{marker_y:.2f}" x2="{chart_x + chart_w:.2f}" y2="{marker_y:.2f}" '
            f'stroke="{PALETTE["gold"]}" stroke-width="0.6" stroke-dasharray="3 3" opacity="0.5"/>'
        )
        # 2) 主标记：B 用实心向上三角（绿色 / pos），S 用空心向下三角（红色 / neg）。
        #    形状差异 + 实心 vs 空心 + 上下方向 = 三重视觉区分，避免仅靠方向难辨。
        marker_size = 6
        if is_buy:
            triangle = (
                f"{cx:.2f},{marker_y - marker_size - 2:.2f} "
                f"{cx - marker_size:.2f},{marker_y + 2:.2f} "
                f"{cx + marker_size:.2f},{marker_y + 2:.2f}"
            )
            fill = PALETTE["pos"]
            stroke_color = PALETTE["card"]
            stroke_width = 1.2
        else:
            triangle = (
                f"{cx:.2f},{marker_y + marker_size + 2:.2f} "
                f"{cx - marker_size:.2f},{marker_y - 2:.2f} "
                f"{cx + marker_size:.2f},{marker_y - 2:.2f}"
            )
            fill = "none"
            stroke_color = PALETTE["neg"]
            stroke_width = 2.0
        parts.append(
            f'<polygon points="{triangle}" fill="{fill}" stroke="{stroke_color}" '
            f'stroke-width="{stroke_width}"><title>{_escape_html(side)} {trade_day} @ {_format_metric(price)}</title></polygon>'
        )
        # 3) 字母徽章：B / S 紧贴主标记，更直观地区分买卖。
        badge_label = "B" if is_buy else "S"
        badge_fill = PALETTE["pos"] if is_buy else PALETTE["neg"]
        badge_y_offset = -marker_size - 8 if is_buy else marker_size + 14
        parts.append(
            f'<rect x="{cx - 5:.2f}" y="{marker_y + badge_y_offset - 8:.2f}" width="10" height="10" '
            f'rx="2" fill="{badge_fill}"/>'
            f'<text x="{cx:.2f}" y="{marker_y + badge_y_offset:.2f}" text-anchor="middle" '
            f'font-size="9" font-weight="700" fill="#ffffff" font-family="Microsoft YaHei, Arial">'
            f'{badge_label}</text>'
        )
        # 4) 成交价文字标签：直接标注在水平虚线右侧，避免来回对照 Y 轴。
        price_label_x = chart_x + chart_w + 4 if cx < chart_x + chart_w / 2 else chart_x - 4
        price_label_anchor = "start" if cx < chart_x + chart_w / 2 else "end"
        parts.append(
            f'<text x="{price_label_x:.2f}" y="{marker_y - 4:.2f}" text-anchor="{price_label_anchor}" '
            f'font-size="10" fill="{PALETTE["gold"]}" font-weight="700" font-family="Microsoft YaHei, Arial">'
            f'{_format_metric(price)}</text>'
        )
    legend_y = height - 30
    parts.append(
        f'<g transform="translate({chart_x},{legend_y})">'
        # 图例：B = 实心绿三角 + 字母 B；S = 空心红三角 + 字母 S。
        f'<polygon points="6,-6 0,2 12,2" fill="{PALETTE["pos"]}" stroke="{PALETTE["card"]}" stroke-width="1"/>'
        f'<rect x="1" y="-14" width="10" height="10" rx="2" fill="{PALETTE["pos"]}"/>'
        f'<text x="6" y="-6" text-anchor="middle" font-size="9" font-weight="700" fill="#ffffff" font-family="Microsoft YaHei, Arial">B</text>'
        f'<text x="18" y="2" font-size="11" fill="{PALETTE["text"]}" font-family="Microsoft YaHei, Arial">买入 ({buy_count})</text>'
        f'<polygon points="138,6 132,-2 144,-2" fill="none" stroke="{PALETTE["neg"]}" stroke-width="2"/>'
        f'<rect x="133" y="-14" width="10" height="10" rx="2" fill="{PALETTE["neg"]}"/>'
        f'<text x="138" y="-6" text-anchor="middle" font-size="9" font-weight="700" fill="#ffffff" font-family="Microsoft YaHei, Arial">S</text>'
        f'<text x="150" y="2" font-size="11" fill="{PALETTE["text"]}" font-family="Microsoft YaHei, Arial">卖出 ({sell_count})</text>'
        f'<text x="{chart_w}" y="2" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}" font-family="Microsoft YaHei, Arial">'
        f'可见交易点位：{trade_markers} 个；K线明细见附件 CSV。</text>'
        "</g>"
    )
    parts.append("</svg>")
    return "".join(parts)

def _html_chart_with_benchmarks(
    title: str,
    points: list[tuple[str, float]],
    benchmarks: dict[str, dict[str, object]],
    *,
    empty_text: str,
    value_format: str = "plain",
    fill_below: bool = True,
) -> str:
    """权益曲线 + 基准叠加对比图。"""
    if not points:
        return f'<section class="chart"><h2>{_escape_html(title)}</h2><div class="empty">{_escape_html(empty_text)}</div></section>'

    benchmark_labels = dict(BENCHMARK_LABELS)
    benchmark_colors = dict(BENCHMARK_COLORS)

    # 收集全部曲线数据计算共享 y 轴范围；只遍历 ``benchmarks`` 里真实存在的 key。
    all_values = [v for _, v in points]
    bm_point_sets: dict[str, list[tuple[str, float]]] = {}
    for bm_key in benchmarks:
        bm = benchmarks.get(bm_key, {})
        bm_curve = bm.get("equity_curve") if isinstance(bm, dict) else None
        if isinstance(bm_curve, list) and bm_curve:
            bm_pts = [
                (str(item.get("curve_time") or "")[:10], float(item.get("equity") or 0.0))
                for item in bm_curve
                if item.get("equity") is not None
            ]
            if bm_pts:
                bm_point_sets[bm_key] = bm_pts
                all_values.extend(v for _, v in bm_pts)

    y_span = max(all_values) - min(all_values) or 1.0
    shared_y_min = min(all_values) - y_span * 0.05
    shared_y_max = max(all_values) + y_span * 0.05

    first_label = points[0][0]
    last_label = points[-1][0]
    caption = f'<div class="chart-caption">区间 {first_label} → {last_label} · 共 {len(points)} 个数据点</div>'

    svg_parts = [
        '<svg viewBox="0 0 940 280" role="img" aria-label="' + _escape_html(title) + '">',
        _render_axes_and_curve(
            points, x=64, y=28, width=850, height=210,
            value_format=value_format, fill_below=fill_below,
            color=PALETTE["chart-curve"],
            y_min=shared_y_min, y_max=shared_y_max,
        ),
    ]

    for bm_key in benchmarks:
        bm_pts = bm_point_sets.get(bm_key)
        if not bm_pts:
            continue
        color = benchmark_colors.get(bm_key, "#888")
        poly_pts = _build_overlay_polyline(
            bm_pts, x=64, y=28, width=850, height=210, color=color,
            y_min=shared_y_min, y_max=shared_y_max,
        )
        if poly_pts:
            svg_parts.append(poly_pts)

    svg_parts.append(_html_benchmark_legend(benchmark_labels, benchmark_colors, benchmark_keys=tuple(benchmarks.keys())))
    svg_parts.append("</svg>")
    body = "".join(svg_parts)
    return f'<section class="chart"><h2>{_escape_html(title)}</h2>{caption}{body}</section>'

def _build_overlay_polyline(
    points: list[tuple[str, float]],
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    color: str,
    y_min: float = 0.0,
    y_max: float = 1.0,
) -> str:
    """在已有坐标系上绘制一条叠加折线（共享 y 轴范围）。"""
    y_span = y_max - y_min or 1.0
    n = len(points)

    def px(idx: int) -> float:
        if n == 1:
            return x + width / 2
        return x + width * idx / max(n - 1, 1)

    def py(v: float) -> float:
        return y + height - ((v - y_min) / y_span) * height

    poly_pts = " ".join(f"{px(i):.2f},{py(v):.2f}" for i, (_, v) in enumerate(points))
    return f'<polyline fill="none" stroke="{color}" stroke-width="1.5" stroke-dasharray="6 3" points="{poly_pts}" opacity="0.7"/>'

def _html_benchmark_legend(
    labels: dict[str, str],
    colors: dict[str, str],
    benchmark_keys: tuple[str, ...] | list[str] | None = None,
) -> str:
    """基准曲线图例；按 ``benchmark_keys`` 顺序展示，未知 key 给默认灰色。"""
    keys = list(benchmark_keys) if benchmark_keys else list(labels.keys())
    parts = ['<g transform="translate(720, 18)">']
    offset = 0
    for key in keys:
        label = labels.get(key, key)
        color = colors.get(key, "#888")
        y_pos = offset * 16
        parts.append(
            f'<line x1="0" y1="{y_pos + 8}" x2="30" y2="{y_pos + 8}" '
            f'stroke="{color}" stroke-width="2" stroke-dasharray="6 3" opacity="0.7"/>'
        )
        parts.append(
            f'<text x="36" y="{y_pos + 12}" font-size="11" fill="{PALETTE["muted"]}">{_escape_html(label)}</text>'
        )
        offset += 1
    parts.append("</g>")
    return "".join(parts)

def _html_chart(
    title: str,
    points: list[tuple[str, float]],
    *,
    empty_text: str,
    value_format: str = "plain",
    baseline: float | None = 0.0,
    color: str | None = None,
    fill_below: bool = True,
) -> str:
    """单合约图表：日期轴 + 数值轴 + 网格 + 0 基线 + polyline + 标注。"""

    if not points:
        body = f'<div class="empty">{_escape_html(empty_text)}</div>'
    else:
        # caption: 区间 + 样本数
        first_label = points[0][0]
        last_label = points[-1][0]
        caption = f'<div class="chart-caption">区间 {first_label} → {last_label} · 共 {len(points)} 个数据点</div>'
        svg = (
            '<svg viewBox="0 0 940 280" role="img" aria-label="'
            + _escape_html(title)
            + '">'
            + _render_axes_and_curve(
                points,
                x=64,
                y=28,
                width=850,
                height=210,
                value_format=value_format,
                baseline=baseline,
                color=color or PALETTE["chart-curve"],
                fill_below=fill_below,
            )
            + "</svg>"
        )
        body = caption + svg
    return f'<section class="chart"><h2>{_escape_html(title)}</h2>{body}</section>'

def _html_post_trade_charts(trades: list[dict[str, Any]]) -> str:
    """「每笔交易后：回撤 vs 滚动夏普」单张双轴 SVG。

    - 始终输出 ``<h2>每笔交易后：回撤 vs 滚动夏普</h2>`` 主标题；
    - 内部用两个子标题 ``本次回撤走势（按交易序号）`` 与
      ``本次夏普走势（按交易序号）`` 配合左/右图例；
    - 单张 SVG 画两条 ``<polyline>``（左轴回撤 % / 右轴滚动夏普），每条
      仍由 N 个点组成，满足 ``PostTradeChartsTests`` 的 ``polyline>=2`` 断言；
    - 数据点缺失（None）时跳过该点。
    """

    drawdown_points: list[tuple[str, float]] = []
    sharpe_points: list[tuple[str, float]] = []
    trade_index = 0
    for row in trades:
        trade_index += 1
        time_label = str(row.get("trade_time") or "")[:10]
        dd = row.get("drawdown_at_trade_pct")
        sh = row.get("rolling_sharpe_at_trade")
        try:
            if dd is not None:
                drawdown_points.append((time_label or f"T{trade_index}", float(dd)))
        except (TypeError, ValueError):
            pass
        try:
            if sh is not None:
                sharpe_points.append((time_label or f"T{trade_index}", float(sh)))
        except (TypeError, ValueError):
            pass

    if not drawdown_points and not sharpe_points:
        return ""

    svg = _render_post_trade_dual_axis(
        drawdown_points,
        sharpe_points,
        x=70,
        y=28,
        width=830,
        height=280,
    )
    caption = (
        '<div class="chart-split-caption">'
        '<span class="caption-left">本次回撤走势（按交易序号）</span>'
        '<span class="caption-right">本次夏普走势（按交易序号）</span>'
        "</div>"
    )
    return (
        '<section class="chart chart-pair">'
        "<h2>每笔交易后：回撤 vs 滚动夏普</h2>"
        + caption
        + svg
        + "</section>"
    )

def _render_post_trade_dual_axis(
    drawdown_points: list[tuple[str, float]],
    sharpe_points: list[tuple[str, float]],
    *,
    x: int,
    y: int,
    width: int,
    height: int,
) -> str:
    """绘制回撤（左轴 %）+ 夏普（右轴 无单位）双轴图，含两条 polyline。"""

    margin_top, margin_bottom, axis_label_h = 16, 38, 18
    plot_h = height - margin_top - margin_bottom - axis_label_h
    plot_w = width - 70 - 18  # 左 Y 轴 70，右 Y 轴 18
    if plot_h <= 40 or plot_w <= 80:
        return '<svg viewBox="0 0 940 320"></svg>'

    n_left = len(drawdown_points)
    n_right = len(sharpe_points)
    n = max(n_left, n_right, 1)

    def x_to_px(idx: int) -> float:
        return x + (idx / max(n - 1, 1)) * plot_w

    # 左轴：drawdown %（通常 ≤0）
    left_vals = [v for _, v in drawdown_points]
    left_min = min(left_vals) if left_vals else 0.0
    left_max = max(left_vals) if left_vals else 0.0
    if left_min == left_max:
        left_min -= 1.0
        left_max = max(left_max, 0.0)
    if left_max > 0:
        left_max = 0.0  # 回撤轴 0 是天花板
    left_span = left_max - left_min or 1.0

    # 右轴：rolling sharpe（可正可负）
    right_vals = [v for _, v in sharpe_points]
    if right_vals:
        right_min = min(min(right_vals), 0.0)
        right_max = max(max(right_vals), 0.0)
    else:
        right_min, right_max = 0.0, 1.0
    if right_min == right_max:
        right_min -= 0.5
        right_max += 0.5
    right_span = right_max - right_min or 1.0

    def left_y(v: float) -> float:
        return margin_top + (left_max - v) / left_span * plot_h

    def right_y(v: float) -> float:
        return margin_top + (right_max - v) / right_span * plot_h

    parts: list[str] = [
        f'<svg viewBox="0 0 {width + 88} {height}" role="img" aria-label="每笔交易后：回撤 vs 滚动夏普">'
    ]
    # 水平网格
    for i in range(5):
        gy = margin_top + plot_h * i / 4
        parts.append(
            f'<line x1="{x}" y1="{gy:.2f}" x2="{x + plot_w}" y2="{gy:.2f}" '
            f'stroke="{PALETTE["chart-grid"]}" stroke-width="1"/>'
        )
    # 左 Y 轴
    parts.append(
        f'<line x1="{x}" y1="{margin_top}" x2="{x}" y2="{margin_top + plot_h}" '
        f'stroke="{PALETTE["chart-axis"]}" stroke-width="1.2"/>'
    )
    # 右 Y 轴
    right_axis_x = x + plot_w
    parts.append(
        f'<line x1="{right_axis_x}" y1="{margin_top}" x2="{right_axis_x}" y2="{margin_top + plot_h}" '
        f'stroke="{PALETTE["chart-axis"]}" stroke-width="1.2"/>'
    )
    # 左轴刻度（5 档）
    for i in range(5):
        ratio = i / 4
        value = left_max - left_span * ratio
        py = margin_top + plot_h * ratio
        parts.append(
            f'<text x="{x - 8}" y="{py + 4:.2f}" text-anchor="end" '
            f'font-size="11" fill="{PALETTE["muted"]}">{value:+.2f}%</text>'
        )
    # 右轴刻度
    for i in range(5):
        ratio = i / 4
        value = right_max - right_span * ratio
        py = margin_top + plot_h * ratio
        parts.append(
            f'<text x="{right_axis_x + 8}" y="{py + 4:.2f}" '
            f'font-size="11" fill="{PALETTE["muted"]}">{value:+.2f}</text>'
        )
    # X 轴刻度（最多 6 个）
    all_indices = sorted({i for i in range(n)})
    if len(all_indices) > 6:
        step = max(1, len(all_indices) // 6)
        shown = [all_indices[i] for i in range(0, len(all_indices), step)]
        if all_indices[-1] not in shown:
            shown.append(all_indices[-1])
    else:
        shown = all_indices
    for idx in shown:
        px = x_to_px(idx)
        parts.append(
            f'<line x1="{px:.2f}" y1="{margin_top + plot_h}" '
            f'x2="{px:.2f}" y2="{margin_top + plot_h + 4}" '
            f'stroke="{PALETTE["chart-axis"]}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{px:.2f}" y="{margin_top + plot_h + 18}" '
            f'text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">T{idx + 1}</text>'
        )
    # 0 基线（两条）
    left_zero_y = left_y(0)
    right_zero_y = right_y(0)
    parts.append(
        f'<line x1="{x}" y1="{left_zero_y:.2f}" x2="{right_axis_x}" y2="{left_zero_y:.2f}" '
        f'stroke="{PALETTE["chart-baseline"]}" stroke-width="1.2" stroke-dasharray="3 3"/>'
    )
    # 左轴 polyline：回撤
    if drawdown_points:
        pts = " ".join(f"{x_to_px(i):.2f},{left_y(v):.2f}" for i, (_, v) in enumerate(drawdown_points))
        parts.append(
            f'<polyline fill="none" stroke="{PALETTE["neg"]}" stroke-width="2.2" '
            f'points="{pts}"/>'
        )
        for i, (label, v) in enumerate(drawdown_points):
            px = x_to_px(i)
            py = left_y(v)
            parts.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.2" fill="{PALETTE["card"]}" '
                f'stroke="{PALETTE["neg"]}" stroke-width="1.6"/>'
            )
            parts.append(
                f'<text x="{px:.2f}" y="{py - 8:.2f}" text-anchor="middle" '
                f'font-size="10" fill="{PALETTE["neg"]}">{v:+.2f}%</text>'
            )
    # 右轴 polyline：夏普
    if sharpe_points:
        pts = " ".join(f"{x_to_px(i):.2f},{right_y(v):.2f}" for i, (_, v) in enumerate(sharpe_points))
        parts.append(
            f'<polyline fill="none" stroke="{PALETTE["brand"]}" stroke-width="2.2" '
            f'points="{pts}"/>'
        )
        for i, (label, v) in enumerate(sharpe_points):
            px = x_to_px(i)
            py = right_y(v)
            parts.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.2" fill="{PALETTE["card"]}" '
                f'stroke="{PALETTE["brand"]}" stroke-width="1.6"/>'
            )
            parts.append(
                f'<text x="{px:.2f}" y="{py - 8:.2f}" text-anchor="middle" '
                f'font-size="10" fill="{PALETTE["brand"]}">{v:+.2f}</text>'
            )
    # 轴标签
    parts.append(
        f'<text x="{x - 50}" y="{margin_top + plot_h / 2:.2f}" text-anchor="middle" '
        f'font-size="11" fill="{PALETTE["text"]}" transform="rotate(-90 {x - 50} {margin_top + plot_h / 2:.2f})">'
        f'回撤 %</text>'
    )
    parts.append(
        f'<text x="{right_axis_x + 44}" y="{margin_top + plot_h / 2:.2f}" text-anchor="middle" '
        f'font-size="11" fill="{PALETTE["text"]}" transform="rotate(90 {right_axis_x + 44} {margin_top + plot_h / 2:.2f})">'
        f'滚动夏普</text>'
    )
    # 用一个占位属性吃 right_zero_y 防止 lint 报 unused
    _ = right_zero_y
    parts.append("</svg>")
    return "".join(parts)

def _html_two_axis_scatter(
    title: str,
    points: list[dict[str, Any]],
    *,
    x_label: str,
    y_label: str,
    x_unit: str = "%",
    y_unit: str = "%",
) -> str:
    """通用二维散点图。

    每个点必须包含 ``x`` / ``y``，可选 ``label`` / ``color`` / ``size``。
    - x/y 缺失或非数字时跳过；
    - size 用于控制点的半径（默认 4）；
    - color 用于控制点的填充色（默认 brand 绿）。
    """
    if not points:
        return f'<div class="empty">暂无 {_escape_html(title)} 数据</div>'

    clean: list[dict[str, Any]] = []
    for point in points:
        x_raw = point.get("x")
        y_raw = point.get("y")
        if x_raw is None or y_raw is None:
            continue
        try:
            x_val = float(x_raw)
            y_val = float(y_raw)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(x_val) and math.isfinite(y_val)):
            continue
        try:
            size = float(point.get("size", 4.0))
        except (TypeError, ValueError):
            size = 4.0
        clean.append(
            {
                "x": x_val,
                "y": y_val,
                "label": str(point.get("label") or ""),
                "color": str(point.get("color") or "#2c7a5a"),
                "size": max(2.0, min(size, 12.0)),
            }
        )

    if not clean:
        return f'<div class="empty">暂无 {_escape_html(title)} 数据</div>'

    width, height = 940, 360
    margin_left, margin_right, margin_top, margin_bottom = 70, 24, 32, 56
    plot_w = width - margin_left - margin_right
    plot_h = height - margin_top - margin_bottom

    xs = [point["x"] for point in clean]
    ys = [point["y"] for point in clean]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    if x_min == x_max:
        x_min -= 1.0
        x_max += 1.0
    if y_min == y_max:
        y_min -= 1.0
        y_max += 1.0
    x_span = x_max - x_min
    y_span = y_max - y_min

    def x_to_px(value: float) -> float:
        return margin_left + (value - x_min) / x_span * plot_w

    def y_to_px(value: float) -> float:
        return margin_top + plot_h - (value - y_min) / y_span * plot_h

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_escape_html(title)}">',
        _build_svg_grid(
            x=margin_left, y=margin_top, width=plot_w, height=plot_h, rows=4
        ),
    ]
    # X 轴
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top + plot_h}" '
        f'x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" '
        'stroke="#1b2b34" stroke-width="1.2"/>'
    )
    # Y 轴
    parts.append(
        f'<line x1="{margin_left}" y1="{margin_top}" '
        f'x2="{margin_left}" y2="{margin_top + plot_h}" '
        'stroke="#1b2b34" stroke-width="1.2"/>'
    )
    # X 轴刻度
    for tick_index in range(5):
        ratio = tick_index / 4
        value = x_min + x_span * ratio
        px = x_to_px(value)
        parts.append(
            f'<line x1="{px:.2f}" y1="{margin_top + plot_h}" '
            f'x2="{px:.2f}" y2="{margin_top + plot_h + 4}" '
            'stroke="#1b2b34" stroke-width="1"/>'
            f'<text x="{px:.2f}" y="{margin_top + plot_h + 18}" '
            'text-anchor="middle" font-size="11" fill="#60717a">'
            f"{_format_axis_tick(value, x_unit)}</text>"
        )
    # Y 轴刻度
    for tick_index in range(5):
        ratio = tick_index / 4
        value = y_min + y_span * (1 - ratio)
        py = y_to_px(value)
        parts.append(
            f'<line x1="{margin_left - 4}" y1="{py:.2f}" '
            f'x2="{margin_left}" y2="{py:.2f}" '
            'stroke="#1b2b34" stroke-width="1"/>'
            f'<text x="{margin_left - 8}" y="{py + 4:.2f}" '
            'text-anchor="end" font-size="11" fill="#60717a">'
            f"{_format_axis_tick(value, y_unit)}</text>"
        )
    # 轴标签
    parts.append(
        f'<text x="{margin_left + plot_w / 2:.2f}" y="{height - 8}" '
        'text-anchor="middle" font-size="12" fill="#1b2b34">'
        f"{_escape_html(x_label)}</text>"
    )
    parts.append(
        f'<text x="14" y="{margin_top + plot_h / 2:.2f}" '
        'text-anchor="middle" font-size="12" fill="#1b2b34" '
        f'transform="rotate(-90 14 {margin_top + plot_h / 2:.2f})">'
        f"{_escape_html(y_label)}</text>"
    )
    # 数据点
    for point in clean:
        px = x_to_px(point["x"])
        py = y_to_px(point["y"])
        parts.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{point["size"]:.1f}" '
            f'fill="{_escape_html(point["color"])}" fill-opacity="0.65" '
            'stroke="#1b2b34" stroke-width="0.8">'
            f"<title>{_escape_html(point['label'] or f'({point["x"]:.2f}, {point["y"]:.2f})')}</title>"
            "</circle>"
        )
    parts.append("</svg>")
    body = "".join(parts)
    return f'<section class="chart"><h2>{_escape_html(title)}</h2>{body}</section>'

def _format_axis_tick(value: float, unit: str) -> str:
    if unit == "%":
        return f"{value:+.2f}%"
    return f"{value:+.2f}"

def _build_svg_grid(*, x: int, y: int, width: int, height: int, rows: int) -> str:
    parts: list[str] = []
    for idx in range(rows + 1):
        current_y = y + (height / max(rows, 1)) * idx
        parts.append(
            f'<line x1="{x}" y1="{current_y:.2f}" x2="{x + width}" y2="{current_y:.2f}" '
            f'stroke="{PALETTE["chart-grid"]}" stroke-width="1"/>'
        )
    return "".join(parts)
