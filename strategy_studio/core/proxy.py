from __future__ import annotations

"""Yahoo 访问代理解析。

本项目的 Yahoo 链路默认按本机代理端口访问，配置来自 YAML 运行配置。
"""

from dataclasses import dataclass

from strategy_studio.core.runtime_config import get_runtime_config


DEFAULT_YAHOO_HTTP_PROXY = "http://127.0.0.1:7897"
DEFAULT_YAHOO_ALL_PROXY = "socks5://127.0.0.1:7897"
DEFAULT_YAHOO_PROXY = DEFAULT_YAHOO_HTTP_PROXY


@dataclass(frozen=True)
class YahooProxyResolution:
    """记录最终给 yfinance 使用的代理地址与来源。"""

    proxy: str
    source: str
    env_updates: dict[str, str]


def _normalized_proxy(value: str | None) -> str:
    return (value or "").strip()


def resolve_yahoo_proxy(explicit_proxy: str | None = None, *, apply_default_env: bool = True) -> YahooProxyResolution:
    """解析 Yahoo 下载代理。

    `explicit_proxy` 仅用于函数内部的任务级覆盖；进程启动不再通过命令行或
    环境变量注入代理。
    """
    explicit_value = _normalized_proxy(explicit_proxy)
    if explicit_value:
        return YahooProxyResolution(proxy=explicit_value, source="task_config", env_updates={})

    configured_value = _normalized_proxy(get_runtime_config().proxy)
    if configured_value:
        return YahooProxyResolution(proxy=configured_value, source="yaml", env_updates={})

    return YahooProxyResolution(proxy=DEFAULT_YAHOO_PROXY, source="default_local", env_updates={})
