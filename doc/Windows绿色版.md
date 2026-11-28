# Windows 绿色版使用与构建指南

Strategy Studio Windows 绿色版面向 **Windows 10 / 11 x64** 用户，将应用程序与完整运行环境封装在单个 ZIP 压缩包中（随包内置 **Python 3.13.17 嵌入式运行环境**、**Node.js 22.23.5**、**PostgreSQL 16.16-2** 与对应 **MSVC x64 运行库**），无需提前安装数据库或编程语言，解压即可运行，也便于整目录迁移。

> 本文件在构建时同步打包到压缩包根目录的 `使用说明.md`。

## 安装与首次启动

1. 前往 [GitHub 最新正式发布页](https://github.com/ttf248/strategy_studio-public/releases/latest) 下载 `strategy-studio-windows-x64.zip`。
2. 将压缩包**完整解压**到本地具备读写权限的目录（支持包含中文或空格的路径；若目录含非 ASCII 字符，启动器会自动通过 `subst` 映射临时驱动器别名以兼容 PostgreSQL，退出时自动解除）。
3. 进入解压后的 `Strategy Studio` 目录，双击运行 `Start-Strategy-Studio.bat`。

### 启动过程说明

- **首次初始化（支持完全离线）**：
  - 生成随机高强度数据库密码并写入 `.run/portable/postgresql-password`。
  - 使用 `UTF8` 编码与 `scram-sha-256` 认证初始化本地 PostgreSQL 集群（`.run/portable/postgresql/`）。
  - 执行 Alembic 数据库迁移，并写入内置策略模板与 12 个内置研究池。
- **每次启动**：
  - 在 `127.0.0.1` 自动挑选 3 个空闲本地端口分别分配给 PostgreSQL、FastAPI 后端与 Next.js 前端，写入 `.run/portable/runtime.yaml` 并生成前端运行期配置。
  - 启动顺序：PostgreSQL -> 后端 API（就绪超时 180 秒） -> 前端 standalone 服务。
  - 就绪后自动在默认浏览器打开 `http://127.0.0.1:<端口>/signals`，终端窗口同步显示访问地址。
- **停止服务**：在终端窗口按 `Ctrl+C`，启动器会依次停止前端、后端并通过 `pg_ctl stop -m fast` 安全关闭数据库。

> 首次启动时数据库内的历史行情为空。请在浏览器中进入「行情数据」页面下载标的，或使用包内 CLI 任务同步行情后再开展研究。

## 目录结构、诊断与包内 CLI

| 路径 / 命令 | 说明 |
| --- | --- |
| `Start-Strategy-Studio.bat` | 一键启动脚本，拉起随包 PostgreSQL、后端与前端 |
| `Start-Strategy-Studio.bat --verify` | 自检验收模式：启动全部服务、验证指标计算、静态资源、模板与策略接口后自动退出 |
| `.run/portable/` | 本地 PostgreSQL 数据目录（`postgresql/`）、密码文件（`postgresql-password`）、数据库日志（`postgresql.log`）与动态运行配置（`runtime.yaml`） |
| `.run/production/` | 后端日志（`backend.log`）与前端日志（`frontend.log`） |
| `runtime/` | 随包内嵌的 `python/`、`node/` 与 `postgresql/` 运行时 |
| `config/` | 内置 CLI 任务 YAML 样例 |

### 在绿色版中运行 CLI 任务

绿色版启动运行期间（PostgreSQL 处于启动状态且 `.run/portable/runtime.yaml` 已写入当前端口），可在解压目录下直接调用随包 Python 执行 CLI 任务：

```powershell
.\runtime\python\python.exe strategy_studio_cli.py --base-config .run/portable/runtime.yaml --config config/cli-single-instrument-signal.example.yaml
```

## 数据备份与版本升级

1. 在旧版终端按 `Ctrl+C` **彻底停止**全部服务（确认 `.run/portable/postgresql/postmaster.pid` 已消失）。
2. 将旧版解压目录下的整个 `.run/portable/` 文件夹备份到安全位置。
3. 将新版 `strategy-studio-windows-x64.zip` 解压到新目录，把旧版的 `.run/portable/` 复制到新版解压目录中。
4. 运行新版 `Start-Strategy-Studio.bat`（启动器会自动应用新增的数据库迁移），确认页面可正常读取历史行情与报告后，再清理旧目录与临时备份。

## 常见问题排查

- **请勿在压缩包内直接双击**：必须先完整解压，否则无法初始化数据库与写入日志。
- **被安全软件拦截或无法写入**：解压到用户目录或独立数据盘，避免系统受保护目录（如 `Program Files`）。
- **启动失败排障**：先执行 `Start-Strategy-Studio.bat --verify`，并检查 `.run/portable/postgresql.log`、`.run/production/backend.log` 与 `.run/production/frontend.log`。

## 维护者本地打包与验收

在 Windows x64 + Python 3.13 + Node.js + Visual Studio MSVC 环境下，可直接运行根目录脚本完成前端构建、绿色版打包与纯净环境冒烟验收：

```powershell
.\build.bat --ci
```

也可分步执行并单独测试含中文/Unicode 路径的解压启动：

```powershell
python tools/build_windows_portable.py
python tools/verify_windows_portable.py dist/strategy-studio-windows-x64.zip
python tools/verify_windows_portable.py dist/strategy-studio-windows-x64.zip --unicode-path
```

- `tools/verify_windows_portable.py` 会将 ZIP 解压到临时目录，清除宿主机的 `PYTHON*`/`NODE_*`/`PG*`/`VIRTUAL_ENV*`/`PATH` 及代理变量，调用随包 `Start-Strategy-Studio.bat --verify` 完成端到端验收，并断言退出后 `postmaster.pid` 已清理。
- GitHub Actions 中的 `CI`、`Daily Build` 与 `Release` 均复用 `.github/actions/windows-portable` 完成构建与验收，且全部采用手工触发；正式发布验收流程见 [维护者发布流程](release-notes/README.md#维护者发布流程)。
