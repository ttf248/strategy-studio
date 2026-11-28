"""CLI 输出格式化助手：把 use_case 返回值序列化为 stdout 文本 / JSON。"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any


def print_json(payload: Any) -> None:
    """以 UTF-8 / 缩进 2 的 JSON 打印 payload，避免各 handler 重复 ``json.dumps``。"""

    print(json.dumps(payload, ensure_ascii=False, indent=2))


def wants_json(args: Any) -> bool:
    """统一从 argparse Namespace 读取 ``--json`` 标志，避免 ``getattr(args, 'json', False)`` 散落。"""

    return bool(getattr(args, "json", False))


def print_kv_pairs(pairs: Iterable[tuple[str, Any]]) -> None:
    """把 ``[(label, value), ...]`` 一行一项打印到 stdout。"""

    for label, value in pairs:
        print(f"{label}：{value}")


def print_table(headers: list[str], rows: Iterable[Iterable[Any]]) -> None:
    """简单表格打印：首行表头，后续每行用 tab 分隔（保留原有 --json 路径不变）。"""

    print("\t".join(headers))
    for row in rows:
        print("\t".join(str(cell) if cell is not None else "" for cell in row))


def extract_mapping(payload: Any, *keys: str) -> Mapping[str, Any]:
    """从 use_case 返回的 Mapping 里安全取一段 key，避免每个 handler 都写
    ``if isinstance(payload.get("xxx"), dict) else {}``。
    """

    if not isinstance(payload, Mapping):
        return {}
    for key in keys:
        candidate = payload.get(key)
        if isinstance(candidate, Mapping):
            return candidate
    return {}