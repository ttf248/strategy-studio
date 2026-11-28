from __future__ import annotations

"""测试运行配置。

测试是否启用、真实服务地址等只从 YAML 文件读取，避免重新引入
``STRATEGY_STUDIO_*`` 环境变量作为业务配置通道。
"""

from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEST_RUNTIME_CONFIG = Path(__file__).with_name("test-runtime.example.yaml")
LOCAL_TEST_RUNTIME_CONFIG = Path(__file__).with_name("test-runtime.local.yaml")


def load_test_runtime_config() -> dict[str, Any]:
    path = LOCAL_TEST_RUNTIME_CONFIG if LOCAL_TEST_RUNTIME_CONFIG.exists() else DEFAULT_TEST_RUNTIME_CONFIG
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise RuntimeError("读取测试运行配置需要安装 PyYAML。") from exc
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise RuntimeError(f"测试运行配置顶层必须是对象：{path}")
    return payload


def section(name: str) -> dict[str, Any]:
    value = load_test_runtime_config().get(name, {})
    if not isinstance(value, dict):
        raise RuntimeError(f"测试运行配置节点必须是对象：{name}")
    return dict(value)


def enabled(name: str) -> bool:
    return bool(section(name).get("enabled", False))


def resolve_config_path(value: object, *, default: str) -> Path:
    raw_path = str(value or default)
    candidate = Path(raw_path).expanduser()
    if candidate.is_absolute():
        return candidate
    return (DEFAULT_TEST_RUNTIME_CONFIG.parent / candidate).resolve()
