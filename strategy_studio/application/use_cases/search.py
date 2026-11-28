"""跨集合聚合检索用例。"""

from __future__ import annotations

from strategy_studio.domains.search import search


__all__ = ["search_aggregated"]


def search_aggregated(*, q: str | None = None, limit: int | None = None) -> dict[str, object]:
    return search(q=q, limit=limit)