from __future__ import annotations

"""API JSON 响应字节缓存工具。"""

from typing import Any

from pydantic import TypeAdapter

from strategy_studio.core.cache import TTLCache


def serialize_cached_response_bytes(
    payload: object,
    *,
    cache: TTLCache,
    lock: Any,
    adapter: TypeAdapter,
    cache_key: str,
) -> bytes:
    """按 payload 对象身份复用序列化字节，并防止并发重复编码。"""

    cached = cache.get(cache_key)
    if cached is not None and cached[0] is payload:
        return cached[1]

    with lock:
        cached = cache.get(cache_key)
        if cached is not None and cached[0] is payload:
            return cached[1]
        response_bytes = adapter.dump_json(payload)
        cache.set(cache_key, (payload, response_bytes))
        return response_bytes
