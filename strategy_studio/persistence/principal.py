from __future__ import annotations

"""隐式用户身份解析。

平台当前没有真正的 auth / 用户体系；为支持收藏、备注、分享等"用户级"能力，
所有相关表都带 ``principal_key`` 列（字符串常量）。本模块给出统一的默认值与
YAML 配置入口，避免业务代码各自读取配置导致口径不一致。

扩展指引：未来若引入真实身份体系，只需把 :func:`resolve_principal_key` 改为从
请求上下文（cookie / JWT / header）读取即可，调用方无需改动。
"""

from strategy_studio.core.runtime_config import get_runtime_config

#: 默认 principal 标识。所有用户级表在没有显式传入时会回落到该常量。
DEFAULT_PRINCIPAL_KEY = "default"

def resolve_principal_key(explicit: str | None = None) -> str:
    """解析当前请求 / 操作应使用的 principal 标识。

    优先级：``explicit`` 参数 > YAML `principal_key` > :data:`DEFAULT_PRINCIPAL_KEY`。
    空字符串视为未设置，回落到下一档。

    :param explicit: 调用方显式传入的值（API handler 收到的 body / query）。
    """

    if explicit:
        candidate = explicit.strip()
        if candidate:
            return candidate
    configured_value = get_runtime_config().principal_key
    if configured_value:
        candidate = configured_value.strip()
        if candidate:
            return candidate
    return DEFAULT_PRINCIPAL_KEY
