from __future__ import annotations

"""校验信号段 Markdown 报告是否覆盖全部本地数据与必要章节。"""

import argparse
import json
from pathlib import Path
import re
import sys


REQUIRED_HEADINGS = (
    "## 分析范围与数据质量",
    "## 执行摘要",
    "## 胜率与总体表现",
    "## 信号段逐段复盘",
    "## 盈利段与亏损段共性",
    "## 财务、板块、市场与宏观综合结论",
    "## 风险、局限与免责声明",
)
PLACEHOLDER_PATTERNS = (
    r"\bTODO\b",
    r"\bTBD\b",
    r"\[待补充\]",
    r"<segment_id>",
    r"<公司/合约>",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="校验信号段归因 Markdown 报告完整性")
    parser.add_argument("--data", required=True, help="采集脚本输出的 JSON")
    parser.add_argument("--report", required=True, help="待校验 Markdown")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data_path = Path(args.data).expanduser().resolve()
    report_path = Path(args.report).expanduser().resolve()
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
        report = report_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"错误：无法读取输入：{exc}", file=sys.stderr)
        return 2

    errors: list[str] = []
    warnings: list[str] = []
    for heading in REQUIRED_HEADINGS:
        if heading not in report:
            errors.append(f"缺少章节：{heading}")
    for pattern in PLACEHOLDER_PATTERNS:
        if re.search(pattern, report, flags=re.IGNORECASE):
            errors.append(f"报告仍包含占位符：{pattern}")

    segments = list(data.get("segments") or [])
    missing_ids = [
        str(item.get("segment_id"))
        for item in segments
        if str(item.get("segment_id")) not in report
    ]
    if missing_ids:
        errors.append(f"未覆盖 segment ID：{', '.join(missing_ids)}")

    markdown_links = re.findall(r"\[[^\]]+\]\(https?://[^)]+\)", report)
    if segments and not markdown_links:
        errors.append("有信号段但报告没有任何联网来源链接")
    elif len(markdown_links) < min(len(segments), 3):
        warnings.append(
            f"来源链接较少：{len(markdown_links)} 个链接覆盖 {len(segments)} 个信号段"
        )

    if segments and "| ID |" not in report:
        errors.append("缺少以“ID”为首列的信号段汇总表")
    if "非投资建议" not in report:
        errors.append("免责声明未明确包含“非投资建议”")

    for warning in warnings:
        print(f"警告：{warning}")
    if errors:
        for error in errors:
            print(f"错误：{error}", file=sys.stderr)
        return 1
    print(
        f"报告校验通过：{len(segments)} 个信号段全部覆盖，"
        f"{len(markdown_links)} 个来源链接。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
