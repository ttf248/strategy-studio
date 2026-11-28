import json
import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
MARKDOWN_LINK_PATTERN = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


class RepoContractTests(unittest.TestCase):
    """覆盖 Markdown 链接和仓库入口这些仓库级契约。"""

    def test_document_links_resolve_to_existing_files(self) -> None:
        markdown_files = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "data" / "README.md",
            REPO_ROOT / "frontend" / "README.md",
            REPO_ROOT / "reports" / "README.md",
            REPO_ROOT / "doc" / "00-文档导航.md",
            REPO_ROOT / "doc" / "01-CLI使用与编排.md",
            REPO_ROOT / "doc" / "02-部署·运维·开发.md",
            REPO_ROOT / "doc" / "03-策略、回测与报告.md",
            REPO_ROOT / "doc" / "04-指标与信号.md",
            REPO_ROOT / "doc" / "05-后端启动参数与配置清单.md",
            REPO_ROOT / "doc" / "06-行情数据表关联.md",
        ]

        for markdown_file in markdown_files:
            content = markdown_file.read_text(encoding="utf-8")
            for target in MARKDOWN_LINK_PATTERN.findall(content):
                if target.startswith(("http://", "https://", "#")):
                    continue
                relative_target = target.split("#", maxsplit=1)[0]
                resolved = (markdown_file.parent / relative_target).resolve()
                self.assertTrue(
                    resolved.exists(),
                    msg=f"{markdown_file.relative_to(REPO_ROOT)} -> {target} 不存在",
                )

    def test_readme_has_repository_entrypoints(self) -> None:
        content = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        required_links = [
            "doc/00-文档导航.md",
            "doc/01-CLI使用与编排.md",
            "doc/02-部署·运维·开发.md",
            "doc/03-策略、回测与报告.md",
            "doc/04-指标与信号.md",
            "doc/05-后端启动参数与配置清单.md",
            "frontend/README.md",
            "data/README.md",
            "reports/README.md",
        ]
        for link in required_links:
            self.assertIn(link, content)
        self.assertLess(content.index("## Quick Start"), content.index("## 详细文档"))
        self.assertLess(content.index("tools/validate_cli_templates.py"), content.index("## Run Your First Task"))
        self.assertIn("build.bat", content)
        self.assertIn("start.bat", content)
        self.assertIn("run_cli_market_signal_pipeline.bat", content)
        self.assertIn("doc/05-后端启动参数与配置清单.md", content)

    def test_doc_navigation_starts_with_task_entrypoints(self) -> None:
        content = (REPO_ROOT / "doc" / "00-文档导航.md").read_text(encoding="utf-8")
        self.assertIn("## 我要跑任务", content)
        self.assertIn("## 我要配置环境", content)
        self.assertLess(content.index("## 我要跑任务"), content.index("## 我要配置环境"))
        self.assertIn("README", content)

    def test_legacy_topic_documents_are_removed(self) -> None:
        legacy_docs = [
            REPO_ROOT / "doc" / "report_reading_guide.md",
            REPO_ROOT / "doc" / "glossary.md",
            REPO_ROOT / "doc" / "grid_parameter_search.md",
            REPO_ROOT / "doc" / "minute_grid_research.md",
            REPO_ROOT / "doc" / "index_grid_research.md",
            REPO_ROOT / "doc" / "xiaomi_strategy_research.md",
            REPO_ROOT / "doc" / "development_guide.md",
        ]
        for legacy_doc in legacy_docs:
            self.assertFalse(legacy_doc.exists(), msg=f"{legacy_doc.relative_to(REPO_ROOT)} 应已被新文档体系替代")

    def test_iteration_notes_are_not_long_term_documents(self) -> None:
        iteration_docs = sorted((REPO_ROOT / "doc").glob("iter-*.md"))
        self.assertEqual(iteration_docs, [], msg="doc/iter-*.md 属于临时验收记录，不应保留在长期文档目录")

    def test_legacy_env_template_files_are_removed(self) -> None:
        legacy_env_files = [
            REPO_ROOT / ".env.example",
            REPO_ROOT / ".env",
            REPO_ROOT / "frontend" / ".env.local",
        ]
        for env_file in legacy_env_files:
            self.assertFalse(env_file.exists(), msg=f"{env_file.relative_to(REPO_ROOT)} 已迁移到 YAML/运行时 JSON，不应保留")

    def test_vscode_launch_contains_platform_entries(self) -> None:
        launch_payload = json.loads((REPO_ROOT / ".vscode" / "launch.json").read_text(encoding="utf-8"))
        configurations = launch_payload.get("configurations", [])
        config_names = {config["name"] for config in configurations}
        required_names = {
            "CLI 任务：复权信号研究回测",
            "CLI 任务：校验",
            "Server 后端",
            "Server 后端调试",
            "前端 Dev Server（按需）",
        }
        self.assertTrue(required_names.issubset(config_names), msg=f"缺少 launch 配置: {required_names - config_names}")
        python_configs = [
            config
            for config in configurations
            if config["type"] == "debugpy" and config["name"] in required_names
        ]
        self.assertGreaterEqual(len(python_configs), 4)
        for config in python_configs:
            self.assertIn(config["program"], {"${workspaceFolder}/strategy_studio_cli.py", "${workspaceFolder}/strategy_studio_server.py"})
            self.assertEqual(config["cwd"], "${workspaceFolder}")
            if config["name"] != "Server 后端":
                self.assertEqual(config["console"], "integratedTerminal")
            self.assertNotIn("envFile", config)
            self.assertEqual(config["args"][0], "--config")
        frontend_config = next(config for config in configurations if config["name"] == "前端 Dev Server（按需）")
        self.assertEqual(frontend_config["type"], "node-terminal")
        self.assertEqual(frontend_config["cwd"], "${workspaceFolder}/frontend")
        self.assertIn("npx next dev --hostname 127.0.0.1 --port 3000", frontend_config["command"])

        backend_config = next(config for config in configurations if config["name"] == "Server 后端")
        self.assertEqual(backend_config["type"], "debugpy")
        self.assertTrue(backend_config["noDebug"])
        self.assertEqual(backend_config["program"], "${workspaceFolder}/strategy_studio_server.py")
        self.assertEqual(backend_config["cwd"], "${workspaceFolder}")
        self.assertEqual(backend_config["console"], "internalConsole")
        self.assertTrue(backend_config["redirectOutput"])
        self.assertEqual(backend_config["internalConsoleOptions"], "openOnSessionStart")
        self.assertEqual(backend_config["args"], ["--config", "config/strategy-studio.local.yaml"])
        self.assertEqual(backend_config["subProcess"], False)

        debug_backend_config = next(config for config in configurations if config["name"] == "Server 后端调试")
        self.assertEqual(debug_backend_config["type"], "debugpy")
        self.assertEqual(debug_backend_config["args"], ["--config", "config/strategy-studio.local.yaml"])
        self.assertEqual(debug_backend_config["subProcess"], False)

        development = next(config for config in configurations if config["name"] == "开发：一键启动前后端")
        self.assertEqual(development["program"], "${workspaceFolder}/tools/start_development.py")
        self.assertEqual(development["console"], "integratedTerminal")
        self.assertEqual(development["args"], ["--config", "config/strategy-studio.local.yaml"])
        self.assertNotIn("python", development)

    def test_frontend_dev_server_all_interfaces_contract(self) -> None:
        launch_payload = json.loads((REPO_ROOT / ".vscode" / "launch.json").read_text(encoding="utf-8"))
        frontend_config = next(
            config for config in launch_payload["configurations"] if config["name"] == "前端 Dev Server（按需）"
        )
        frontend_command = frontend_config["command"]
        self.assertIn("npx next dev --hostname 127.0.0.1 --port 3000", frontend_command)

        next_config = (REPO_ROOT / "frontend" / "next.config.ts").read_text(encoding="utf-8")
        self.assertIn('allowedDevOrigins: ["127.0.0.1", "localhost"', next_config)
        self.assertNotIn("async rewrites()", next_config)

        runtime_proxy = (REPO_ROOT / "frontend" / "src" / "lib" / "runtime-api-proxy.ts").read_text(encoding="utf-8")
        self.assertIn("strategy-studio-frontend-runtime.json", runtime_proxy)
        self.assertIn("resolveBackendOrigin", runtime_proxy)

        api_proxy_route = REPO_ROOT / "frontend" / "src" / "app" / "api" / "[...path]" / "route.ts"
        health_proxy_route = REPO_ROOT / "frontend" / "src" / "app" / "health" / "route.ts"
        self.assertTrue(api_proxy_route.exists(), msg="前端缺少 /api 运行期代理路由")
        self.assertTrue(health_proxy_route.exists(), msg="前端缺少 /health 运行期代理路由")

        runtime_doc = (REPO_ROOT / "doc" / "05-后端启动参数与配置清单.md").read_text(encoding="utf-8")
        self.assertIn("start.bat", runtime_doc)
        self.assertIn("strategy-studio-frontend-runtime.json", runtime_doc)

    def test_vscode_settings_exclude_generated_runtime_trees(self) -> None:
        settings_payload = json.loads((REPO_ROOT / ".vscode" / "settings.json").read_text(encoding="utf-8"))
        watcher_exclude = settings_payload.get("files.watcherExclude", {})
        search_exclude = settings_payload.get("search.exclude", {})
        required_patterns = {
            "**/.venv/**",
            "**/frontend/.next/**",
            "**/frontend/node_modules/**",
            "**/outputs/**",
            "**/reports/**",
            "**/strategy_studio/logs/**",
            "**/data/**",
            "**/dist/**",
        }
        for pattern in required_patterns:
            self.assertTrue(watcher_exclude.get(pattern), msg=f"VS Code 文件监听应排除 {pattern}")
            self.assertTrue(search_exclude.get(pattern), msg=f"VS Code 搜索应排除 {pattern}")
        self.assertFalse(settings_payload.get("typescript.tsserver.experimental.enableProjectDiagnostics", True))

    def test_root_windows_scripts_use_local_runtime(self) -> None:
        build_path = REPO_ROOT / "build.bat"
        start_path = REPO_ROOT / "start.bat"
        cli_path = REPO_ROOT / "run_cli_market_signal_pipeline.bat"
        for script_path in (build_path, start_path, cli_path):
            self.assertTrue(script_path.exists(), msg=f"{script_path.relative_to(REPO_ROOT)} 不存在")
        self.assertFalse((REPO_ROOT / "scripts").exists(), msg="旧的 scripts 目录应已删除")

        build_script = build_path.read_text(encoding="utf-8")
        start_script = start_path.read_text(encoding="utf-8")
        self.assertIn("pyvenv.cfg", build_script)
        self.assertIn("if defined PYTHON_EXE goto :python_selected", build_script)
        self.assertIn("pip install -r", build_script)
        self.assertIn("compileall", build_script)
        self.assertIn("npm.cmd ci", build_script)
        self.assertIn("npm.cmd run build", build_script)
        self.assertIn('"--ci"', build_script)
        self.assertIn("tools\\build_windows_portable.py", build_script)
        self.assertIn("tools\\verify_windows_portable.py", build_script)
        self.assertIn("tools\\start_development.py", start_script)
        self.assertIn('if defined PYTHON_EXE goto :python_selected', start_script)
        self.assertIn('pyvenv.cfg', start_script)
        self.assertNotIn(".venv", start_script)
        self.assertNotIn('start "Strategy Studio', start_script)
        self.assertIn('exit /b %EXIT_CODE%', start_script)
        for legacy_script in ("scripts\\build.ps1", "scripts\\backend.ps1", "scripts\\frontend.ps1", "scripts\\cli.ps1"):
            self.assertNotIn(legacy_script, build_script + start_script)

    def test_ci_checks_backend_and_frontend(self) -> None:
        content = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("actions/checkout@v5", content)
        self.assertIn("actions/setup-python@v6", content)
        self.assertIn("actions/setup-node@v5", content)
        self.assertIn("FORCE_JAVASCRIPT_ACTIONS_TO_NODE24", content)
        self.assertNotIn("docker build", content)
        self.assertNotIn("Dockerfile", content)
        self.assertNotIn("ghcr.io", content)
        self.assertIn("Validate CLI templates", content)
        self.assertIn("python tools/validate_cli_templates.py", content)
        self.assertNotIn("scripts/build_release.sh", content)

    def test_release_workflow_generates_analyzed_release_notes(self) -> None:
        content = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", content)
        self.assertIn("tools/generate_release_notes.py", content)
        self.assertIn("gh release create", content)
        self.assertIn("gh run download", content)
        self.assertIn("GH_REPO", content)
        self.assertIn("Validate release tag", content)
        self.assertIn("vMAJOR.MINOR.PATCH", content)
        self.assertIn("pyproject.toml", content)
        self.assertIn("strategy-studio-windows-x64.zip", content)
        self.assertNotIn("actions/download-artifact@", content)
        self.assertIn("FORCE_JAVASCRIPT_ACTIONS_TO_NODE24", content)

    def test_daily_build_workflow_uses_date_version_and_updates_same_day_release(self) -> None:
        content = (REPO_ROOT / ".github" / "workflows" / "daily-build.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", content)
        self.assertIn("build_date=\"$(TZ=Asia/Shanghai date +%Y%m%d)\"", content)
        self.assertIn("daily-$build_date", content)
        self.assertIn("git tag -f \"$DAILY_TAG\" \"$GITHUB_SHA\"", content)
        self.assertIn("git push origin \"refs/tags/$DAILY_TAG\" --force", content)
        self.assertIn("gh release edit \"$DAILY_TAG\"", content)
        self.assertIn("gh release upload \"$DAILY_TAG\" \"${assets[@]}\" --clobber", content)
        self.assertIn("daily-build-manifest.json", content)
        self.assertIn("tools/generate_release_notes.py", content)
        self.assertIn("strategy-studio-windows-x64.zip", content)

    def test_manual_deployment_replaces_docker_compose(self) -> None:
        self.assertFalse((REPO_ROOT / "compose.yaml").exists())
        self.assertFalse((REPO_ROOT / ".dockerignore").exists())
        self.assertFalse((REPO_ROOT / "docker").exists())

        deploy_config = (REPO_ROOT / "deploy" / "config" / "strategy-studio.example.yaml").read_text(encoding="utf-8")
        self.assertIn("database:", deploy_config)
        self.assertIn("feishu:", deploy_config)
        self.assertIn("scheduler:", deploy_config)
        self.assertIn("postgresql+psycopg://", deploy_config)
        self.assertIn("principal_key: manual", deploy_config)
        self.assertNotIn("/app/", deploy_config)

        schedule_example = (REPO_ROOT / "deploy" / "config" / "schedules.example.yaml").read_text(encoding="utf-8")
        self.assertIn("timezone: Asia/Shanghai", schedule_example)
        self.assertIn("cli-market-signal-pipeline.example.yaml", schedule_example)
        self.assertNotIn("/app/", schedule_example)

        deploy_doc = (REPO_ROOT / "doc" / "02-部署·运维·开发.md").read_text(encoding="utf-8")
        self.assertIn("服务器手工部署", deploy_doc)
        self.assertIn("python strategy_studio_server.py --config deploy/config/strategy-studio.yaml", deploy_doc)
        self.assertIn("python strategy_studio_cli.py --action schedule", deploy_doc)
        self.assertNotIn("docker compose", deploy_doc)

    def test_vscode_settings_keep_no_profile_terminal(self) -> None:
        settings_payload = json.loads((REPO_ROOT / ".vscode" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings_payload["terminal.integrated.defaultProfile.windows"], "PowerShell -NoProfile")
        self.assertEqual(
            settings_payload["terminal.integrated.automationProfile.windows"]["source"],
            "PowerShell",
        )
        self.assertEqual(
            settings_payload["terminal.integrated.automationProfile.windows"]["args"],
            ["-NoProfile"],
        )

    def test_signals_page_avoids_startup_request_fanout(self) -> None:
        """信号页首屏不能触发重聚合轮询和 200+ profile 请求风暴。"""

        content = "\n".join((REPO_ROOT / "frontend" / "src" / "components" / name).read_text(encoding="utf-8") for name in ("signals-preview-view.tsx", "signals/use-signal-workspace.tsx"))
        self.assertIn("/api/signals/segments/search", content)
        self.assertNotIn("/api/market-data/instruments/profiles/batch", content)
        self.assertNotIn("{ refreshInterval: 60000 }", content)
        self.assertNotIn("for (const item of items) {\n        void ensureInstrumentProfile", content)

    def test_reports_readme_describes_database_first_boundary(self) -> None:
        content = (REPO_ROOT / "reports" / "README.md").read_text(encoding="utf-8")
        self.assertIn("数据库中的结构化记录", content)
        self.assertIn("历史 Markdown 报告不应再随仓库提交", content)

    def test_repository_does_not_ship_plaintext_sample_password(self) -> None:
        forbidden = ":" + "tian" + "@"
        scanned_files = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "config" / "strategy-studio.example.yaml",
            REPO_ROOT / ".vscode" / "launch.json",
            REPO_ROOT / "doc" / "02-部署·运维·开发.md",
            REPO_ROOT / "strategy_studio" / "persistence" / "settings.py",
        ]
        for path in scanned_files:
            self.assertNotIn(forbidden, path.read_text(encoding="utf-8"), msg=f"{path.relative_to(REPO_ROOT)} 不应包含示例明文口令")


if __name__ == "__main__":
    unittest.main()
