# Strategy Studio 项目协作规则

适用于仓库内所有 AI 协作、文档维护和代码变更。开发、验证和评审入口见 [贡献指南](CONTRIBUTING.md)。

## 变更与提交

- 每次 Git 提交采用中文标准格式。非琐碎改动使用多行信息，正文说明背景、关键改动、验证方式和影响范围。
- 每个提交只处理一个主题并只纳入相关文件。临时输出、缓存、日志和实验产物留在本地，正式输入或正式产物可纳入版本控制。
- 运行环境由外部工具或编辑器选择。代码和工作区配置不得硬编码本地虚拟环境绝对路径。当前工作区已有 `.venv`，VS Code 使用 Python 管理器选择解释器。
- 新增第三方库时同步 `requirements.txt`。重构只保留当前实现，移除旧兼容入口、参数、分支和文档。
- 长期文档放在 `doc/`，调试入口位于 `.vscode/launch.json`。影响默认样本、报告产物、报告阅读路径或 VS Code 一键入口时，同步 README、`doc/` 文档和 `.vscode/launch.json`。

## 测试和性能基线

- 每次改动后验证单元测试。改动 CLI 业务逻辑时新增对应单测和性能测试用例。只有执行性能优化时才运行性能测试作为对照。
- CLI 黑盒性能回归只使用 `config/cli-hstech-market-signal-perf-test.yaml`，固定恒生科技 30 只、跳过下载、强制阶段 2 派生重算。禁止增加其他 CLI 性能模板或另设小样本。
- 调整该样本、派生或运行时设置时，同步 [CLI 性能口径与结果](doc/cli-信号计算性能优化.md)。修改日常市场流水线样例的运行时设置时，评估并同步性能模板，保留性能基线专属设置。

## 发布

- 正式版本使用 `vMAJOR.MINOR.PATCH` annotated tag。标签去掉 `v` 后必须与 `pyproject.toml` 的 `[project].version` 一致。
- 发布准备提交至少包括版本号和 `doc/release-notes/vX.Y.Z.md`。说明用中文面向用户简述主要变化、升级提示和影响范围。发布说明入口、构建产物或规则变更时，同时更新 README 和相关测试。
- `tools/generate_release_notes.py` 优先采用人工说明，缺失或为空才生成长文。正式发布应有人工正文。临时使用自动正文时须明确说明。
- 私有 GitHub 每天北京时间 08:00 同步最新源码及待发布的正式标签。公开仓库的 `main` 仅保留最新快照提交，正式标签触发 Release。同步可手动运行，CI、Daily Build 和部署由人工执行。
- 修改项目版本号时，执行者在同一任务内完成正式构建与发布。按版本打附注标签并推送 `main` 和标签，核对公开仓库的自动 Release 状态、版本和实际附件。下载正式 Windows ZIP 到本地临时目录解压验收。只有用户明确要求时才发布为预发布。

打 tag 前执行发布说明测试、说明生成和全部 CLI 模板校验。将 `vX.Y.Z` 替换为目标标签。标签已创建后可用它替换 `--target HEAD`。

```powershell
python -m pytest tests/基础与仓库契约/test_release_notes.py
python tools/generate_release_notes.py --tag vX.Y.Z --target HEAD --output dist/release-notes-vX.Y.Z.md
python tools/validate_cli_templates.py
```

完成验证后，提交发版准备，执行 `git tag -a vX.Y.Z -m "发布 vX.Y.Z"`，确认远端无同名标签，推送 `main` 和标签。后续操作见 [维护者发布流程](doc/release-notes/README.md#维护者发布流程)。
