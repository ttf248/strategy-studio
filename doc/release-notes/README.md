# 版本历史与发布流程

本目录归档 Strategy Studio 各版本的中文说明。公开版本从 v0.5.0 起发布，Windows 绿色版附件可在 [GitHub Releases](https://github.com/ttf248/strategy-studio/releases) 获取。

## 已发布版本

| 版本 | 重点变化 |
| --- | --- |
| [v0.5.1](v0.5.1.md) | Windows 绿色版加入独立 CLI、日常行情流水线 BAT、任务与调度模板 |
| [v0.5.0](v0.5.0.md) | 首个正式 Windows x64 一键启动绿色版 ZIP、股票池定投、K 线基准对比与定投工作区、README 核心页面动图演示 |
| [v0.4.0](v0.4.0.md) | 行情派生与水位性能优化、K 线全屏与多信号研究增强、中港新能源汽车产业链研究池 |
| [v0.3.0](v0.3.0.md) | 声明式 YAML 任务编排、合约池滚动回测、多进程任务池与外部 PostgreSQL 配置体系 |

> 每份发布说明仅对应其标签发布时的功能范围；当前最新使用方式、配置字段与命令请以 [项目 README](../../README.md) 及 [文档导航](../00-文档导航.md) 为准。

## 维护者发布流程

正式版本随每天北京时间 08:00 的源码快照从私有仓库同步到公开仓库。公开仓库收到 `vMAJOR.MINOR.PATCH` 标签后自动执行 [Release](../../.github/workflows/release.yml)。

1. **更新版本号与人工发布说明**
   - 修改 `pyproject.toml` 中的 `[project].version` 为目标版本号 `X.Y.Z`（不含 `v` 前缀）。
   - 编写 `doc/release-notes/vX.Y.Z.md`，面向用户简述主要变化、升级提示与影响范围。
   - 如涉及发布入口、构建产物或规则变更，同步更新 `README.md` 与相关测试。
2. **执行发版前本地验证**（将 `vX.Y.Z` 替换为目标标签）：
   ```powershell
   python tools/run_unit_suite.py
   python -m pytest tests/基础与仓库契约/test_release_notes.py
   python tools/generate_release_notes.py --tag vX.Y.Z --target HEAD --output dist/release-notes-vX.Y.Z.md
   python tools/validate_cli_templates.py
   ```
   > `tools/generate_release_notes.py` 优先读取 `doc/release-notes/vX.Y.Z.md` 人工正文，仅在缺失或为空时退回基于提交域自动生成的长文；正式版本应提供人工正文。创建标签后可用 `--target vX.Y.Z` 复核。
3. **提交准备变更并打 annotated tag**
   ```powershell
   git tag -a vX.Y.Z -m "发布 vX.Y.Z"
   ```
   确认远端不存在同名标签后，推送私有仓库的 `main` 与标签 `vX.Y.Z`。如需当天立即发布，可在私有 GitHub Actions 手动运行 **Sync public snapshot**。同步成功后核对公开仓库的对应标签。
4. **核对自动发布**
   - 公开仓库的 Release 会校验标签与 `pyproject.toml` 一致性，生成说明，构建并验收 `strategy-studio-windows-x64.zip`，最后发布正式版。
   - 可在公开仓库的 Actions 中重新运行失败任务，也可手动指定现有公开标签重建。设为预发布需要手动选中对应选项。
5. **下载正式附件本地验收**
   - 核对 GitHub Release 页面状态、标题、标签、正文与附件列表。
   - 下载该版本的 `strategy-studio-windows-x64.zip`，用同版源码的 `tools/verify_windows_portable.py` 解压到临时目录，验收包内 CLI、任务和调度模板、页面及停止退出，并记录结果。

> 如需发布每日预览包，可手动运行 [Daily Build](../../.github/workflows/daily-build.yml)，工作流将按 `Asia/Shanghai` 日期生成或更新 `daily-YYYYMMDD` 预发布版本并附带 `daily-build-manifest.json`。
