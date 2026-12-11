"""合约池只读用例。

把 ``cli._arg_helpers`` 里"打开数据库会话 → 读合约池成员 → 大写归一"
链路提到此处；API/CLI 共用同一份契约，触发 SQL 时机一致。
"""

from __future__ import annotations

from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.domains.symbols.pool_updaters import (
    SUPPORTED_POOL_UPDATE_KEYS as _SUPPORTED_POOL_UPDATE_KEYS,
    update_symbol_pool as _domain_refresh_pool,
)
from strategy_studio.domains.symbols.service import (
    add_symbol_pool_member_definition as _domain_add_member,
)
from strategy_studio.domains.symbols.service import (
    create_symbol_pool_definition as _domain_create_pool,
    import_symbol_pool_csv_definition as _domain_import_pool_csv,
)
from strategy_studio.domains.symbols.service import (
    delete_symbol_pool_definition as _domain_delete_pool,
)
from strategy_studio.domains.symbols.service import (
    delete_symbol_pool_member_definition as _domain_delete_member,
)
from strategy_studio.domains.symbols.service import (
    ensure_fixed_symbol_pools as _domain_ensure_fixed_pools,
)
from strategy_studio.domains.symbols.service import (
    fetch_symbol_pool_detail as _domain_fetch_pool_detail,
)
from strategy_studio.domains.symbols.service import (
    fetch_symbol_pool_options as _domain_fetch_pool_options,
)
from strategy_studio.domains.symbols.service import (
    update_symbol_pool_definition as _domain_update_pool,
)
from strategy_studio.domains.symbols.service import (
    update_symbol_pool_member_definition as _domain_update_member,
)
from strategy_studio.persistence.repositories import symbol_pools as _symbol_pool_repo
from strategy_studio.persistence.session import managed_session


__all__ = [
    "list_symbol_pool_specs",
    "refresh_symbol_pool",
    "ensure_fixed_symbol_pools",
    "list_symbol_pool_options",
    "fetch_symbol_pool_detail",
    "create_symbol_pool",
    "import_symbol_pool_csv",
    "update_symbol_pool",
    "delete_symbol_pool",
    "add_symbol_pool_member",
    "update_symbol_pool_member",
    "delete_symbol_pool_member",
    "SUPPORTED_SYMBOL_POOL_UPDATE_KEYS",
]


# 供 CLI YAML 校验使用的只读参考数据；实际更新仍必须经 refresh_symbol_pool 进入应用层。
SUPPORTED_SYMBOL_POOL_UPDATE_KEYS = _SUPPORTED_POOL_UPDATE_KEYS


def _session_list_symbol_pool_members_as_specs(session, pool_key: str) -> list[SymbolSpec]:
    return _symbol_pool_repo.list_symbol_pool_members_as_specs(session, pool_key)


def _session_list_symbol_pool_keys(session) -> list[str]:
    return _symbol_pool_repo.list_symbol_pool_keys(session)


def list_symbol_pool_specs(pool_key: str) -> tuple[list[str], dict[str, SymbolSpec]]:
    """读取 ``pool_key`` 对应的合约池成员，归一为大写并返回 ``(symbols, specs)``。

    当合约池不存在（或成员为空）时抛 ``ValueError``，message 给出当前实
    例下所有可用 ``pool_key`` 列表，方便 CLI 给出可执行的修正提示。
    """

    with managed_session() as session:
        specs = _session_list_symbol_pool_members_as_specs(session, pool_key)
        if not specs:
            available_keys = _session_list_symbol_pool_keys(session)
            raise ValueError(f"未知标的池：{pool_key}，可选 {available_keys}")
    symbols: list[str] = []
    specs_by_symbol: dict[str, SymbolSpec] = {}
    for spec in specs:
        normalized = spec.symbol.upper()
        specs_by_symbol[normalized] = spec
        symbols.append(normalized)
    return list(dict.fromkeys(symbols)), specs_by_symbol


def refresh_symbol_pool(pool_key: str) -> dict[str, object]:
    """刷新单个托管合约池：薄包装 ``domains.symbols.pool_updaters``。"""

    return _domain_refresh_pool(pool_key)


def ensure_fixed_symbol_pools() -> dict[str, object]:
    """同步固定研究池并清理已退役的内置池：薄包装 ``domains.symbols.service``。"""

    return _domain_ensure_fixed_pools()


# --- pool 管理写路径 --------------------------------------------------


def list_symbol_pool_options(*, active_only: bool = True) -> dict[str, object]:
    """读取合约池选项（默认仅活跃）；薄包装 ``fetch_symbol_pool_options``。"""

    return _domain_fetch_pool_options(active_only=active_only)


def fetch_symbol_pool_detail(pool_key: str, *, version_date: str | None = None) -> dict[str, object]:
    """读取单个合约池详情；pool_key 不存在时由 domain 抛 ``ValueError``。"""

    return _domain_fetch_pool_detail(pool_key, version_date=version_date)


def create_symbol_pool(*, payload: dict[str, object]) -> dict[str, object]:
    """创建合约池定义，``payload`` 与 ``SymbolPoolCreateModel.model_dump()`` 对齐。"""

    return _domain_create_pool(payload)


def import_symbol_pool_csv(*, payload: dict[str, object]) -> dict[str, object]:
    """从本地 CSV 创建或原子刷新一个托管合约池。"""

    return _domain_import_pool_csv(payload)


def update_symbol_pool(pool_key: str, *, payload: dict[str, object]) -> dict[str, object]:
    """更新合约池定义（pool_key 不允许修改）；``payload`` 为 PATCH 语义。"""

    return _domain_update_pool(pool_key, payload)


def delete_symbol_pool(pool_key: str) -> dict[str, object]:
    """物理删除一个合约池，返回被删成员数。"""

    return _domain_delete_pool(pool_key)


def add_symbol_pool_member(pool_key: str, *, payload: dict[str, object]) -> dict[str, object]:
    """向合约池追加成员；``payload`` 与 ``SymbolPoolMemberCreateModel`` 对齐。"""

    return _domain_add_member(pool_key, payload)


def update_symbol_pool_member(
    pool_key: str,
    symbol: str,
    *,
    payload: dict[str, object],
) -> dict[str, object]:
    """更新合约池内单个成员（symbol 不允许修改）。"""

    return _domain_update_member(pool_key, symbol, payload)


def delete_symbol_pool_member(pool_key: str, symbol: str) -> dict[str, object]:
    """删除合约池内单个成员。"""

    return _domain_delete_member(pool_key, symbol)
