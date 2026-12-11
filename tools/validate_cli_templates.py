from __future__ import annotations

"""校验仓库内所有 CLI 任务模板。"""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def is_cli_task_template(path: Path) -> bool:
    """判断 config 下的 YAML 是否是可用 --config 校验的任务模板。"""

    return path.suffix.lower() in {".yaml", ".yml"} and not path.name.startswith("strategy-studio")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 config/ 下所有 CLI 任务 YAML 模板。")
    parser.add_argument("templates", nargs="*", help="可选：指定要校验的模板路径")
    parser.add_argument(
        "--base-config",
        default=str(PROJECT_ROOT / "config" / "strategy-studio.example.yaml"),
        help="公共运行时配置路径；默认使用 config/strategy-studio.example.yaml",
    )
    args = parser.parse_args(argv)

    templates = [Path(item) for item in args.templates]
    if not templates:
        templates = sorted(
            path
            for path in (PROJECT_ROOT / "config").glob("*.yaml")
            if is_cli_task_template(path)
        )
        templates.extend(
            sorted(
                path
                for path in (PROJECT_ROOT / "config").glob("*.yml")
                if is_cli_task_template(path)
            )
        )
    if not templates:
        raise RuntimeError("未找到 CLI 模板。")

    sys.path.insert(0, str(PROJECT_ROOT))
    from strategy_studio_cli import main as cli_main

    base_config = Path(args.base_config)
    resolved_base_config = base_config if base_config.is_absolute() else (PROJECT_ROOT / base_config).resolve()

    for template in templates:
        resolved_template = template if template.is_absolute() else (PROJECT_ROOT / template).resolve()
        print(f"校验 CLI 模板：{resolved_template}")
        status = cli_main(
            [
                "--action",
                "validate",
                "--base-config",
                str(resolved_base_config),
                "--config",
                str(resolved_template),
            ]
        )
        if status != 0:
            return status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
