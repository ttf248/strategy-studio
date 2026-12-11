import subprocess
import tomllib
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


class OpenSourceReadinessTests(unittest.TestCase):
    """验证仓库是否保持发布所需的元信息和目录边界。"""

    def test_required_repository_files_exist(self) -> None:
        required_paths = [
            REPO_ROOT / ".editorconfig",
            REPO_ROOT / ".gitattributes",
            REPO_ROOT / ".github" / "workflows" / "ci.yml",
            REPO_ROOT / ".github" / "workflows" / "daily-build.yml",
            REPO_ROOT / ".github" / "workflows" / "release.yml",
            REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml",
            REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "feature_request.yml",
            REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml",
            REPO_ROOT / ".github" / "pull_request_template.md",
            REPO_ROOT / "deploy" / "config" / "strategy-studio.example.yaml",
            REPO_ROOT / "deploy" / "config" / "schedules.example.yaml",
            REPO_ROOT / "pyproject.toml",
            REPO_ROOT / "build.bat",
            REPO_ROOT / "start.bat",
            REPO_ROOT / "run_cli_market_signal_pipeline.bat",
            REPO_ROOT / "tools" / "backfill_unified_market_data_from_legacy.py",
            REPO_ROOT / "tools" / "compare_market_data_tables.py",
            REPO_ROOT / "tools" / "generate_release_notes.py",
            REPO_ROOT / "data" / "README.md",
            REPO_ROOT / "reports" / "README.md",
            REPO_ROOT / "doc" / "05-后端启动参数与配置清单.md",
        ]
        for path in required_paths:
            self.assertTrue(path.exists(), msg=f"{path.relative_to(REPO_ROOT)} 缺失")

    def test_docker_deployment_files_are_removed(self) -> None:
        removed_paths = [
            REPO_ROOT / "compose.yaml",
            REPO_ROOT / ".dockerignore",
            REPO_ROOT / "docker",
        ]
        for path in removed_paths:
            self.assertFalse(path.exists(), msg=f"{path.relative_to(REPO_ROOT)} 不应继续保留")

    def test_pyproject_contains_basic_metadata(self) -> None:
        payload = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        project = payload["project"]
        self.assertEqual(project["name"], "strategy-studio")
        self.assertEqual(project["requires-python"], ">=3.13")
        self.assertIn("dynamic", project)
        self.assertIn("dependencies", project["dynamic"])

    def test_release_build_does_not_depend_on_pyinstaller(self) -> None:
        requirements = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("pyinstaller==", requirements)
        self.assertNotIn("pyinstaller-hooks-contrib==", requirements)

    def test_runtime_outputs_are_not_tracked(self) -> None:
        tracked_files = subprocess.run(
            ["git", "ls-files"],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout.splitlines()
        disallowed_prefixes = [
            "data/",
            "reports/",
        ]
        allowed_exact = {
            "data/README.md",
            "reports/README.md",
        }
        for tracked_file in tracked_files:
            self.assertNotEqual(tracked_file, "task.md", msg="task.md 不应继续纳入版本控制")
            for prefix in disallowed_prefixes:
                if tracked_file.startswith(prefix) and tracked_file not in allowed_exact:
                    self.fail(f"{tracked_file} 属于运行产物，不应纳入版本控制")

    def test_repo_keeps_only_directory_scaffolding_under_data_and_reports(self) -> None:
        tracked_files = subprocess.run(
            ["git", "ls-files"],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout.splitlines()
        self.assertEqual(
            sorted([item for item in tracked_files if item.startswith("data/")]),
            [
                "data/README.md",
            ],
        )
        self.assertEqual(
            sorted([item for item in tracked_files if item.startswith("reports/")]),
            [
                "reports/README.md",
            ],
        )


if __name__ == "__main__":
    unittest.main()
