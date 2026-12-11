"""单次寻参作用域内共享只读特征；缓存不跨行情快照或任务复用。"""
from collections import OrderedDict
from contextvars import ContextVar
from functools import wraps
import json

_cache = ContextVar("strategy_feature_cache", default=None)
_MAX_BYTES = 64 * 1024 * 1024


def reset_feature_cache(enabled: bool) -> None:
    _cache.set(OrderedDict() if enabled else None)


def memoized_features(*parameter_names):
    def decorate(function):
        @wraps(function)
        def wrapped(data, *args, **kwargs):
            cache = _cache.get()
            if cache is None:
                return function(data, *args, **kwargs)
            parameters = args[0] if args and isinstance(args[0], dict) else kwargs.get("params")
            signature = ({key: parameters[key] for key in parameter_names} if parameter_names and parameters is not None
                else [args, kwargs])
            key = (function.__module__, function.__name__, id(data), json.dumps(signature, sort_keys=True))
            if key in cache:
                cache.move_to_end(key)
                return cache[key][1]
            frame = function(data, *args, **kwargs)
            size = int(frame.memory_usage(index=True, deep=True).sum())
            if size <= _MAX_BYTES:
                while cache and sum(item[2] for item in cache.values()) + size > _MAX_BYTES:
                    cache.popitem(last=False)
                cache[key] = (data, frame, size)  # 保持源对象存活，避免 id 被复用。
            return frame
        return wrapped
    return decorate
