from __future__ import annotations

"""标的代码轻量工具。

指数/主题标的池已迁移到数据库维护；本模块只保留跨服务复用的单标的信息类型
和自定义代码兜底解析，避免运行时继续依赖代码内静态池。
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolSpec:
    """批量研究标的信息。"""

    symbol: str
    name: str
    category: str
    source: str
    pool_key: str = ""
    pool_name: str = ""


def normalize_yahoo_symbol(symbol: str) -> str:
    """把输入代码归一为 Yahoo Finance 使用的大写格式。"""

    return str(symbol or "").strip().upper()


def resolve_symbol_spec(symbol: str, default_symbol: str = "1810.HK") -> SymbolSpec:
    """解析单个标的展示名、分类和来源说明。

    标的池成员名称现在来自数据库；这里仅处理用户临时输入或库内 instrument 行。
    """

    normalized = normalize_yahoo_symbol(symbol)
    if normalized == normalize_yahoo_symbol(default_symbol):
        return SymbolSpec(symbol=normalized, name=normalized, category="默认标的", source="项目默认标的")
    return SymbolSpec(symbol=normalized, name=normalized, category="自定义标的", source="命令行输入")
