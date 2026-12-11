"""报告导出路径规则。"""
from __future__ import annotations


EXPORT_ROOT = "outputs/exports"

def build_export_path(report_id: int, fmt: str) -> str:
    """根据 report_id 和 format 生成 ``payload_path``。

    不落盘；调用方写入实际文件后，把返回值原样存入
    ``report_artifacts_export.payload_path``。统一使用正斜杠，避免
    Windows / POSIX 平台差异。
    """

    from datetime import UTC, datetime

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    safe_format = fmt.lower().lstrip(".")
    return "/".join([EXPORT_ROOT, str(report_id), f"{safe_format}-{timestamp}.{safe_format}"])
