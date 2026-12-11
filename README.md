# Strategy Studio

Strategy Studio 是本地量化研究平台，提供浏览器工作台和 CLI 任务编排，覆盖行情、信号、智能定投、策略回测与报告复盘。

[Windows 绿色版下载](https://github.com/ttf248/strategy-studio/releases/latest) · [快速开始](#quick-start) · [运行第一个任务](#run-your-first-task) · [文档导航](doc/00-文档导航.md) · [参与贡献](CONTRIBUTING.md) · [版本历史](doc/release-notes/README.md)

## 选择研究入口

默认打开策略研究工作台 `/`（也可访问 `/dashboard`），可按研究目的选择入口。

| 研究目的 | 浏览器入口 | 可以做什么 |
| --- | --- | --- |
| 行情研究 | `/market-data/kline`、`/market-data` | 看 K 线和指标，管理行情覆盖、同步任务与合约池。 |
| 信号研究 | `/signals` | 按市场、合约池和时间区间筛选信号段，核对累计收益和交易记录。 |
| 定投研究 | `/dca-pools` | 比较整池定投和组合再平衡方案。[K 线定投滚动回测](doc/K线定投滚动胜率研究.md) · [持仓定投复盘](doc/股票池定投对比.md#持仓定投复盘) |
| 回测与复盘 | `/backtests`、`/reports` | 配置策略或信号回测，再到报告中心查看净值曲线与成交明细。 |

## Quick Start

### 方式一：Windows 绿色版（推荐首次试用）

适合 Windows 10/11 x64 用户，无需预先安装 Python、Node.js 或 PostgreSQL：

1. 前往 [GitHub 最新正式发布页](https://github.com/ttf248/strategy-studio/releases/latest) 下载 `strategy-studio-windows-x64.zip`。
2. 将压缩包完整解压到具备写入权限的本地目录。
3. 双击运行 `Start-Strategy-Studio.bat`。首次启动会自动初始化本地 PostgreSQL、执行数据库迁移、写入内置策略模板与研究池，并在就绪后打开策略研究工作台 `/`。按 `Ctrl+C` 可安全停止全部服务。

可直接在绿色版目录执行 CLI，无需先打开工作台。运行 `.\Strategy-Studio-CLI.bat --help` 查看通用入口，运行 `.\run_cli_market_signal_pipeline.bat` 执行每日行情与信号任务。包内的 `config/` 和 `deploy/config/` 包含任务、运行与调度模板。

> 首次启动可完全离线完成。内置策略模板与研究池可直接浏览，历史行情需连接数据源下载或导入后开展研究。升级备份、CLI 示例及数据库生命周期见 [Windows 绿色版](doc/Windows绿色版.md)。

### 方式二：从源码运行

公开仓库的 `main` 每天北京时间 08:00 同步最新源码快照，正式版本的源码和下载附件可通过 [GitHub Releases](https://github.com/ttf248/strategy-studio/releases) 获取。

- **CLI 与后端**：Python 3.13+、PostgreSQL（项目使用 PostgreSQL 16 验证）
- **Web 工作台（按需）**：Node.js 20+（绿色版构建使用 Node.js 22）与 npm

在 PowerShell 中克隆仓库并初始化虚拟环境：

```powershell
git clone https://github.com/ttf248/strategy-studio.git
Set-Location strategy-studio

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item config/strategy-studio.example.yaml config/strategy-studio.local.yaml
```

编辑 `config/strategy-studio.local.yaml`。

- 将 `database.url` 修改为本机或目标 PostgreSQL 连接串（账号需具备连接目标库及执行迁移的权限；目标库不存在时还需建库权限）。
- 示例模板中的 `proxy` 默认指向 `http://127.0.0.1:7897`，若无需代理请将其改为空字符串 `""`。
- 完整配置项与默认值见 [后端启动参数与配置清单](doc/05-后端启动参数与配置清单.md)。

随后初始化数据库并校验全部内置 CLI 任务模板。

```powershell
python strategy_studio_cli.py --action init-db
python tools/validate_cli_templates.py
```

若仅需初始化数据库，也可复制最小化模板 `config/strategy-studio-init-db.example.yaml` 并通过 `--base-config` 指定。

需要浏览器工作台时，在仓库根目录安装前端依赖并启动服务。启动后访问 `http://127.0.0.1:3000`。

```powershell
Set-Location frontend
npm ci
Set-Location ..
.\start.bat
```

### 按需启动浏览器工作台

`full` 启用完整工作台，也是双击 Windows 绿色版或运行 `.\start.bat` 的默认配置。只做一类研究时，可给任一启动器传入 `--profile`。例如源码运行 `.\start.bat --profile dca-only`，绿色版运行 `.\Start-Strategy-Studio.bat --profile dca-only`。

| 预设 | 默认入口 |
| --- | --- |
| `full` | 策略研究工作台 `/` |
| `market-only` | 行情数据 `/market-data` |
| `signal-research` | 信号研究 `/signals` |
| `dca-only` | 定投研究 `/dca-pools` |
| `backtest-lab` | 策略回测 `/backtests` |
| `report-viewer` | 报告复盘 `/reports` |
| `ops-only` | 运行维护 `/platform` |

可用 `--modules market_data,platform_ops` 指定模块组合，或运行 `.\start-prod.bat --profile report-viewer --verify` 验证生产模式。查看[按需加载与模块编排指南](doc/09-按需加载与模块编排指南.md)中的快捷脚本与配置优先级。

## 核心页面演示

动图录制自当前应用，覆盖行情研究、信号筛选、定投对比和回测报告。行情与结果使用演示数据。

### K 线研究

查看 K 线和指标，在图上切换时间范围，再打开历史定投面板查看资金需求与亏损经历。

![K 线图十字光标、时间范围菜单和历史定投资金与亏损面板](doc/assets/readme/kline-research.gif)

### 信号预览

按市场或合约池查看闭环信号，浏览累计收益曲线，再切换到交易记录核对信号段。

![信号预览的市场筛选、累计收益曲线和交易记录](doc/assets/readme/signal-research.gif)

### 股票池定投

在整池历史定投结果中查看收益与风险，打开单标的完整指标，再切换到滚动定投胜率。

![股票池历史定投列表、完整指标抽屉和定投胜率结果](doc/assets/readme/dca-pools.gif)

### 回测工作台与报告

在工作台配置标的与策略、查看运行记录，再从报告库打开回测详情和净值曲线。

![回测工作台、报告库和回测报告净值曲线](doc/assets/readme/backtests-reports.gif)

## 核心能力

| 能力域 | 说明 |
| --- | --- |
| **行情与合约池管理** | 基于 Yahoo Finance 下载日线及分钟行情，自动处理分红拆股与复权校准；内置 12 个指数/主题研究池（全球指数合集含 25 只上市 ETF），支持东方财富 CN/HK 全市场码表刷新、6 个指数池在线更新及 CSV 自选池导入。 |
| **指标与信号研究** | 注册 23 种技术指标与 12 种日线信号（含 Merla 趋势、EMA20/100 及其 4 种过滤变体、MACD、RSI、布林带、唐奇安、放量突破与综合评分），支持全历史与可视区间基准对比、闭环信号段筛选与分币种累计收益曲线。 |
| **智能定投与组合回测** | 支持定额金额、理想金额与定额股数 3 种投入方式及按天/按周/按周几/按月周期，内置普通定投、支付宝均线、支付宝涨跌幅与蛋卷价值平均 4 种算法；全部基于真实历史行情计算，支持止盈落袋（目标/移动止盈）、红利再投资、无风险利率与本金上限、已有持仓回本与旧仓/一次性投入对照、K 线成本摊薄线叠加、全历史 3 个月起滚动回测（含分位数扇形图、回本分布与持久化缓存）、股票池对比及多标的权重组合定投再平衡。 |
| **策略回测与报告** | 内置 11 种回测策略（网格、定投、双均线、MACD、唐奇安、放量突破、布林带回归、日线/分钟反弹等）与信号事件次根开盘撮合引擎，支持买入持有/周定投/月定投自动对照，输出静态 HTML/SVG/PDF/CSV 及数据库报告库。 |
| **自动化与开箱即用** | 提供声明式 YAML 任务编排、分钟级定时调度器与飞书通知；Windows 用户可直接下载内置 Python、Node.js 和 PostgreSQL 的免安装绿色版。 |

## Run Your First Task

运行单合约信号回测样例（下载沪深 300 ETF `510300.SS` 日线，计算 `ema_cross_20_100` 信号并生成回测报告，需网络与 Yahoo 数据源可用）：

```powershell
python strategy_studio_cli.py --config config/cli-single-instrument-signal-backtest.example.yaml
```

执行完成后，终端会输出任务摘要与报告路径；CLI 静态 HTML 报告默认写入 `outputs/cli-reports/`。运行前可用 `--action validate` 或 `--action dry-run` 仅做配置校验与计划预览。

其他常用任务模板：

```powershell
# 仅下载单合约日线并计算 EMA 交叉信号（不回测）
python strategy_studio_cli.py --config config/cli-single-instrument-signal.example.yaml

# 从仓库样例 CSV 导入演示合约池（yahoo_quote_sample）
python strategy_studio_cli.py --config config/cli-symbol-pool-csv-import.example.yaml

# 日常行情同步与全启用池信号派生（含全球指数合集）
python strategy_studio_cli.py --config config/cli-market-signal-pipeline.example.yaml

# 多标的滚动窗口信号回测（sse_50 / csi_300 / hstech）
python strategy_studio_cli.py --config config/cli-symbol-pool-rolling-signal-backtest.example.yaml
```

完整任务 YAML 字段、并发选项与定时调度说明见 [CLI 使用与编排](doc/01-CLI使用与编排.md) 与 [配置模板目录](config/README.md)。

## 浏览器工作台

安装前端依赖后，可以使用仓库根目录的 Windows 脚本，或在 VS Code 调试面板选择 `开发：一键启动前后端`。

| 脚本 / 入口 | 用途 |
| --- | --- |
| `start.bat` | 一键启动 FastAPI 后端与 Next.js 开发服务器（默认访问 `http://127.0.0.1:3000`），支持 `--check` 预检与 `--verify` 启动自检 |
| `build.bat` | 安装/编译后端并执行前端生产构建（`npm ci` + `npm run build`）；传入 `--ci` 时额外构建并验收 Windows 绿色版 ZIP |
| `start-prod.bat` | 启动后端与 Next.js standalone 生产产物，按 YAML 动态生成前端运行配置，支持 `--check` 与 `--verify` |
| `run_cli_market_signal_pipeline.bat` | 面向 Windows 任务计划程序的无交互日常行情与信号派生入口 |

启动后可在浏览器访问以下核心页面：

| 路由 | 页面名称 | 主要用途 |
| --- | --- | --- |
| `/`（`/dashboard`） | 策略研究工作台 | 进入四个研究方向，查看活跃任务、最近报告与行情同步状态，按需展开近期信号 |
| `/market-data` | 行情数据汇总 | 管理标的行情覆盖、同步任务、合约池与宏观数据 |
| `/market-data/kline` | 行情研究（K 线） | 查看 K 线、技术指标、信号区间、同期基准对比、历史定投（含已有持仓回本与波动指标）与全历史滚动回测 |
| `/signals` | 信号预览 | 按市场、合约池、信号与区间筛选闭环信号段，查看分币种累计收益曲线与交易记录 |
| `/dca-pools` | 股票池与组合定投 | 整池历史定投、滚动回测、组合再平衡，以及基于本机持仓与成交台账的[持仓定投复盘](doc/股票池定投对比.md#持仓定投复盘)，支持服务端排序与 CSV/Markdown 导出 |
| `/backtests`、`/experiments` | 回测与实验 | 配置单标的或批量策略回测、发起实验批次并跟踪队列进度 |
| `/reports` | 报告中心 | 检索数据库中的回测报告与实验批次，查看净值曲线、成交明细并导出 CSV/PDF |
| `/templates` | 策略模板 | 管理策略参数空间、默认模板与历史修订版本 |
| `/platform` | 运行维护 | 查看服务健康状态、后台队列、日志与维护工具 |

更多开发调试、手工服务器部署与排障步骤见 [部署、运维与开发](doc/02-部署·运维·开发.md)。

## 技术栈与仓库结构

- **后端**：Python 3.13、FastAPI、SQLAlchemy 2、Alembic、PostgreSQL 16、pandas / NumPy / Numba、yfinance、ReportLab
- **前端**：Next.js 16（App Router + Standalone）、React 19、TypeScript 5、Ant Design 6、KLineCharts 9、ECharts 6

```text
strategy_studio/
├── strategy_studio_cli.py       # CLI 主入口（任务编排、调度、数据库与运行时检查）
├── strategy_studio_server.py    # Web API 与后台任务执行器入口
├── strategy_studio/             # 后端核心包（api / application / cli / core / domains / persistence / runtime）
├── frontend/                    # Next.js Web 工作台源码与测试
├── config/                      # 公共运行配置模板与 CLI 任务 YAML 样例
├── deploy/                      # 手工部署配置模板、调度样例与 Windows 绿色版启动脚本
├── alembic/                     # PostgreSQL 数据库迁移脚本
├── tools/                       # 启动器、绿色版打包验收、模板校验、数据回填与性能采集工具
├── tests/                       # 后端契约、应用层、服务层、Web 接口与性能测试套件
├── doc/                         # 完整用户手册、计算口径、架构与版本说明
├── data/                        # 本地缓存目录边界说明（业务数据主存储为 PostgreSQL）
└── reports/                     # 报告目录边界说明（Web 报告存数据库，CLI 静态报告默认 outputs/cli-reports/）
```

## 详细文档

| 分类 | 文档入口 |
| --- | --- |
| **总览与快速检索** | [文档导航](doc/00-文档导航.md) · [配置模板目录](config/README.md) · [版本历史](doc/release-notes/README.md) |
| **使用与研究口径** | [CLI 使用与编排](doc/01-CLI使用与编排.md) · [策略、回测与报告](doc/03-策略、回测与报告.md) · [指标与信号](doc/04-指标与信号.md) · [信号目录](doc/signals/README.md) |
| **定投与专题研究** | [K 线历史定投与回本分析](doc/K线智能定投收益对比.md) · [K 线定投滚动回测](doc/K线定投滚动胜率研究.md) · [股票池定投对比](doc/股票池定投对比.md) · [CSV 合约池导入](doc/CSV合约池导入.md) |
| **安装、配置与运维** | [Windows 绿色版](doc/Windows绿色版.md) · [部署、运维与开发](doc/02-部署·运维·开发.md) · [后端启动参数与配置清单](doc/05-后端启动参数与配置清单.md) |
| **架构、数据与开发** | [架构与维护](doc/08-架构与维护.md) · [行情数据表关联](doc/06-行情数据表关联.md) · [Signals 查询读模型](doc/07-Signals查询读模型.md) · [前端开发](frontend/README.md) · [数据目录](data/README.md) · [报告与导出](reports/README.md) · [参与贡献](CONTRIBUTING.md) |

---

> **研究声明**：本项目所有回测、信号收益与定投对比结果均基于历史行情数据与公开模拟规则计算，不做未来行情预测，不构成任何投资建议。各模块采用的价格复权方式、手续费、滑点、交易单位与样本限制详见对应专题文档与报告说明。
