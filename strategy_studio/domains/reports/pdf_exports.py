"""PDF 排版与中文字体注册。"""
from __future__ import annotations

from strategy_studio.domains.reports.charts import _build_equity_curve_png
from strategy_studio.domains.reports.formatting import _format_metric, _format_pct
from strategy_studio.domains.reports.csv_exports import _extract_run_metrics, _format_csv_number
import io
from typing import Any
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from strategy_studio.domains.reports._tokens import PALETTE

_CJK_FONT_NAME = "STSong-Light"

_CJK_FONT_REGISTERED = False

def _ensure_cjk_font() -> str:
    """注册一次 STSong-Light；失败时回落到 Helvetica（中文会变方块）。"""

    global _CJK_FONT_REGISTERED
    if not _CJK_FONT_REGISTERED:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(_CJK_FONT_NAME))
            _CJK_FONT_REGISTERED = True
        except Exception:
            return "Helvetica"
    return _CJK_FONT_NAME

def _build_pdf_styles() -> dict[str, ParagraphStyle]:
    """构造 PDF 段落样式；中文段落统一使用 STSong-Light。"""

    base = getSampleStyleSheet()
    font_name = _ensure_cjk_font()
    brand_color = colors.HexColor(PALETTE["brand"])
    text_color = colors.HexColor(PALETTE["text"])
    gold_color = colors.HexColor(PALETTE["gold"])
    muted_color = colors.HexColor(PALETTE["muted"])
    return {
        "title": ParagraphStyle(
            "Title",
            parent=base["Title"],
            fontName=font_name,
            fontSize=18,
            spaceAfter=12,
            textColor=text_color,
        ),
        "h2": ParagraphStyle(
            "Heading2",
            parent=base["Heading2"],
            fontName=font_name,
            fontSize=14,
            spaceBefore=12,
            spaceAfter=6,
            textColor=brand_color,
        ),
        "h3": ParagraphStyle(
            "Heading3",
            parent=base["Heading3"],
            fontName=font_name,
            fontSize=12,
            spaceBefore=6,
            spaceAfter=4,
            textColor=brand_color,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base["BodyText"],
            fontName=font_name,
            fontSize=10,
            leading=14,
            textColor=text_color,
        ),
        "small": ParagraphStyle(
            "Small",
            parent=base["BodyText"],
            fontName=font_name,
            fontSize=8,
            leading=10,
            textColor=muted_color,
        ),
        "eyebrow": ParagraphStyle(
            "Eyebrow",
            parent=base["BodyText"],
            fontName=font_name,
            fontSize=9,
            leading=12,
            textColor=gold_color,
        ),
    }

def render_report_pdf(report: dict[str, Any]) -> bytes:
    """把单份报告渲染为 PDF 字节。"""

    styles = _build_pdf_styles()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
        title=report.get("report_name", "backtest-report"),
        author="Strategy Studio",
    )

    story: list[Any] = []
    story.append(Paragraph(str(report.get("report_name", "未命名报告")), styles["title"]))
    summary_rows = [
        ["标的 / 周期", f"{report.get('symbol', '-')} / {report.get('interval', '-')}"],
        ["策略", str(report.get("strategy_kind", "-"))],
        ["回测区间", f"{report.get('dataset_start', '-')} ~ {report.get('dataset_end', '-')}"],
        ["生成时间", str(report.get("created_at", "-"))],
    ]
    story.append(
        Table(summary_rows, colWidths=[4 * cm, 12 * cm], style=_cover_table_style())
    )
    story.append(Spacer(1, 0.4 * cm))

    metrics = report.get("summary_metrics") or {}
    if metrics:
        story.append(Paragraph("关键指标", styles["h2"]))
        metric_rows = [
            [key, _format_metric(value)]
            for key, value in sorted(metrics.items())
            if not isinstance(value, (list, dict))
        ]
        if metric_rows:
            story.append(
                Table(
                    metric_rows,
                    colWidths=[6 * cm, 10 * cm],
                    style=_metrics_table_style(),
                )
            )
            story.append(Spacer(1, 0.4 * cm))

    png_bytes = _build_equity_curve_png(report.get("equity_curve") or [])
    if png_bytes is not None:
        story.append(Paragraph("权益曲线", styles["h2"]))
        story.append(Image(io.BytesIO(png_bytes), width=16 * cm, height=6.4 * cm))
        story.append(Spacer(1, 0.4 * cm))

    trades = list(report.get("trades") or [])[:50]
    if trades:
        story.append(Paragraph("成交明细 (前 50 条)", styles["h2"]))
        story.append(
            Table(
                _trades_table_rows(trades),
                colWidths=[
                    3.0 * cm,  # 时间
                    1.2 * cm,  # 方向
                    1.5 * cm,  # 价格
                    1.5 * cm,  # 数量
                    1.6 * cm,  # 金额
                    1.7 * cm,  # 本次盈亏
                    1.7 * cm,  # 累计盈亏
                    1.6 * cm,  # 累计收益
                    1.6 * cm,  # 本次回撤
                    1.6 * cm,  # 本次夏普
                ],
                style=_trades_table_style(),
            )
        )

    events = list(report.get("events") or [])[:30]
    if events:
        story.append(PageBreak())
        story.append(Paragraph("事件背景 (前 30 条)", styles["h2"]))
        story.append(
            Table(
                _events_table_rows(events),
                colWidths=[4 * cm, 4 * cm, 8 * cm],
                style=_events_table_style(),
            )
        )

    story.append(Spacer(1, 0.6 * cm))
    story.append(
        Paragraph(
            "本报告由 Strategy Studio 自动生成；如需溯源，请回到平台结果库查看完整明细。",
            styles["small"],
        )
    )

    doc.build(story)
    return buffer.getvalue()

def _cover_table_style() -> TableStyle:
    return TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, -1), _ensure_cjk_font()),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor(PALETTE["neutral-bg"])),
            ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor(PALETTE["brand"])),
            ("INNERGRID", (0, 0), (-1, -1), 0.2, colors.HexColor(PALETTE["line"])),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]
    )

def _metrics_table_style() -> TableStyle:
    return TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, -1), _ensure_cjk_font()),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BOX", (0, 0), (-1, -1), 0.3, colors.HexColor(PALETTE["line"])),
            ("INNERGRID", (0, 0), (-1, -1), 0.2, colors.HexColor(PALETTE["line"])),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
    )

def _trades_table_style() -> TableStyle:
    line_color = colors.HexColor(PALETTE["line"])
    brand_color = colors.HexColor(PALETTE["brand"])
    return TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, -1), _ensure_cjk_font()),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, 0), (-1, 0), brand_color),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.3, line_color),
            ("INNERGRID", (0, 0), (-1, -1), 0.2, line_color),
        ]
    )

def _trades_table_rows(trades: list[dict[str, Any]]) -> list[list[Any]]:
    """把 trades 转成 reportlab Table 数据。"""
    header = ["时间", "方向", "价格", "数量", "金额", "本次盈亏", "累计盈亏", "累计收益", "本次回撤", "本次夏普"]
    rows: list[list[Any]] = [header]
    for row in trades:
        rows.append(
            [
                str(row.get("trade_time", "-")),
                str(row.get("side", "-")),
                _format_metric(row.get("price")),
                _format_metric(row.get("quantity")),
                _format_metric(row.get("amount")),
                _format_metric(row.get("pnl")),
                _format_metric(row.get("cumulative_pnl")),
                _format_pct(row.get("cumulative_return_pct")),
                _format_pct(row.get("drawdown_at_trade_pct")),
                _format_metric(row.get("rolling_sharpe_at_trade")),
            ]
        )
    return rows

def _events_table_rows(events: list[dict[str, Any]]) -> list[list[str]]:
    header = ["时间", "类型", "备注"]
    rows: list[list[str]] = [header]
    for row in events:
        payload = row.get("payload")
        if payload is None:
            payload_str = "-"
        elif isinstance(payload, str):
            payload_str = payload
        elif isinstance(payload, dict):
            payload_str = ", ".join(f"{k}={v}" for k, v in payload.items())
        elif isinstance(payload, list):
            payload_str = ", ".join(str(v) for v in payload)
        else:
            payload_str = str(payload)
        rows.append(
            [
                str(row.get("event_time", "-")),
                str(row.get("event_type", "-")),
                payload_str[:80] if payload_str else "-",
            ]
        )
    return rows

def _events_table_style() -> TableStyle:
    return TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, -1), _ensure_cjk_font()),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PALETTE["brand"])),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
            ("BOX", (0, 0), (-1, -1), 0.3, colors.HexColor(PALETTE["line"])),
            ("INNERGRID", (0, 0), (-1, -1), 0.2, colors.HexColor(PALETTE["line"])),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
    )

def render_experiment_pdf(experiment: dict[str, Any]) -> bytes:
    """把实验批次渲染为 PDF（含汇总表和子任务明细表）。"""
    font_name = _ensure_cjk_font()
    styles = _build_pdf_styles()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm)
    story: list = []

    # 标题
    story.append(Paragraph(f"实验批次报告", styles["title"]))
    story.append(Spacer(1, 6))

    # 元信息表
    meta_rows = [
        ["实验编号", str(experiment.get("experiment_key", ""))],
        ["实验名称", str(experiment.get("experiment_name", ""))],
        ["状态", str(experiment.get("status", ""))],
        ["提交人", str(experiment.get("requested_by", ""))],
        ["创建时间", str(experiment.get("created_at", ""))],
        ["子任务数", str(len(experiment.get("runs", [])))],
    ]
    meta_table = Table(meta_rows, colWidths=[4 * cm, 12 * cm])
    meta_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BACKGROUND", (0, 0), (0, -1), colors.Color(0.95, 0.95, 0.95)),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.85, 0.85, 0.85)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 12))

    # 子任务明细表
    story.append(Paragraph("子任务明细", styles["heading2"]))
    story.append(Spacer(1, 4))

    runs = experiment.get("runs", [])
    if runs:
        table_header = ["#", "标的", "周期", "策略", "状态", "收益%", "回撤%", "夏普", "胜率%", "交易数"]
        table_rows = [table_header]
        for run in runs:
            metrics = _extract_run_metrics(run.get("result_summary"))
            table_rows.append([
                str(run.get("run_order", "")),
                str(run.get("symbol", ""))[:12],
                str(run.get("interval", "")),
                str(run.get("strategy_kind", ""))[:10],
                str(run.get("status", "")),
                _format_csv_number(metrics.get("cumulative_return_pct")),
                _format_csv_number(metrics.get("max_drawdown_pct")),
                _format_csv_number(metrics.get("sharpe_ratio")),
                _format_csv_number(metrics.get("win_rate_pct")),
                str(metrics.get("trade_count", "")),
            ])
        col_widths = [1 * cm, 2.8 * cm, 1.5 * cm, 2.5 * cm, 2 * cm, 2 * cm, 2 * cm, 1.5 * cm, 1.5 * cm, 1.5 * cm]
        detail_table = Table(table_rows, colWidths=col_widths, repeatRows=1)
        detail_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.2, 0.3, 0.5)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.Color(0.82, 0.82, 0.82)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.Color(0.96, 0.96, 0.96)]),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(detail_table)
    else:
        story.append(Paragraph("暂无子任务。", styles["body"]))

    doc.build(story)
    return buffer.getvalue()
