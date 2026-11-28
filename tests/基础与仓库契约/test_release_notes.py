import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.generate_release_notes import (
    ChangedFile,
    Commit,
    DiffStats,
    build_release_notes,
    classify_commit,
    display_ref,
    domain_for_path,
    load_manual_release_notes,
    manual_release_notes_path,
    representative_subjects,
    summarize_domain,
    summarize_commit_themes,
)


class ReleaseNotesGeneratorTests(unittest.TestCase):
    """确认发布说明生成器基于变更域和语义分类，而不是简单输出 git log。"""

    def test_domain_for_path_classifies_release_and_frontend_files(self) -> None:
        self.assertEqual(domain_for_path(".github/workflows/release.yml"), "发布与自动化")
        self.assertEqual(domain_for_path("frontend/src/components/platform-status-view.tsx"), "前端体验")
        self.assertEqual(domain_for_path("strategy_studio/domains/platform_ops/runtime.py"), "API 与平台服务")
        self.assertEqual(domain_for_path("strategy_studio/core/logging.py"), "API 与平台服务")
        self.assertEqual(domain_for_path("strategy_studio/persistence/models.py"), "数据与持久化")
        self.assertEqual(domain_for_path("strategy_studio/domains/backtests/service.py"), "策略与回测")
        self.assertEqual(domain_for_path("strategy_studio/core/workflow.py"), "策略与回测")
        self.assertEqual(domain_for_path("strategy_studio/domains/market_data/service.py"), "行情与宏观数据")
        self.assertEqual(domain_for_path("strategy_studio/core/proxy.py"), "行情与宏观数据")
        self.assertEqual(domain_for_path("tests/test_repo_contracts.py"), "测试")

    def test_classify_commit_detects_feature_fix_and_breaking_keywords(self) -> None:
        self.assertEqual(classify_commit(Commit("a" * 40, "新增自动发布", "")), "feature")
        self.assertEqual(classify_commit(Commit("b" * 40, "修复 CI 告警", "")), "fix")
        self.assertEqual(classify_commit(Commit("c" * 40, "BREAKING: 调整配置", "")), "breaking")
        self.assertEqual(classify_commit(Commit("e" * 40, "修复迁移 0009", "")), "breaking")
        self.assertEqual(classify_commit(Commit("f" * 40, "运行维护页指标对齐", "展示迁移版本")), "change")
        self.assertEqual(classify_commit(Commit("d" * 40, "更新文档", "")), "change")

    def test_summarize_domain_uses_diff_stats_and_symbols(self) -> None:
        summary = summarize_domain(
            "API 与平台服务",
            [ChangedFile(status="M", path="strategy_studio/web/app.py")],
            {"strategy_studio/web/app.py": DiffStats(added=12, removed=3, files=1)},
            {"strategy_studio/web/app.py": ["GET /health", "create_app"]},
        )
        self.assertIn("+12/-3", summary)
        self.assertIn("GET /health", summary)
        self.assertIn("strategy_studio/web/app.py", summary)

    def test_display_ref_uses_human_label_for_initial_baseline(self) -> None:
        self.assertEqual(display_ref("a" * 40, initial_baseline=True), "仓库初始基线")
        self.assertEqual(display_ref("b" * 40), "bbbbbbbbbbbb")
        self.assertEqual(display_ref("refs/tags/v0.2.0"), "v0.2.0")

    def test_commit_theme_summary_is_not_a_raw_git_log_dump(self) -> None:
        commits = [
            Commit("a" * 40, "新增自动发布", ""),
            Commit("b" * 40, "支持 Linux 发布包", ""),
            Commit("c" * 40, "修复 CI 告警", ""),
        ]
        self.assertEqual(representative_subjects(commits, "feature"), ["新增自动发布", "支持 Linux 发布包"])
        summary = summarize_commit_themes(commits, "feature", "功能")
        self.assertIn("识别到 2 个功能语义提交", summary)
        self.assertNotIn("aaaaaaaa", summary)

    def test_git_log_record_with_empty_body_keeps_field_separator(self) -> None:
        raw = f"{'a' * 40}\x1f发布 0.2.1 自动发布优化版\x1f\x1e\n"
        item = raw.split("\x1e")[0].strip("\r\n")
        self.assertEqual(item.split("\x1f", 2), ["a" * 40, "发布 0.2.1 自动发布优化版", ""])

    def test_manual_release_notes_override_generated_body(self) -> None:
        with TemporaryDirectory() as temp_dir:
            notes_dir = Path(temp_dir)
            path = manual_release_notes_path("refs/tags/v9.9.9", notes_dir)
            path.write_text("# Strategy Studio v9.9.9\n\n- 人工简洁版\n", encoding="utf-8")

            notes = load_manual_release_notes("v9.9.9", notes_dir)

        self.assertEqual(notes, "# Strategy Studio v9.9.9\n\n- 人工简洁版\n")

    def test_empty_manual_release_notes_falls_back_to_generated_body(self) -> None:
        with TemporaryDirectory() as temp_dir:
            notes_dir = Path(temp_dir)
            manual_release_notes_path("v9.9.9", notes_dir).write_text(" \n", encoding="utf-8")

            notes = load_manual_release_notes("v9.9.9", notes_dir)

        self.assertEqual(notes, "")

    def test_build_release_notes_keeps_persistence_changes_out_of_other_bucket(self) -> None:
        commits = [Commit("a" * 40, "重构 persistence 分层", "补齐 release note 域分类")]
        changed_files = [
            ChangedFile(status="M", path="strategy_studio/persistence/models.py"),
            ChangedFile(status="M", path="strategy_studio/domains/backtests/service.py"),
            ChangedFile(status="M", path="strategy_studio/domains/market_data/service.py"),
            ChangedFile(status="M", path="strategy_studio/core/logging.py"),
        ]
        stats = {
            item.path: DiffStats(added=5, removed=1, files=1)
            for item in changed_files
        }

        with (
            patch("tools.generate_release_notes.parse_commits", return_value=commits),
            patch("tools.generate_release_notes.parse_changed_files", return_value=changed_files),
            patch("tools.generate_release_notes.parse_numstat", return_value=stats),
            patch("tools.generate_release_notes.extract_changed_symbols", return_value={}),
            patch("tools.generate_release_notes.is_initial_baseline", return_value=False),
        ):
            notes = build_release_notes("v0.2.2", "v0.2.1", "HEAD")

        self.assertIn("主要影响范围：数据与持久化, 策略与回测, 行情与宏观数据, API 与平台服务。", notes)
        self.assertIn("检测到数据库/迁移相关文件变化", notes)
        self.assertIn("数据与持久化：1 个文件", notes)
        self.assertNotIn("其他：", notes)


if __name__ == "__main__":
    unittest.main()
