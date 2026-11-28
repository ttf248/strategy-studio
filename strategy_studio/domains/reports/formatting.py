"""报告值格式化、转义与安全数值读取。"""
from __future__ import annotations

import math
import html
from typing import Any

def _format_metric(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)

def _format_pct(value: Any) -> str:
    """把数字格式化成带正负号 + 百分号的字符串，便于在报告里展示收益率/回撤。"""
    if value is None or value == "":
        return "-"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return "-"
    return f"{number:+.2f}%"

def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def _to_float_or_none(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number

def _escape_html(value: Any) -> str:
    return html.escape(str(value), quote=True)

def _metric_display(metrics: dict[str, Any], *paths: object) -> str:
    value = _metric_lookup(metrics, *paths)
    if value in (None, ""):
        return "-"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)

def _metric_lookup(metrics: dict[str, Any], *paths: object) -> Any:
    for path in paths:
        if isinstance(path, tuple):
            current: Any = metrics
            for key in path:
                if not isinstance(current, dict):
                    current = None
                    break
                current = current.get(str(key))
            if current not in (None, ""):
                return current
            continue
        if isinstance(path, str):
            current = metrics.get(path)
            if current not in (None, ""):
                return current
    return None

def _truncate_text(value: str, *, limit: int) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."

def _safe_first_time(rows: list[dict[str, Any]], key: str) -> str:
    if not rows:
        return "-"
    return str(rows[0].get(key) or "-")

def _safe_last_time(rows: list[dict[str, Any]], key: str) -> str:
    if not rows:
        return "-"
    return str(rows[-1].get(key) or "-")

def _escape_svg(value: str) -> str:
    return html.escape(str(value), quote=True)
