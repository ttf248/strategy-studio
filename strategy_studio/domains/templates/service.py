from __future__ import annotations

"""策略参数模板服务。"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from strategy_studio.core.config import DEFAULT_MINUTE_INTERVAL
from strategy_studio.domains.market_data.adapters.yahoo import is_intraday_interval
from strategy_studio.persistence.models import StrategyParameterTemplate
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.templates import (
    clear_default_template_flag,
    count_reports_using_template,
    create_strategy_template,
    delete_strategy_template,
    get_strategy_template,
    get_strategy_template_by_key,
    list_strategy_templates as list_strategy_templates_repo,
    list_template_report_context as list_template_report_context_repo,
    update_strategy_template,
)
from strategy_studio.persistence.repositories.user_artifacts import (
    list_template_revisions,
    record_template_revision,
)
from strategy_studio.core.strategy.registry import (
    default_parameter_space_for_strategy,
    get_strategy_spec,
    normalize_parameter_space_for_strategy,
    validate_strategy_interval,
)
from strategy_studio.modules import is_module_enabled, require_module
from strategy_studio.core.settings import (
    DAILY_GRID_COUNTS,
    DAILY_REBOUND_DEVIATIONS,
    DAILY_REBOUND_MA_WINDOWS,
    DAILY_REBOUND_MAX_HOLD_BARS,
    DAILY_REBOUND_RSI_ENTRIES,
    DAILY_REBOUND_RSI_WINDOWS,
    DAILY_REBOUND_STOP_LOSS_ATRS,
    DAILY_REBOUND_TAKE_PROFITS,
    DAILY_SPACINGS,
    DAILY_TAKE_PROFITS,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_VALIDATION_RATIO,
    DEFAULT_VALIDATION_START,
    INTRADAY_GRID_COUNTS,
    INTRADAY_SPACINGS,
    INTRADAY_TAKE_PROFITS,
    MINUTE_REBOUND_DROP_ENTRIES,
    MINUTE_REBOUND_FADE_BLOCK_BARS,
    MINUTE_REBOUND_FADE_UPPER_SHADOWS,
    MINUTE_REBOUND_LOOKBACK_BARS,
    MINUTE_REBOUND_MAX_HOLD_BARS,
    MINUTE_REBOUND_RSI_ENTRIES,
    MINUTE_REBOUND_STOP_LOSSES,
    MINUTE_REBOUND_TAKE_PROFITS,
    StrategyKind,
    default_execution_config,
)


DEFAULT_TEMPLATE_EXECUTION_PROFILE = "realistic"
DEFAULT_TEMPLATE_JOBS = 1
GRID_PARAMETER_KEYS = ("spacings", "grid_counts", "take_profits")
DAILY_REBOUND_PARAMETER_KEYS = (
    "rsi_window",
    "rsi_entry",
    "ma_window",
    "deviation_entry_pct",
    "take_profit_pct",
    "stop_loss_atr",
    "max_hold_bars",
)
MINUTE_REBOUND_PARAMETER_KEYS = (
    "lookback_bars",
    "drop_entry_pct",
    "rsi_entry",
    "take_profit_pct",
    "stop_loss_pct",
    "max_hold_bars",
)
FADE_FILTER_PARAMETER_KEYS = ("fade_filter_upper_shadow_pct", "fade_filter_block_bars")
EXECUTION_OVERRIDE_KEYS = (
    "commission_bps",
    "slippage_bps",
    "max_position_ratio",
    "stop_loss_pct",
    "cooldown_bars",
    "benchmark",
    "left_side_policy",
    "force_exit_loss_pct",
    "position_sizing_kind",
    "risk_per_trade_pct",
)


def _normalize_optional_validation_start(value: object) -> str | None:
    """规范化回测起点；空值表示从库内最早 K 线开始整段回测。"""

    normalized = str(value or "").strip()
    return normalized or None


def _normalize_optional_validation_end(value: object) -> str | None:
    """规范化回测终点；空值表示到库内最新 K 线为止。

    ``_normalize_optional_validation_start`` 的姊妹函数，行为对称：空值
    返回 ``None``，让上游走"库内最新 K 线"的默认行为。模板字段为空时同样
    不应该写入空字符串以外的兜底值。
    """

    normalized = str(value or "").strip()
    return normalized or None


@dataclass(frozen=True)
class TemplateSeed:
    template_key: str
    template_name: str
    strategy_kind: str
    interval: str
    execution_profile: str
    validation_start: str
    validation_end: str
    lookback_days: int | None
    validation_ratio: float | None
    jobs: int
    execution_overrides_json: dict[str, object]
    parameter_space_json: dict[str, object]
    description: str
    is_active: bool = True
    is_default: bool = True


def _validate_strategy_interval(strategy_kind: str, interval: str) -> None:
    validate_strategy_interval(strategy_kind, interval)


def _normalize_string(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} 必须是字符串。")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} 不能为空。")
    return normalized


def _normalize_string_event_list(
    value: object,
    supported_events: tuple[str, ...],
    *,
    default_mode: str,
) -> list[str]:
    """规范化信号买卖事件列表；未传时按事件名做保守默认映射。"""

    supported = {item for item in supported_events}
    if value is None:
        if default_mode == "entry":
            keywords = ("buy", "golden", "rebound", "breakout")
        else:
            keywords = ("sell", "death", "fall", "breakdown")
        return [item for item in supported_events if any(keyword in item for keyword in keywords)]
    if not isinstance(value, list):
        raise ValueError("信号事件类型必须是数组。")
    normalized = [str(item).strip() for item in value if str(item).strip()]
    unknown = [item for item in normalized if item not in supported]
    if unknown:
        raise ValueError(f"信号事件类型不属于当前信号定义：{', '.join(unknown)}")
    return normalized


def _normalize_numeric_list(value: object, field_name: str, item_type: type[int] | type[float]) -> list[int] | list[float]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field_name} 必须是非空数组。")
    normalized: list[int] | list[float] = []
    for item in value:
        if item_type is int:
            normalized.append(int(item))
        else:
            normalized.append(float(item))
    return normalized


def _default_execution_overrides(profile: str) -> dict[str, object]:
    execution = default_execution_config(profile=profile)
    return {
        "commission_bps": execution.commission_bps,
        "slippage_bps": execution.slippage_bps,
        "max_position_ratio": execution.max_position_ratio,
        "stop_loss_pct": execution.stop_loss_pct,
        "cooldown_bars": execution.cooldown_bars,
        "benchmark": execution.benchmark,
        "left_side_policy": execution.left_side_policy,
        "force_exit_loss_pct": execution.force_exit_loss_pct,
    }


def default_parameter_space_for_template(strategy_kind: str, interval: str) -> dict[str, object]:
    return default_parameter_space_for_strategy(strategy_kind, interval)


def normalize_parameter_space(strategy_kind: str, parameter_space: dict[str, object] | None, interval: str) -> dict[str, object] | None:
    return normalize_parameter_space_for_strategy(strategy_kind, parameter_space, interval)


def normalize_execution_overrides(value: dict[str, object] | None, profile: str) -> dict[str, object]:
    base = _default_execution_overrides(profile)
    if value is None:
        return base
    if not isinstance(value, dict):
        raise ValueError("execution_overrides_json 必须是对象。")
    normalized = dict(base)
    for key in EXECUTION_OVERRIDE_KEYS:
        if key not in value or value[key] is None:
            continue
        if key in {"cooldown_bars"}:
            normalized[key] = int(value[key])
        elif key in {"benchmark", "left_side_policy", "position_sizing_kind"}:
            normalized[key] = str(value[key])
        else:
            normalized[key] = float(value[key])
    return normalized


def _template_to_dict(template: StrategyParameterTemplate) -> dict[str, object]:
    return {
        "id": template.id,
        "template_key": template.template_key,
        "template_name": template.template_name,
        "strategy_kind": template.strategy_kind,
        "interval": template.interval,
        "execution_profile": template.execution_profile,
        "validation_start": template.validation_start,
        "validation_end": getattr(template, "validation_end", "") or "",
        "lookback_days": template.lookback_days,
        "validation_ratio": template.validation_ratio,
        "jobs": template.jobs,
        "execution_overrides_json": template.execution_overrides_json,
        "parameter_space_json": template.parameter_space_json,
        "description": template.description,
        "is_active": template.is_active,
        "is_default": template.is_default,
        "created_at": template.created_at.isoformat(sep=" "),
        "updated_at": template.updated_at.isoformat(sep=" "),
    }


def _normalize_template_payload(
    payload: dict[str, object],
    existing: StrategyParameterTemplate | None = None,
) -> dict[str, object]:
    template_key = _normalize_string(payload.get("template_key") or (existing.template_key if existing else None), "template_key")
    template_name = _normalize_string(payload.get("template_name") or (existing.template_name if existing else None), "template_name")
    strategy_kind = _normalize_string(payload.get("strategy_kind") or (existing.strategy_kind if existing else None), "strategy_kind")
    interval = _normalize_string(payload.get("interval") or (existing.interval if existing else None), "interval")
    _validate_strategy_interval(strategy_kind, interval)

    execution_profile = str(payload.get("execution_profile") or (existing.execution_profile if existing else DEFAULT_TEMPLATE_EXECUTION_PROFILE))
    validation_start = str(payload.get("validation_start") if "validation_start" in payload else (existing.validation_start if existing else DEFAULT_VALIDATION_START))
    validation_end = str(payload.get("validation_end") if "validation_end" in payload else (getattr(existing, "validation_end", "") if existing else ""))
    lookback_days_raw = payload.get("lookback_days") if "lookback_days" in payload else (existing.lookback_days if existing else DEFAULT_LOOKBACK_DAYS)
    validation_ratio_raw = payload.get("validation_ratio") if "validation_ratio" in payload else (existing.validation_ratio if existing else DEFAULT_VALIDATION_RATIO)
    jobs_raw = payload.get("jobs") if "jobs" in payload else (existing.jobs if existing else DEFAULT_TEMPLATE_JOBS)
    execution_overrides = normalize_execution_overrides(
        payload.get("execution_overrides_json") if "execution_overrides_json" in payload else (existing.execution_overrides_json if existing else None),
        execution_profile,
    )
    parameter_space = normalize_parameter_space(
        strategy_kind,
        payload.get("parameter_space_json") if "parameter_space_json" in payload else (existing.parameter_space_json if existing else None),
        interval,
    )
    if parameter_space is None:
        parameter_space = default_parameter_space_for_template(strategy_kind, interval)

    lookback_days = int(lookback_days_raw) if lookback_days_raw is not None else None
    validation_ratio = float(validation_ratio_raw) if validation_ratio_raw is not None else None
    jobs = int(jobs_raw) if jobs_raw is not None else DEFAULT_TEMPLATE_JOBS
    if jobs <= 0:
        raise ValueError("jobs 必须是正整数。")

    description = str(payload.get("description") if "description" in payload else (existing.description if existing else ""))
    is_active = bool(payload.get("is_active") if "is_active" in payload else (existing.is_active if existing else True))
    is_default = bool(payload.get("is_default") if "is_default" in payload else (existing.is_default if existing else False))

    if interval == "1d":
        validation_ratio = None
        if lookback_days is None:
            lookback_days = DEFAULT_LOOKBACK_DAYS
    else:
        validation_start = ""
        validation_end = ""
        lookback_days = None
        if validation_ratio is None:
            validation_ratio = DEFAULT_VALIDATION_RATIO

    return {
        "template_key": template_key,
        "template_name": template_name,
        "strategy_kind": strategy_kind,
        "interval": interval,
        "execution_profile": execution_profile,
        "validation_start": validation_start,
        "validation_end": validation_end,
        "lookback_days": lookback_days,
        "validation_ratio": validation_ratio,
        "jobs": jobs,
        "execution_overrides_json": execution_overrides,
        "parameter_space_json": parameter_space,
        "description": description,
        "is_active": is_active,
        "is_default": is_default,
    }


def build_seed_templates() -> list[TemplateSeed]:
    base_execution = _default_execution_overrides("realistic")
    return [
        TemplateSeed(
            template_key="grid_daily_realistic_default",
            template_name="网格-日线实盘口径默认模板",
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("grid", "1d"),
            description="日线网格的默认平台模板。",
        ),
        TemplateSeed(
            template_key="grid_15m_realistic_default",
            template_name="网格-15m 实盘口径默认模板",
            strategy_kind="grid",
            interval="15m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("grid", "15m"),
            description="15 分钟网格的默认平台模板。",
        ),
        TemplateSeed(
            template_key="grid_1m_realistic_default",
            template_name="网格-1m 实盘口径默认模板",
            strategy_kind="grid",
            interval="1m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("grid", "1m"),
            description="1 分钟网格的默认平台模板。",
        ),
        TemplateSeed(
            template_key="dca_daily_realistic_default",
            template_name="定投-日线实盘口径默认模板",
            strategy_kind="dca",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("dca", "1d"),
            description="按交易周期固定金额买入的日线定投默认模板。",
        ),
        TemplateSeed(
            template_key="ma_cross_1d_realistic_default",
            template_name="双均线趋势-日线默认模板",
            strategy_kind="ma_cross",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("ma_cross", "1d"),
            description="用短长均线金叉/死叉验证趋势跟随的日线默认模板。",
        ),
        TemplateSeed(
            template_key="macd_trend_1d_realistic_default",
            template_name="MACD 趋势-日线默认模板",
            strategy_kind="macd_trend",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("macd_trend", "1d"),
            description="用 MACD 金叉与柱体确认验证中期动量延续性的日线默认模板。",
        ),
        TemplateSeed(
            template_key="donchian_breakout_1d_realistic_default",
            template_name="唐奇安突破-日线默认模板",
            strategy_kind="donchian_breakout",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("donchian_breakout", "1d"),
            description="用历史高点突破与退出通道验证趋势延续性的日线默认模板。",
        ),
        TemplateSeed(
            template_key="volume_breakout_1d_realistic_default",
            template_name="放量突破-日线默认模板",
            strategy_kind="volume_breakout",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("volume_breakout", "1d"),
            description="用价格突破叠加量能放大确认趋势延续性的日线默认模板。",
        ),
        TemplateSeed(
            template_key="bollinger_reversion_1d_realistic_default",
            template_name="布林带均值回归-日线默认模板",
            strategy_kind="bollinger_reversion",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("bollinger_reversion", "1d"),
            description="用布林带下轨与均值回归节奏验证震荡环境的日线默认模板。",
        ),
        TemplateSeed(
            template_key="daily_rebound_1d_realistic_default",
            template_name="日线超跌反弹-默认模板",
            strategy_kind="daily_rebound",
            interval="1d",
            execution_profile="realistic",
            validation_start=DEFAULT_VALIDATION_START,
            validation_end="",
            lookback_days=DEFAULT_LOOKBACK_DAYS,
            validation_ratio=None,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("daily_rebound", "1d"),
            description="日线超跌反弹的默认平台模板。",
        ),
        TemplateSeed(
            template_key="minute_rebound_15m_realistic_default",
            template_name="分钟急跌反抽-15m 默认模板",
            strategy_kind="minute_rebound",
            interval="15m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("minute_rebound", "15m"),
            description="15 分钟分钟急跌反抽默认模板。",
        ),
        TemplateSeed(
            template_key="minute_rebound_1m_realistic_default",
            template_name="分钟急跌反抽-1m 默认模板",
            strategy_kind="minute_rebound",
            interval="1m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("minute_rebound", "1m"),
            description="1 分钟分钟急跌反抽默认模板。",
        ),
        TemplateSeed(
            template_key="minute_rebound_fade_15m_realistic_default",
            template_name="分钟反抽+冲高回落过滤-15m 默认模板",
            strategy_kind="minute_rebound_with_fade_filter",
            interval="15m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("minute_rebound_with_fade_filter", "15m"),
            description="15 分钟反抽过滤策略默认模板。",
        ),
        TemplateSeed(
            template_key="minute_rebound_fade_1m_realistic_default",
            template_name="分钟反抽+冲高回落过滤-1m 默认模板",
            strategy_kind="minute_rebound_with_fade_filter",
            interval="1m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json=default_parameter_space_for_template("minute_rebound_with_fade_filter", "1m"),
            description="1 分钟反抽过滤策略默认模板。",
        ),
        TemplateSeed(
            template_key="minute_index_grid_retrace_1m_realistic_default",
            template_name="指数回落反弹网格-1m 默认模板",
            strategy_kind="minute_index_grid_retrace",
            interval="1m",
            execution_profile="realistic",
            validation_start="",
            validation_end="",
            lookback_days=None,
            validation_ratio=DEFAULT_VALIDATION_RATIO,
            jobs=1,
            execution_overrides_json=base_execution,
            parameter_space_json={},
            description="指数回落反弹网格的默认平台模板。",
        ),
    ]


def seed_strategy_templates(session: Session | None = None) -> int:
    owns_session = session is None
    created_or_updated = 0
    managed_session = session or open_session()
    try:
        for seed in build_seed_templates():
            payload = asdict(seed)
            existing = get_strategy_template_by_key(managed_session, seed.template_key)
            if payload["is_default"]:
                clear_default_template_flag(managed_session, seed.strategy_kind, seed.interval, exclude_id=existing.id if existing else None)
            if existing is None:
                template = create_strategy_template(managed_session, payload)
                record_template_revision(managed_session, template=template, change_summary="seed create")
            else:
                template = update_strategy_template(managed_session, existing, payload)
                record_template_revision(managed_session, template=template, change_summary="seed update")
            created_or_updated += 1
        if owns_session:
            managed_session.commit()
        return created_or_updated
    except Exception:
        if owns_session:
            managed_session.rollback()
        raise
    finally:
        if owns_session:
            managed_session.close()


def fetch_template_report_context() -> list[dict[str, object]]:
    """返回模板使用次数、近期报告、候选标的和删除预览的共同读取窗口。"""
    if not is_module_enabled("reports"):
        return []
    with open_session() as session:
        return list_template_report_context_repo(session)


def list_strategy_templates(
    strategy_kind: str | None = None,
    interval: str | None = None,
    active_only: bool = False,
) -> list[dict[str, object]]:
    with open_session() as session:
        templates = list_strategy_templates_repo(session, strategy_kind=strategy_kind, interval=interval, active_only=active_only)
        return [_template_to_dict(item) for item in templates]


def get_strategy_template_detail(template_id: int) -> dict[str, object] | None:
    with open_session() as session:
        template = get_strategy_template(session, template_id)
        if template is None:
            return None
        return _template_to_dict(template)


def create_strategy_template_entry(payload: dict[str, object]) -> dict[str, object]:
    with open_session() as session:
        normalized = _normalize_template_payload(payload)
        existing = get_strategy_template_by_key(session, normalized["template_key"])
        if existing is not None:
            raise ValueError(f"模板键已存在: {normalized['template_key']}")
        if normalized["is_default"]:
            clear_default_template_flag(session, normalized["strategy_kind"], normalized["interval"])
        template = create_strategy_template(session, normalized)
        # 写入第一条版本快照，change_summary 写明来源（manual / copy）。
        change_summary = str(payload.get("change_summary") or "manual create")
        record_template_revision(session, template=template, change_summary=change_summary)
        session.commit()
        return _template_to_dict(template)


def update_strategy_template_entry(template_id: int, payload: dict[str, object]) -> dict[str, object]:
    with open_session() as session:
        template = get_strategy_template(session, template_id)
        if template is None:
            raise ValueError("模板不存在。")
        normalized = _normalize_template_payload(payload, existing=template)
        duplicate = get_strategy_template_by_key(session, normalized["template_key"])
        if duplicate is not None and duplicate.id != template_id:
            raise ValueError(f"模板键已存在: {normalized['template_key']}")
        if normalized["is_default"]:
            clear_default_template_flag(session, normalized["strategy_kind"], normalized["interval"], exclude_id=template_id)
        template = update_strategy_template(session, template, normalized)
        change_summary = str(payload.get("change_summary") or "manual update")
        record_template_revision(session, template=template, change_summary=change_summary)
        session.commit()
        return _template_to_dict(template)


def delete_strategy_template_entry(template_id: int) -> dict[str, object]:
    """删除模板。约束：

    - 默认模板（``is_default=True``）禁止删除，避免破坏"策略 × 周期"维度的默认入口；
    - 仍有报告引用（``parameters_json.template_id == template_id``）时禁止删除，
      防止历史报告 ``template_id`` 失效。

    两种情况都返回 ``status="conflict"``；HTTP 层映射为 409。
    """

    with open_session() as session:
        template = get_strategy_template(session, template_id)
        if template is None:
            return {"status": "not_found", "template_id": template_id}
        if template.is_default:
            return {
                "status": "conflict",
                "reason": "默认模板不可删除；如需停用，请改为 is_active=false。",
                "template_id": template_id,
            }
        report_count = count_reports_using_template(session, template_id)
        if report_count > 0:
            return {
                "status": "conflict",
                "reason": f"仍有 {report_count} 份报告引用该模板，不可删除。",
                "template_id": template_id,
                "report_count": report_count,
            }
        delete_strategy_template(session, template)
        session.commit()
        return {
            "status": "deleted",
            "template_id": template_id,
            "template_key": template.template_key,
        }


def list_template_revisions_entry(template_id: int) -> list[dict[str, object]]:
    """返回某模板的版本历史；模板不存在返回空列表。"""

    with open_session() as session:
        if get_strategy_template(session, template_id) is None:
            return []
        rows = list_template_revisions(session, template_id)
        return [
            {
                "id": row.id,
                "template_id": row.template_id,
                "version": row.version,
                "snapshot_json": row.snapshot_json,
                "change_summary": row.change_summary,
                "created_by": row.created_by,
                "created_at": row.created_at.isoformat(sep=" "),
            }
            for row in rows
        ]


def _template_snapshot(template: StrategyParameterTemplate) -> dict[str, object]:
    return {
        "id": template.id,
        "template_key": template.template_key,
        "template_name": template.template_name,
        "strategy_kind": template.strategy_kind,
        "interval": template.interval,
        "execution_profile": template.execution_profile,
        "is_default": template.is_default,
    }


def resolve_backtest_request_payload(request: Any, session: Session) -> dict[str, object]:
    backtest_mode = str(getattr(request, "backtest_mode", "strategy") or "strategy").strip().lower()
    if backtest_mode not in {"strategy", "signal"}:
        raise ValueError("backtest_mode 必须是 strategy 或 signal。")

    template = None
    if backtest_mode == "strategy" and getattr(request, "template_id", None) is not None:
        template = get_strategy_template(session, int(request.template_id))
        if template is None:
            raise ValueError("所选模板不存在。")
        if not template.is_active:
            raise ValueError("所选模板已停用，无法提交新任务。")

    symbol = _normalize_string(getattr(request, "symbol", None), "symbol").upper()
    interval = str(getattr(request, "interval", None) or (template.interval if template else DEFAULT_MINUTE_INTERVAL))
    strategy_kind = str(getattr(request, "strategy_kind", None) or (template.strategy_kind if template else "grid"))
    market_data_provider = str(getattr(request, "market_data_provider", None) or "").strip().lower() or None
    market_data_adjustment_kind = str(getattr(request, "market_data_adjustment_kind", None) or "").strip().lower() or None
    if market_data_provider not in {None, "yahoo"}:
        raise ValueError("当前仅支持 market_data_provider=yahoo。")
    if market_data_adjustment_kind not in {None, "raw"}:
        raise ValueError("当前仅支持 market_data_adjustment_kind=raw。")
    if market_data_adjustment_kind is None:
        market_data_adjustment_kind = "raw"

    if backtest_mode == "signal":
        signal_key = _normalize_string(getattr(request, "signal_key", None), "signal_key").lower()
        require_module("signals", feature="信号回测")
        from strategy_studio.domains.signals.calculation import get_signal_definition, normalize_signal_parameters

        signal_definition = get_signal_definition(signal_key)
        if interval not in signal_definition.supported_intervals:
            supported = " / ".join(signal_definition.supported_intervals)
            raise ValueError(f"{signal_definition.display_name} 当前只支持 {supported} 周期。")
        signal_parameters = normalize_signal_parameters(signal_key, getattr(request, "signal_parameters", None))
        entry_events = _normalize_string_event_list(
            getattr(request, "entry_event_types", None),
            signal_definition.event_types,
            default_mode="entry",
        )
        exit_events = _normalize_string_event_list(
            getattr(request, "exit_event_types", None),
            signal_definition.event_types,
            default_mode="exit",
        )
        if not entry_events or not exit_events:
            raise ValueError("信号回测必须至少包含一个入场事件和一个出场事件。")
        strategy_kind = "signal_event"
    else:
        _validate_strategy_interval(strategy_kind, interval)
        signal_key = None
        signal_parameters = None
        entry_events = None
        exit_events = None

    execution_profile = str(getattr(request, "execution_profile", None) or (template.execution_profile if template else DEFAULT_TEMPLATE_EXECUTION_PROFILE))
    template_execution = template.execution_overrides_json if template else {}
    execution_overrides = {
        key: getattr(request, key, None) if getattr(request, key, None) is not None else template_execution.get(key)
        for key in EXECUTION_OVERRIDE_KEYS
    }
    parameter_space = normalize_parameter_space(
        strategy_kind,
        None if backtest_mode == "signal" else getattr(request, "parameter_space", None) if getattr(request, "parameter_space", None) is not None else (template.parameter_space_json if template else None),
        interval,
    ) if backtest_mode == "strategy" else None

    merged = {
        "symbol": symbol,
        "interval": interval,
        "backtest_mode": backtest_mode,
        "strategy_kind": strategy_kind,
        "signal_key": signal_key,
        "signal_parameters": signal_parameters,
        "entry_event_types": entry_events,
        "exit_event_types": exit_events,
        "market_data_provider": market_data_provider,
        "market_data_adjustment_kind": market_data_adjustment_kind,
        "validation_start": _normalize_optional_validation_start(getattr(request, "validation_start", None)),
        "validation_end": _normalize_optional_validation_end(getattr(request, "validation_end", None)),
        "lookback_days": int(getattr(request, "lookback_days", None) or (template.lookback_days if template and template.lookback_days is not None else DEFAULT_LOOKBACK_DAYS)),
        "validation_ratio": float(
            getattr(request, "validation_ratio", None)
            if getattr(request, "validation_ratio", None) is not None
            else (template.validation_ratio if template and template.validation_ratio is not None else DEFAULT_VALIDATION_RATIO)
        ),
        "execution_profile": execution_profile,
        "commission_bps": execution_overrides["commission_bps"],
        "slippage_bps": execution_overrides["slippage_bps"],
        "max_position_ratio": execution_overrides["max_position_ratio"],
        "stop_loss_pct": execution_overrides["stop_loss_pct"],
        "cooldown_bars": execution_overrides["cooldown_bars"],
        "benchmark": execution_overrides["benchmark"],
        "left_side_policy": execution_overrides["left_side_policy"],
        "force_exit_loss_pct": execution_overrides["force_exit_loss_pct"],
        "position_sizing_kind": execution_overrides["position_sizing_kind"],
        "risk_per_trade_pct": execution_overrides["risk_per_trade_pct"],
        "jobs": int(getattr(request, "jobs", None) or (template.jobs if template else DEFAULT_TEMPLATE_JOBS)),
        "template_id": template.id if template else None,
        "template_snapshot": _template_snapshot(template) if template else None,
        "parameter_space": parameter_space,
        "task_run_key": str(getattr(request, "task_run_key", None) or "").strip(),
        "task_run_item_id": int(getattr(request, "task_run_item_id", None) or 0),
    }
    if merged["jobs"] <= 0:
        raise ValueError("jobs 必须是正整数。")
    if is_intraday_interval(interval):
        merged["validation_start"] = ""
        merged["validation_end"] = ""
        merged["lookback_days"] = DEFAULT_LOOKBACK_DAYS
    return merged
