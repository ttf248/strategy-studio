from __future__ import annotations

"""进程级 YAML 运行配置。

应用运行配置只从显式传入的 YAML 文件读取；模块内部通过本文件访问
已激活的配置，避免再散落读取环境变量。
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from strategy_studio.modules import ModulesRuntimeConfig


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class DatabaseRuntimeConfig:
    url: str = "postgresql+psycopg://postgres@localhost:5432/strategy_studio"
    admin_database: str = "postgres"
    pool_size: int = 5
    max_overflow: int = 5
    pool_timeout: int = 30
    pool_recycle: int = 1800


@dataclass(frozen=True)
class ApiRuntimeConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    cors_allowed_origins: tuple[str, ...] = ("http://127.0.0.1:3000", "http://localhost:3000")


@dataclass(frozen=True)
class FrontendRuntimeConfig:
    host: str = "127.0.0.1"
    port: int = 3000
    api_origin: str = "http://127.0.0.1:8000"
    dev_origins: tuple[str, ...] = ()


@dataclass(frozen=True)
class WorkerRuntimeConfig:
    max_processes: int = 8
    poll_interval_seconds: float = 5.0
    replace_existing: bool = False
    max_market_data_jobs: int = 2
    max_backtest_jobs: int = 8


@dataclass(frozen=True)
class CliRuntimeConfig:
    max_processes: int | None = None
    poll_interval_seconds: float = 1.0


@dataclass(frozen=True)
class SchedulerRuntimeConfig:
    config: str = "deploy/config/schedules.example.yaml"
    poll_seconds: float = 30.0
    max_processes: int = 4
    once: bool = False


@dataclass(frozen=True)
class FeishuRuntimeConfig:
    enabled: bool = False
    app_id: str = ""
    app_secret: str = ""
    chat_id: str = ""
    message_style: str = "text"
    timeout_seconds: float = 10.0


@dataclass(frozen=True)
class FeatureRuntimeConfig:
    process_control: bool = False
    process_details: bool = False
    process_scan: bool = False
    email_alerts: bool = False
    experimental_backtest: bool = False


@dataclass(frozen=True)
class RuntimeConfig:
    source_path: Path | None = None
    database: DatabaseRuntimeConfig = field(default_factory=DatabaseRuntimeConfig)
    api: ApiRuntimeConfig = field(default_factory=ApiRuntimeConfig)
    frontend: FrontendRuntimeConfig = field(default_factory=FrontendRuntimeConfig)
    worker: WorkerRuntimeConfig = field(default_factory=WorkerRuntimeConfig)
    cli: CliRuntimeConfig = field(default_factory=CliRuntimeConfig)
    scheduler: SchedulerRuntimeConfig = field(default_factory=SchedulerRuntimeConfig)
    feishu: FeishuRuntimeConfig = field(default_factory=FeishuRuntimeConfig)
    features: FeatureRuntimeConfig = field(default_factory=FeatureRuntimeConfig)
    proxy: str = ""
    fmp_api_key: str = ""
    principal_key: str = "local"
    market_data_runtime: dict[str, object] = field(default_factory=dict)
    dca_ledger_dir: str = ""
    modules: ModulesRuntimeConfig = field(default_factory=ModulesRuntimeConfig)


_ACTIVE_CONFIG: RuntimeConfig | None = None
_ACTIVE_CONFIG_PATH: Path | None = None
DEFAULT_RUNTIME_CONFIG_CANDIDATES: tuple[Path, ...] = (
    PROJECT_ROOT / "config" / "strategy-studio.local.yaml",
    PROJECT_ROOT / "config" / "strategy-studio.example.yaml",
)


def activate_runtime_config(config: RuntimeConfig) -> RuntimeConfig:
    global _ACTIVE_CONFIG, _ACTIVE_CONFIG_PATH
    _ACTIVE_CONFIG = config
    _ACTIVE_CONFIG_PATH = config.source_path
    return config


def load_and_activate_runtime_config(path: str | Path) -> RuntimeConfig:
    return activate_runtime_config(load_runtime_config(path))


def get_runtime_config() -> RuntimeConfig:
    return _ACTIVE_CONFIG or RuntimeConfig()


def get_runtime_config_path() -> Path | None:
    return _ACTIVE_CONFIG_PATH


def load_runtime_config(path: str | Path) -> RuntimeConfig:
    config_path = resolve_project_path(path)
    payload = _load_yaml(config_path)
    if not isinstance(payload, dict):
        raise ValueError(f"运行配置顶层必须是对象：{config_path}")
    return _normalize_runtime_config(payload, source_path=config_path)


def resolve_default_runtime_config_path() -> Path:
    for candidate in DEFAULT_RUNTIME_CONFIG_CANDIDATES:
        if candidate.exists():
            return candidate
    candidates = " / ".join(str(path) for path in DEFAULT_RUNTIME_CONFIG_CANDIDATES)
    raise ValueError(f"未找到 CLI 公共运行时配置，请准备以下任一文件：{candidates}")


def load_default_runtime_config(path: str | Path | None = None) -> RuntimeConfig:
    if path is None:
        return load_runtime_config(resolve_default_runtime_config_path())
    return load_runtime_config(path)


def load_and_activate_default_runtime_config(path: str | Path | None = None) -> RuntimeConfig:
    return activate_runtime_config(load_default_runtime_config(path))


def resolve_project_path(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()
    return candidate


def resolve_runtime_relative_path(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    base = _ACTIVE_CONFIG_PATH.parent if _ACTIVE_CONFIG_PATH is not None else PROJECT_ROOT
    return (base / candidate).resolve()


def _load_yaml(path: Path) -> object:
    if not path.exists():
        raise ValueError(f"运行配置文件不存在：{path}")
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ValueError("读取 YAML 配置需要安装 PyYAML，请先安装 requirements.txt。") from exc
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:  # type: ignore[attr-defined]
        raise ValueError(f"运行配置 YAML 解析失败：{path}，{exc}") from exc


def _normalize_runtime_config(payload: dict[str, object], *, source_path: Path) -> RuntimeConfig:
    database = _dict(payload.get("database"))
    api = _dict(payload.get("api"))
    frontend = _dict(payload.get("frontend"))
    worker = _dict(payload.get("worker"))
    cli = _dict(payload.get("cli"))
    scheduler = _dict(payload.get("scheduler"))
    feishu = _dict(payload.get("feishu"))
    features = _dict(payload.get("features"))
    market_data_runtime = _dict(payload.get("market_data_runtime"))

    return RuntimeConfig(
        source_path=source_path,
        modules=_normalize_modules_config(payload.get("modules")),
        database=DatabaseRuntimeConfig(
            url=_string(database.get("url"), DatabaseRuntimeConfig.url),
            admin_database=_string(database.get("admin_database"), DatabaseRuntimeConfig.admin_database),
            pool_size=_int(database.get("pool_size"), DatabaseRuntimeConfig.pool_size, minimum=1),
            max_overflow=_int(database.get("max_overflow"), DatabaseRuntimeConfig.max_overflow, minimum=0),
            pool_timeout=_int(database.get("pool_timeout"), DatabaseRuntimeConfig.pool_timeout, minimum=1),
            pool_recycle=_int(database.get("pool_recycle"), DatabaseRuntimeConfig.pool_recycle, minimum=1),
        ),
        api=ApiRuntimeConfig(
            host=_string(api.get("host"), ApiRuntimeConfig.host),
            port=_int(api.get("port"), ApiRuntimeConfig.port, minimum=1),
            cors_allowed_origins=_string_tuple(api.get("cors_allowed_origins"), ApiRuntimeConfig.cors_allowed_origins),
        ),
        frontend=FrontendRuntimeConfig(
            host=_string(frontend.get("host"), FrontendRuntimeConfig.host),
            port=_int(frontend.get("port"), FrontendRuntimeConfig.port, minimum=1),
            api_origin=_string(frontend.get("api_origin"), FrontendRuntimeConfig.api_origin).rstrip("/"),
            dev_origins=_string_tuple(frontend.get("dev_origins"), FrontendRuntimeConfig.dev_origins),
        ),
        worker=WorkerRuntimeConfig(
            max_processes=_int(worker.get("max_processes"), WorkerRuntimeConfig.max_processes, minimum=1),
            poll_interval_seconds=_float(worker.get("poll_interval_seconds"), WorkerRuntimeConfig.poll_interval_seconds, minimum=0.5),
            replace_existing=_bool(worker.get("replace_existing"), WorkerRuntimeConfig.replace_existing),
            max_market_data_jobs=_int(worker.get("max_market_data_jobs"), WorkerRuntimeConfig.max_market_data_jobs, minimum=1),
            max_backtest_jobs=_int(worker.get("max_backtest_jobs"), WorkerRuntimeConfig.max_backtest_jobs, minimum=1),
        ),
        cli=CliRuntimeConfig(
            max_processes=_optional_int(cli.get("max_processes"), minimum=1),
            poll_interval_seconds=_float(cli.get("poll_interval_seconds"), CliRuntimeConfig.poll_interval_seconds, minimum=0.5),
        ),
        scheduler=SchedulerRuntimeConfig(
            config=_string(scheduler.get("config"), SchedulerRuntimeConfig.config),
            poll_seconds=_float(scheduler.get("poll_seconds"), SchedulerRuntimeConfig.poll_seconds, minimum=1),
            max_processes=_int(scheduler.get("max_processes"), SchedulerRuntimeConfig.max_processes, minimum=1),
            once=_bool(scheduler.get("once"), SchedulerRuntimeConfig.once),
        ),
        feishu=FeishuRuntimeConfig(
            enabled=_bool(feishu.get("enabled"), FeishuRuntimeConfig.enabled),
            app_id=_string(feishu.get("app_id"), ""),
            app_secret=_string(feishu.get("app_secret"), ""),
            chat_id=_string(feishu.get("chat_id"), ""),
            message_style=_string(feishu.get("message_style"), FeishuRuntimeConfig.message_style).lower(),
            timeout_seconds=_float(feishu.get("timeout_seconds"), FeishuRuntimeConfig.timeout_seconds, minimum=1),
        ),
        features=FeatureRuntimeConfig(
            process_control=_bool(features.get("process_control"), FeatureRuntimeConfig.process_control),
            process_details=_bool(features.get("process_details"), FeatureRuntimeConfig.process_details),
            process_scan=_bool(features.get("process_scan"), FeatureRuntimeConfig.process_scan),
            email_alerts=_bool(features.get("email_alerts"), FeatureRuntimeConfig.email_alerts),
            experimental_backtest=_bool(features.get("experimental_backtest"), FeatureRuntimeConfig.experimental_backtest),
        ),
        proxy=_string(payload.get("proxy"), ""),
        fmp_api_key=_string(payload.get("fmp_api_key"), ""),
        principal_key=_string(payload.get("principal_key"), RuntimeConfig.principal_key),
        market_data_runtime=market_data_runtime,
        dca_ledger_dir=_string(payload.get("dca_ledger_dir"), ""),
    )


def _normalize_modules_config(value: object) -> ModulesRuntimeConfig:
    if value is not None and not isinstance(value, dict):
        raise ValueError("modules 必须为 YAML 映射")
    fields = _dict(value)
    enabled = fields.get("enabled", [])
    if not isinstance(enabled, list) or not all(isinstance(item, str) for item in enabled):
        raise ValueError("modules.enabled 必须为模块名列表")
    profile = fields.get("profile")
    if profile is not None and not isinstance(profile, str):
        raise ValueError("modules.profile 必须为预设名")
    start_workers = fields.get("start_dependency_workers")
    return ModulesRuntimeConfig(
        profile=profile,
        enabled=tuple(enabled),
        nav_show_dependencies=_bool(fields.get("nav_show_dependencies"), False),
        start_dependency_workers=None if start_workers is None else _bool(start_workers, False),
    )


def _dict(value: object) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("运行配置中的对象节点必须是映射。")
    return dict(value)


def _string(value: object, default: str) -> str:
    if value is None:
        return default
    return str(value).strip()


def _bool(value: object, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"布尔配置值非法：{value!r}")


def _int(value: object, default: int, *, minimum: int) -> int:
    if value is None:
        return default
    parsed = int(value)
    if parsed < minimum:
        raise ValueError(f"整数配置值必须 >= {minimum}，收到 {parsed}")
    return parsed


def _optional_int(value: object, *, minimum: int) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    parsed = int(value)
    if parsed < minimum:
        raise ValueError(f"整数配置值必须 >= {minimum}，收到 {parsed}")
    return parsed


def _float(value: object, default: float, *, minimum: float) -> float:
    if value is None:
        return default
    parsed = float(value)
    if parsed < minimum:
        raise ValueError(f"数值配置值必须 >= {minimum}，收到 {parsed}")
    return parsed


def _string_tuple(value: object, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    if isinstance(value, str):
        values = [item.strip() for item in value.split(",")]
    elif isinstance(value, list):
        values = [str(item).strip() for item in value]
    else:
        raise ValueError("字符串列表配置必须是数组或逗号分隔字符串。")
    return tuple(item for item in values if item) or default
