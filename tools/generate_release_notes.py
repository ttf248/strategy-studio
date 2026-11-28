from __future__ import annotations

"""Generate release notes from repository changes."""

import argparse
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


DOMAIN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("发布与自动化", (".github/", "tools/", "strategy-studio.spec", "requirements.txt", "pyproject.toml")),
    ("前端体验", ("frontend/src/", "frontend/public/", "frontend/package.json", "frontend/package-lock.json")),
    (
        "API 与平台服务",
        (
            "strategy_studio/api/",
            "strategy_studio/cli/",
            "strategy_studio/domains/platform_ops/",
            "strategy_studio/domains/dashboard/",
            "strategy_studio/domains/workbench/",
            "strategy_studio/domains/search/",
            "strategy_studio/core/logging.py",
        ),
    ),
    ("数据与持久化", ("strategy_studio/db/", "strategy_studio/repositories/", "strategy_studio/persistence/", "alembic/")),
    (
        "策略与回测",
        (
            "strategy_studio/strategy/",
            "strategy_studio/workflow.py",
            "strategy_studio/runtime/",
            "strategy_studio/domains/backtests/",
            "strategy_studio/domains/strategies/",
            "strategy_studio/core/strategy/",
            "strategy_studio/core/workflow.py",
            "strategy_studio/core/settings.py",
            "strategy_studio/core/config.py",
            "strategy_studio/core/__init__.py",
        ),
    ),
    (
        "行情与宏观数据",
        (
            "strategy_studio/data/",
            "strategy_studio/macro_data/",
            "strategy_studio/indicators/",
            "strategy_studio/domains/market_data/",
            "strategy_studio/domains/macro_data/",
            "strategy_studio/domains/indicators/",
            "strategy_studio/domains/signals/",
            "strategy_studio/domains/symbols/",
            "strategy_studio/core/proxy.py",
            "strategy_studio/core/symbols.py",
        ),
    ),
    ("文档", ("README.md", "doc/")),
    ("测试", ("tests/", "frontend/tests/")),
)

FEATURE_KEYWORDS = ("feat", "feature", "add", "新增", "支持", "增加", "接入", "实现")
FIX_KEYWORDS = ("fix", "bug", "修复", "告警", "warning", "失败", "异常", "错误", "兼容")
EXPLICIT_BREAKING_KEYWORDS = ("breaking", "破坏", "不兼容")
MIGRATION_SUBJECT_KEYWORDS = ("迁移", "降级")

PY_SYMBOL_PATTERN = re.compile(r"^\+\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\(")
PY_CLASS_PATTERN = re.compile(r"^\+\s*class\s+([A-Za-z_][A-Za-z0-9_]*)")
TS_EXPORT_PATTERN = re.compile(r"^\+\s*export\s+(?:function|const|type|interface)\s+([A-Za-z_][A-Za-z0-9_]*)")
FASTAPI_ROUTE_PATTERN = re.compile(r'^\+\s*@app\.(get|post|put|patch|delete)\("([^"]+)"')
LONG_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")

FUNCTIONAL_DOMAINS = ("前端体验", "API 与平台服务", "策略与回测", "行情与宏观数据")
DEFAULT_MANUAL_NOTES_DIR = Path("doc/release-notes")


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    body: str


@dataclass(frozen=True)
class ChangedFile:
    status: str
    path: str
    old_path: str | None = None


@dataclass
class DiffStats:
    added: int = 0
    removed: int = 0
    files: int = 0


def run_git(args: list[str], *, allow_failure: bool = False, strip_output: bool = True) -> str:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        check=not allow_failure,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0 and allow_failure:
        return ""
    return result.stdout.strip() if strip_output else result.stdout


def normalize_ref(ref: str) -> str:
    return ref.removeprefix("refs/tags/").strip()


def manual_release_notes_path(tag: str, notes_dir: Path = DEFAULT_MANUAL_NOTES_DIR) -> Path:
    return notes_dir / f"{normalize_ref(tag)}.md"


def load_manual_release_notes(tag: str, notes_dir: Path = DEFAULT_MANUAL_NOTES_DIR) -> str:
    path = manual_release_notes_path(tag, notes_dir)
    if not path.exists():
        return ""
    notes = path.read_text(encoding="utf-8").strip()
    if not notes:
        return ""
    return notes + "\n"


def resolve_previous_ref(tag: str) -> str:
    previous = run_git(["describe", "--tags", "--abbrev=0", f"{tag}^"], allow_failure=True)
    if previous:
        return previous
    return run_git(["rev-list", "--max-parents=0", "HEAD"]).splitlines()[0]


def is_initial_baseline(base_ref: str, target_ref: str) -> bool:
    roots = run_git(["rev-list", "--max-parents=0", target_ref], allow_failure=True).splitlines()
    return bool(roots and normalize_ref(base_ref) == roots[0])


def display_ref(ref: str, *, initial_baseline: bool = False) -> str:
    if initial_baseline:
        return "仓库初始基线"
    normalized = normalize_ref(ref)
    if LONG_SHA_PATTERN.fullmatch(normalized):
        return normalized[:12]
    return normalized


def parse_commits(base_ref: str, target_ref: str) -> list[Commit]:
    raw = run_git(
        ["log", "--format=%H%x1f%s%x1f%b%x1e", f"{base_ref}..{target_ref}"],
        allow_failure=True,
        strip_output=False,
    )
    commits: list[Commit] = []
    for item in raw.split("\x1e"):
        item = item.strip("\r\n")
        if not item:
            continue
        parts = item.split("\x1f", 2)
        if len(parts) < 3:
            continue
        commits.append(Commit(sha=parts[0], subject=parts[1].strip(), body=parts[2].strip()))
    return commits


def parse_changed_files(base_ref: str, target_ref: str) -> list[ChangedFile]:
    raw = run_git(["diff", "--name-status", f"{base_ref}..{target_ref}"], allow_failure=True)
    files: list[ChangedFile] = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0]
        if status.startswith("R") and len(parts) >= 3:
            files.append(ChangedFile(status=status, old_path=parts[1], path=parts[2]))
        else:
            files.append(ChangedFile(status=status, path=parts[-1]))
    return files


def parse_numstat(base_ref: str, target_ref: str) -> dict[str, DiffStats]:
    raw = run_git(["diff", "--numstat", f"{base_ref}..{target_ref}"], allow_failure=True)
    stats: dict[str, DiffStats] = {}
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_raw, removed_raw, path = parts[:3]
        added = 0 if added_raw == "-" else int(added_raw)
        removed = 0 if removed_raw == "-" else int(removed_raw)
        stats[path] = DiffStats(added=added, removed=removed, files=1)
    return stats


def domain_for_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    for domain, prefixes in DOMAIN_RULES:
        if any(normalized == prefix.rstrip("/") or normalized.startswith(prefix) for prefix in prefixes):
            return domain
    return "其他"


def classify_commit(commit: Commit) -> str:
    subject = commit.subject.lower()
    body = commit.body.lower()
    if any(keyword in f"{subject}\n{body}" for keyword in EXPLICIT_BREAKING_KEYWORDS):
        return "breaking"
    if any(keyword in subject for keyword in MIGRATION_SUBJECT_KEYWORDS):
        return "breaking"
    if any(keyword in f"{subject}\n{body}" for keyword in FIX_KEYWORDS):
        return "fix"
    if any(keyword in f"{subject}\n{body}" for keyword in FEATURE_KEYWORDS):
        return "feature"
    return "change"


def extract_changed_symbols(base_ref: str, target_ref: str) -> dict[str, list[str]]:
    raw = run_git(["diff", "--unified=0", f"{base_ref}..{target_ref}", "--", "strategy_studio", "frontend/src"], allow_failure=True)
    symbols: dict[str, list[str]] = defaultdict(list)
    current_file = ""
    for line in raw.splitlines():
        if line.startswith("+++ b/"):
            current_file = line.removeprefix("+++ b/")
            continue
        if not current_file:
            continue
        route = FASTAPI_ROUTE_PATTERN.match(line)
        if route:
            symbols[current_file].append(f"{route.group(1).upper()} {route.group(2)}")
            continue
        for pattern in (PY_SYMBOL_PATTERN, PY_CLASS_PATTERN, TS_EXPORT_PATTERN):
            match = pattern.match(line)
            if match:
                symbols[current_file].append(match.group(1))
                break
    return {path: values[:8] for path, values in symbols.items() if values}


def summarize_domain(domain: str, files: list[ChangedFile], stats_by_path: dict[str, DiffStats], symbols: dict[str, list[str]]) -> str:
    added = sum(stats_by_path.get(item.path, DiffStats()).added for item in files)
    removed = sum(stats_by_path.get(item.path, DiffStats()).removed for item in files)
    notable_symbols = []
    for item in files:
        notable_symbols.extend(symbols.get(item.path, []))
    symbol_suffix = ""
    if notable_symbols:
        symbol_suffix = f"；涉及 `{', '.join(notable_symbols[:5])}`"
    sample_paths = ", ".join(f"`{item.path}`" for item in files[:4])
    return f"{domain}：{len(files)} 个文件，+{added}/-{removed} 行，重点文件 {sample_paths}{symbol_suffix}。"


def representative_subjects(commits: list[Commit], kind: str, limit: int = 4) -> list[str]:
    selected = [commit.subject.rstrip("。") for commit in commits if classify_commit(commit) == kind]
    return selected[:limit]


def summarize_commit_themes(commits: list[Commit], kind: str, label: str) -> str:
    selected = representative_subjects(commits, kind)
    count = sum(1 for commit in commits if classify_commit(commit) == kind)
    if not selected:
        return ""
    suffix = "、".join(selected)
    if count > len(selected):
        suffix += f" 等 {count} 个主题"
    return f"识别到 {count} 个{label}语义提交，代表主题：{suffix}。"


def summarize_domains(
    domain_names: list[str] | tuple[str, ...],
    domain_files: dict[str, list[ChangedFile]],
    stats_by_path: dict[str, DiffStats],
    symbols: dict[str, list[str]],
    *,
    limit: int = 4,
) -> list[str]:
    lines: list[str] = []
    for domain in domain_names:
        if domain not in domain_files:
            continue
        lines.append(summarize_domain(domain, domain_files[domain], stats_by_path, symbols))
        if len(lines) >= limit:
            break
    return lines


def build_release_notes(tag: str, base_ref: str, target_ref: str) -> str:
    commits = parse_commits(base_ref, target_ref)
    changed_files = parse_changed_files(base_ref, target_ref)
    stats_by_path = parse_numstat(base_ref, target_ref)
    symbols = extract_changed_symbols(base_ref, target_ref)

    domain_files: dict[str, list[ChangedFile]] = defaultdict(list)
    for item in changed_files:
        domain_files[domain_for_path(item.path)].append(item)

    domain_counter = Counter({domain: len(files) for domain, files in domain_files.items()})
    top_domains = [domain for domain, _ in domain_counter.most_common(4)]
    total_added = sum(item.added for item in stats_by_path.values())
    total_removed = sum(item.removed for item in stats_by_path.values())
    classifications = Counter(classify_commit(commit) for commit in commits)
    initial_baseline = is_initial_baseline(base_ref, target_ref)
    base_label = display_ref(base_ref, initial_baseline=initial_baseline)
    target_label = display_ref(target_ref)

    lines = [
        f"# Strategy Studio {tag}",
        "",
        "## 发布摘要",
        "",
        (
            f"- 本次发布比较 `{base_label}` 到 `{target_label}`，包含 {len(commits)} 个提交、"
            f"{len(changed_files)} 个文件变更、+{total_added}/-{total_removed} 行。"
        ),
        f"- 主要影响范围：{', '.join(top_domains) if top_domains else '无文件变更'}。",
        (
            "- 分类统计："
            f"功能 {classifications.get('feature', 0)}、修复 {classifications.get('fix', 0)}、"
            f"兼容/破坏性 {classifications.get('breaking', 0)}、其他 {classifications.get('change', 0)}。"
        ),
        "",
        "## 功能变动",
        "",
    ]

    feature_domains = summarize_domains(FUNCTIONAL_DOMAINS, domain_files, stats_by_path, symbols)
    feature_theme = summarize_commit_themes(commits, "feature", "功能")
    if feature_domains:
        lines.extend(f"- {item}" for item in feature_domains)
        if feature_theme:
            lines.append(f"- {feature_theme}")
    elif feature_theme:
        lines.append(f"- {feature_theme}")
    else:
        lines.append("- 本次没有检测到显式功能新增，主要是维护性变更。")

    lines.extend(["", "## 缺陷修复", ""])
    fix_theme = summarize_commit_themes(commits, "fix", "修复")
    if fix_theme:
        lines.append(f"- {fix_theme}")
        if "测试" in domain_files:
            lines.append("- 测试文件同步变化，说明修复主题已有回归覆盖或行为校验调整。")
    elif "测试" in domain_files:
        lines.append("- 未检测到显式修复提交；测试文件有变更，说明回归覆盖或行为校验发生调整。")
    else:
        lines.append("- 未检测到显式缺陷修复。")

    lines.extend(["", "## 部署与自动化", ""])
    if "发布与自动化" in domain_files:
        lines.append(f"- {summarize_domain('发布与自动化', domain_files['发布与自动化'], stats_by_path, symbols)}")
    else:
        lines.append("- 发布与 CI/CD 文件没有变化。")

    lines.extend(["", "## 文档与测试", ""])
    doc_test_domains = [domain for domain in ("文档", "测试") if domain in domain_files]
    if doc_test_domains:
        lines.extend(f"- {summarize_domain(domain, domain_files[domain], stats_by_path, symbols)}" for domain in doc_test_domains)
    else:
        lines.append("- 文档和测试文件没有变化。")

    lines.extend(["", "## 兼容性与迁移提示", ""])
    breaking_theme = summarize_commit_themes(commits, "breaking", "兼容/迁移")
    if breaking_theme:
        lines.append(f"- {breaking_theme}")
    if "数据与持久化" in domain_files:
        lines.append("- 检测到数据库/迁移相关文件变化，升级前请备份 PostgreSQL，并先在测试库执行迁移验证。")
    elif not breaking_theme and "发布与自动化" in domain_files:
        lines.append("- 检测到发布或依赖文件变化，建议先在目标平台下载新 artifact 做一次启动验证。")
    elif not breaking_theme:
        lines.append("- 未检测到破坏性变更关键词；常规升级即可。")

    lines.extend(["", "## 变更域明细", ""])
    if domain_files:
        for domain, files in sorted(domain_files.items()):
            lines.append(f"- {summarize_domain(domain, files, stats_by_path, symbols)}")
    else:
        lines.append("- 无文件变更。")

    lines.extend(["", "## 分析口径", ""])
    lines.append("- 生成脚本综合分析 Git diff 的文件域、行数、变更符号/API 路由、测试/文档覆盖和提交语义。")
    lines.append("- 提交标题仅用于辅助分类，发布说明不是简单的 `git log` 摘录。")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Strategy Studio release notes.")
    parser.add_argument("--tag", default="", help="Release tag, defaults to GITHUB_REF_NAME.")
    parser.add_argument("--base", default="", help="Base ref, defaults to previous tag.")
    parser.add_argument("--target", default="HEAD", help="Target ref, defaults to HEAD.")
    parser.add_argument("--output", default="dist/release-notes.md", help="Output markdown path.")
    parser.add_argument(
        "--manual-dir",
        default=str(DEFAULT_MANUAL_NOTES_DIR),
        help="Directory containing curated release notes named by tag.",
    )
    args = parser.parse_args()

    tag = normalize_ref(args.tag or run_git(["rev-parse", "--abbrev-ref", "HEAD"], allow_failure=True) or args.target)
    target_ref = normalize_ref(args.target)
    base_ref = args.base or resolve_previous_ref(target_ref if target_ref != "HEAD" else tag)
    notes = load_manual_release_notes(tag, Path(args.manual_dir))
    source = "manual"
    if not notes:
        notes = build_release_notes(tag=tag, base_ref=base_ref, target_ref=target_ref)
        source = "generated"

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(notes, encoding="utf-8")
    print(f"release notes {source}: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
