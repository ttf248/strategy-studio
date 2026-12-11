# 贡献指南

感谢关注并参与 Strategy Studio！欢迎提交可复现的 Bug 报告、计算口径修正、文档完善、测试用例与功能改进。

## 反馈问题与提出建议

提交 Issue 前请先检索已有记录，并使用仓库提供的模板（`.github/ISSUE_TEMPLATE/`）：

- **Bug 反馈**：说明使用场景、版本（或 Commit）、复现命令或页面步骤、实际结果与期望结果，并附上最小可复现样本。
- **功能建议**：描述需求背景、期望的 CLI / 页面 / 接口行为，以及对数据口径、配置或兼容性的潜在影响。
- **安全与隐私**：提交日志、截图或配置片段前，请务必移除数据库口令、代理凭据、API Key、飞书密钥及私有数据。

## 开发环境准备

1. 按 [README 源码快速开始](README.md#quick-start) 准备 Python 3.13 虚拟环境、PostgreSQL 16 及本地配置 `config/strategy-studio.local.yaml`。
2. 如需修改前端，安装 Node.js 20+ 并在 `frontend/` 执行 `npm ci`。
3. 参考 [部署、运维与开发](doc/02-部署·运维·开发.md) 启动本地开发服务，或使用 [配置模板](config/README.md) 运行 CLI 任务。
4. 修改代码前建议先阅读 [架构与维护](doc/08-架构与维护.md) 与 [前端开发](frontend/README.md)，了解模块分层与约束（例如 CLI 通过 `application.use_cases` 调用领域层、API 统一使用 `raise_http_from_exception` 转换异常等）。

## 本地验证清单

在仓库根目录运行后端单元测试、模板校验与空白符检查：

```powershell
python tools/run_unit_suite.py
python tools/validate_cli_templates.py
git diff --check
```

若仅需快速验证 CLI、应用层与 Web 接口核心用例，可指定测试范围：

```powershell
python tools/run_unit_suite.py --scope unit
```

涉及前端改动时，在 `frontend/` 下运行完整检查：

```powershell
Set-Location frontend
npm ci
npm run test:unit
npm run typecheck
npm run lint
npm run build
```

需要浏览器冒烟回归时，可运行 `npm run test:smoke`（会自动构建生产产物并执行 Playwright 用例）。

### 隔离数据库与性能验证

- **真实数据库回归**：单元测试默认屏蔽真实 PostgreSQL 连接。如需运行实库回归，请复制 `tests/test-runtime.example.yaml` 为 `tests/test-runtime.local.yaml`，使用独立测试库并在 `database.allowed_names` 中显式登记库名。
- **性能基线对照**：仅在执行性能优化任务时运行性能测试。CLI 黑盒性能回归必须使用固定模板 `config/cli-hstech-market-signal-perf-test.yaml`，详见 [CLI 信号派生性能基线](doc/cli-信号计算性能优化.md)；页面与接口复测详见 [页面性能基线与复测](doc/性能基线与复测.md)。

## 代码规范与同步要求

- **环境解耦**：代码与工作区配置不得硬编码本地虚拟环境绝对路径；新增 Python 第三方依赖时同步更新 `requirements.txt`。
- **只保留当前实现**：重构时移除废弃的兼容入口、旧参数与过时文档，避免双轨维护。
- **文档与入口同步**：修改用户入口、默认样本、配置字段、报告结构或 VS Code 调试配置时，同步更新 `README.md`、对应 `doc/` 文档、配置模板与 `.vscode/launch.json`。
- **保持工作树干净**：提交前排除运行日志、缓存、本地配置（`*.local.yaml`）、`outputs/`、`.run/` 与实验产物。

## 提交与 Pull Request

- **单主题提交**：每个 Commit 只聚焦一个主题，只包含相关文件。
- **中文提交规范**：采用语义化中文标题（例如 `feat(定投): 支持股票池滚动胜率排序`、`docs(架构): 补齐读模型表结构说明`）。非琐碎改动请在正文说明背景、关键改动、验证方式与影响范围。
- **PR 描述**：请按 [PR 模板](.github/pull_request_template.md) 填写改动说明、实际运行过的验证命令及同步检查项。

仓库的 AI 协作约定与发布纪律见 [AGENTS.md](AGENTS.md)；正式版本发布流程见 [维护者发布流程](doc/release-notes/README.md#维护者发布流程)。
