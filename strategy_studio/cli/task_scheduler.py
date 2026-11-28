from __future__ import annotations

"""CLI YAML 固定时刻调度器。"""

import argparse
import time
from dataclasses import dataclass
from datetime import datetime, time as day_time
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from loguru import logger

from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.notifications.feishu import FeishuNotifier


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WEEKDAY_ALIASES = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


@dataclass(frozen=True, slots=True)
class ScheduleDefaults:
    max_processes: int | None = None
    poll_interval: float = 1.0
    notify_feishu: bool = True


@dataclass(frozen=True, slots=True)
class ScheduledCliTask:
    name: str
    config: Path
    times: tuple[day_time, ...]
    enabled: bool = True
    weekdays: tuple[int, ...] | None = None
    max_processes: int | None = None
    poll_interval: float | None = None
    notify_feishu: bool | None = None


@dataclass(frozen=True, slots=True)
class CliSchedulePlan:
    source_path: Path
    version: int
    timezone: str
    defaults: ScheduleDefaults
    schedules: tuple[ScheduledCliTask, ...]

    @property
    def zoneinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def handle_task_schedule(args: argparse.Namespace) -> int:
    scheduler_config = get_runtime_config().scheduler
    config_path = getattr(args, "config", None) or scheduler_config.config
    if not config_path:
        raise ValueError("必须通过 YAML scheduler.config 指定调度配置。")
    poll_seconds = _resolve_poll_seconds(getattr(args, "poll_seconds", None))
    plan = load_cli_schedule_plan(config_path)
    return run_schedule_loop(
        plan,
        poll_seconds=poll_seconds,
        once=bool(getattr(args, "once", False)),
    )


def load_cli_schedule_plan(path: str | Path) -> CliSchedulePlan:
    source_path = _resolve_schedule_path(path)
    payload = _load_yaml_payload(source_path)
    if not isinstance(payload, dict):
        raise ValueError(f"调度配置顶层必须是对象：{source_path}")
    version = int(payload.get("version") or 1)
    if version != 1:
        raise ValueError(f"当前仅支持 schedule version=1，收到 {version}。")
    timezone = str(payload.get("timezone") or "Asia/Shanghai").strip() or "Asia/Shanghai"
    try:
        ZoneInfo(timezone)
    except Exception as exc:
        raise ValueError(f"timezone 无效：{timezone}") from exc
    defaults = _normalize_defaults(payload.get("defaults") or {})
    raw_schedules = payload.get("schedules")
    if not isinstance(raw_schedules, list) or not raw_schedules:
        raise ValueError("schedules 必须是非空数组。")
    schedules = tuple(
        _normalize_schedule(index + 1, item, source_dir=source_path.parent)
        for index, item in enumerate(raw_schedules)
    )
    return CliSchedulePlan(
        source_path=source_path,
        version=version,
        timezone=timezone,
        defaults=defaults,
        schedules=schedules,
    )


def run_schedule_loop(
    plan: CliSchedulePlan,
    *,
    poll_seconds: float,
    once: bool = False,
    now_fn: Callable[[ZoneInfo], datetime] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    notifier: FeishuNotifier | None = None,
) -> int:
    """运行固定时刻调度循环。

    ``once=True`` 只检查当前分钟，供测试和部署探针使用。
    """

    from strategy_studio.cli.task_commands import run_cli_task_config

    notifier = notifier or FeishuNotifier()
    triggered: set[tuple[str, str]] = set()
    zone = plan.zoneinfo
    now_fn = now_fn or (lambda tz: datetime.now(tz))
    logger.info("CLI 调度器启动: config={} schedules={} timezone={}", plan.source_path, len(plan.schedules), plan.timezone)
    print(f"CLI 调度器启动: {plan.source_path} timezone={plan.timezone} schedules={len(plan.schedules)}")
    exit_code = 0

    while True:
        now = now_fn(zone)
        _forget_old_trigger_keys(triggered, now)
        due_tasks = due_schedules(plan, now, triggered)
        for task, trigger_key in due_tasks:
            triggered.add(trigger_key)
            result = _run_one_schedule(task, plan, run_cli_task_config=run_cli_task_config, notifier=notifier)
            if int(result.get("exit_code") or 0) != 0:
                exit_code = 1
        if once:
            return exit_code
        sleep_fn(max(1.0, float(poll_seconds)))


def due_schedules(
    plan: CliSchedulePlan,
    now: datetime,
    triggered: set[tuple[str, str]],
) -> list[tuple[ScheduledCliTask, tuple[str, str]]]:
    current_time = now.time().replace(second=0, microsecond=0)
    current_key = now.strftime("%Y-%m-%d %H:%M")
    weekday = now.weekday()
    due: list[tuple[ScheduledCliTask, tuple[str, str]]] = []
    for task in plan.schedules:
        if not task.enabled:
            continue
        if task.weekdays is not None and weekday not in task.weekdays:
            continue
        if current_time not in task.times:
            continue
        trigger_key = (task.name, current_key)
        if trigger_key in triggered:
            continue
        due.append((task, trigger_key))
    return due


def _run_one_schedule(
    task: ScheduledCliTask,
    plan: CliSchedulePlan,
    *,
    run_cli_task_config,
    notifier: FeishuNotifier,
) -> dict[str, object]:
    started_at = datetime.now(plan.zoneinfo)
    max_processes = task.max_processes if task.max_processes is not None else plan.defaults.max_processes
    poll_interval = task.poll_interval if task.poll_interval is not None else plan.defaults.poll_interval
    notify_feishu = task.notify_feishu if task.notify_feishu is not None else plan.defaults.notify_feishu
    print(f"触发 CLI 定时任务: {task.name} config={task.config}")
    logger.info("触发 CLI 定时任务: name={} config={}", task.name, task.config)
    try:
        result = run_cli_task_config(
            str(task.config),
            max_processes=max_processes,
            poll_interval=poll_interval,
        )
        exit_code = 0
        error_message = ""
    except Exception as exc:
        logger.exception("CLI 定时任务失败: name={}", task.name)
        result = {"status": "failed", "error": str(exc)}
        exit_code = 1
        error_message = str(exc)
    finished_at = datetime.now(plan.zoneinfo)
    message = format_schedule_notification(
        task=task,
        result=result,
        started_at=started_at,
        finished_at=finished_at,
        error_message=error_message,
    )
    if notify_feishu:
        try:
            notifier.send_text(message)
        except Exception as exc:
            logger.error("飞书通知发送失败: task={} error={}", task.name, exc)
    return {**result, "exit_code": exit_code}


def format_schedule_notification(
    *,
    task: ScheduledCliTask,
    result: dict[str, object],
    started_at: datetime,
    finished_at: datetime,
    error_message: str = "",
) -> str:
    status = str(result.get("status") or ("failed" if error_message else "unknown"))
    summary = dict(result.get("summary") or {})
    run_summary = dict(summary.get("run_summary") or summary)
    total = run_summary.get("total_items", "-")
    completed = run_summary.get("completed_items", "-")
    failed = run_summary.get("failed_items", "-")
    elapsed_seconds = max(0.0, (finished_at - started_at).total_seconds())
    lines = [
        f"Strategy Studio 定时任务: {task.name}",
        f"状态: {status}",
        f"配置: {task.config}",
        f"run_key: {result.get('run_key') or '-'}",
        f"任务项: total={total} succeeded={completed} failed={failed}",
        f"开始: {started_at.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"结束: {finished_at.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"耗时: {elapsed_seconds:.1f}s",
    ]
    if error_message:
        lines.append(f"错误: {error_message[:500]}")
    return "\n".join(lines)


def _normalize_defaults(value: object) -> ScheduleDefaults:
    if not isinstance(value, dict):
        raise ValueError("defaults 必须是对象。")
    raw_max_processes = value.get("max_processes")
    if raw_max_processes in (None, ""):
        raw_max_processes = get_runtime_config().scheduler.max_processes
    return ScheduleDefaults(
        max_processes=_optional_int(raw_max_processes, field="defaults.max_processes"),
        poll_interval=_optional_float(value.get("poll_interval"), field="defaults.poll_interval", default=1.0),
        notify_feishu=_optional_bool(value.get("notify_feishu"), field="defaults.notify_feishu", default=True),
    )


def _normalize_schedule(index: int, value: object, *, source_dir: Path) -> ScheduledCliTask:
    if not isinstance(value, dict):
        raise ValueError(f"schedules[{index}] 必须是对象。")
    name = str(value.get("name") or f"schedule-{index}").strip() or f"schedule-{index}"
    config_value = str(value.get("config") or "").strip()
    if not config_value:
        raise ValueError(f"schedules[{index}].config 不能为空。")
    config_path = Path(config_value).expanduser()
    if not config_path.is_absolute():
        config_path = (source_dir / config_path).resolve()
    times = _normalize_times(value.get("times"), field=f"schedules[{index}].times")
    weekdays = _normalize_weekdays(value.get("weekdays"), field=f"schedules[{index}].weekdays")
    return ScheduledCliTask(
        name=name,
        config=config_path,
        times=times,
        enabled=_optional_bool(value.get("enabled"), field=f"schedules[{index}].enabled", default=True),
        weekdays=weekdays,
        max_processes=_optional_int(value.get("max_processes"), field=f"schedules[{index}].max_processes"),
        poll_interval=_optional_float(value.get("poll_interval"), field=f"schedules[{index}].poll_interval", default=None),
        notify_feishu=_optional_bool_or_none(value.get("notify_feishu"), field=f"schedules[{index}].notify_feishu"),
    )


def _normalize_times(value: object, *, field: str) -> tuple[day_time, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} 必须是非空数组，例如 ['09:10']。")
    parsed: list[day_time] = []
    for item in value:
        text = str(item or "").strip()
        try:
            hour_text, minute_text = text.split(":", 1)
            candidate = day_time(hour=int(hour_text), minute=int(minute_text))
        except Exception as exc:
            raise ValueError(f"{field} 包含无效时间 {text!r}，格式必须是 HH:MM。") from exc
        if candidate not in parsed:
            parsed.append(candidate)
    return tuple(sorted(parsed))


def _normalize_weekdays(value: object, *, field: str) -> tuple[int, ...] | None:
    if value in (None, ""):
        return None
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} 必须是非空数组，或省略表示每天。")
    parsed: list[int] = []
    for item in value:
        if isinstance(item, int):
            weekday = item
        else:
            weekday = WEEKDAY_ALIASES.get(str(item or "").strip().lower(), -1)
        if weekday < 0 or weekday > 6:
            raise ValueError(f"{field} 包含无效星期 {item!r}。")
        if weekday not in parsed:
            parsed.append(weekday)
    return tuple(sorted(parsed))


def _resolve_schedule_path(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()
    return candidate


def _load_yaml_payload(path: Path) -> object:
    if not path.exists():
        raise ValueError(f"调度配置文件不存在：{path}")
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ValueError("读取 YAML 调度配置需要安装 PyYAML。") from exc
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:  # type: ignore[attr-defined]
        raise ValueError(f"调度配置 YAML 解析失败：{path}，{exc}") from exc


def _forget_old_trigger_keys(triggered: set[tuple[str, str]], now: datetime) -> None:
    today = now.strftime("%Y-%m-%d")
    stale = {item for item in triggered if not item[1].startswith(today)}
    triggered.difference_update(stale)


def _resolve_poll_seconds(value: float | None) -> float:
    if value is not None:
        return max(1.0, float(value))
    return max(1.0, float(get_runtime_config().scheduler.poll_seconds))


def _optional_int(value: object, *, field: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是整数，收到 {value!r}。") from exc
    if parsed <= 0:
        raise ValueError(f"{field} 必须是正整数。")
    return parsed


def _optional_float(value: object, *, field: str, default: float | None) -> float | None:
    if value in (None, ""):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是数字，收到 {value!r}。") from exc
    if parsed <= 0:
        raise ValueError(f"{field} 必须大于 0。")
    return parsed


def _optional_bool(value: object, *, field: str, default: bool) -> bool:
    parsed = _optional_bool_or_none(value, field=field)
    return default if parsed is None else parsed


def _optional_bool_or_none(value: object, *, field: str) -> bool | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{field} 必须是布尔值，收到 {value!r}。")
