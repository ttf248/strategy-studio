# 前端开发指南

Strategy Studio Web 工作台基于 **Next.js 16（App Router + Standalone 输出）**、**React 19**、**TypeScript 5** 和 **Ant Design 6** 构建，图表层结合 **KLineCharts 9**（K 线主图、成交量及定投收益副图）与 **ECharts 6**（净值曲线、信号收益、宏观与定投分析图）。

## 环境与常用命令

建议使用 Node.js 20+（Windows 绿色版构建与运行内置 Node.js `22.23.5`）。在 `frontend/` 目录下先安装锁定依赖：

```powershell
npm ci
```

### 常用 `npm` 脚本

| 命令 | 说明 |
| --- | --- |
| `npm run dev` | 启动 Next.js 开发服务器（默认 `http://127.0.0.1:3000`） |
| `npm run build` | 执行生产构建，并自动触发 `postbuild`（`scripts/prepare-production.cjs`）补齐 `.next/standalone` 静态资源与 `release-server.cjs` |
| `npm run start` | 运行常规 Next.js 生产服务 |
| `npm run test:unit` | 基于 Node.js 内置测试运行器（`node --test` + TS 注册钩子）执行前端单元测试 |
| `npm run typecheck` | 运行 `tsc --noEmit` 全量类型检查 |
| `npm run lint` | 运行 ESLint 代码规范检查 |
| `npm run test:smoke` | 清理旧产物、执行生产构建并运行 Playwright 浏览器冒烟回归（默认端口 `3000`，可用 `PLAYWRIGHT_FRONTEND_PORT` 覆盖） |
| `npm run measure:routes` | 运行全路由热启动与渲染耗时采集（`scripts/measure-workbench-routes.cjs`） |
| `npm run measure:kline` | 运行 K 线页面交互、布局与内存性能采集（`scripts/measure-kline.cjs`） |

> 在 Windows 源码环境中，推荐回到仓库根目录使用 `start.bat`（开发）或 `build.bat` + `start-prod.bat`（生产构建产物）统一管理前后端进程与就绪检查，详见 [部署、运维与开发](../doc/02-部署·运维·开发.md#运行构建产物)。

## 运行期 API 代理机制

前端不在 `next.config.ts` 中写死静态 `rewrites`，而是通过同源 Node.js 动态路由转发至 Python 后端：

- `src/app/api/[...path]/route.ts`：代理全部 `/api/*` 请求（支持 `GET/POST/PUT/PATCH/DELETE/OPTIONS/HEAD`）。
- `src/app/health/route.ts`：代理 `/health` 健康检查。
- `src/lib/runtime-api-proxy.ts`：按请求实时读取工作目录下的 `strategy-studio-frontend-runtime.json`（由启动器根据统一 YAML 原子生成，包含 `frontendHost`、`frontendPort`、`apiOrigin`，**不包含数据库凭据**）；文件不存在时默认回退到 `http://127.0.0.1:8000`。代理层禁用缓存，并对 `>= 1024` 字节的 JSON 响应按客户端 `Accept-Encoding` 进行 GZip 压缩协商。

修改 YAML 中的端口后重启服务即可生效，无需重新执行 `npm run build`。

## 页面路由一览

| 路由 | 核心组件 | 功能 |
| --- | --- | --- |
| `/`、`/dashboard` | `DashboardView` | 策略研究工作台，按已启用模块展示研究入口、研究动态和按需展开的近期信号 |
| `/signals` | `SignalsPreviewView` | 信号预览：多维筛选、方案保存、分币种累计收益曲线与闭环交易记录 |
| `/dca-pools` | `DcaPoolsView` | 股票池定投：整池历史定投、滚动胜率异步任务与单标的明细抽屉 |
| `/market-data` | `MarketDataView` | 行情数据汇总：覆盖统计、行情/码表/宏观同步、合约池管理与诊断 |
| `/market-data/kline` | `MarketDataKlineView` | 行情研究终端：K 线、指标/信号/宏观叠加、区间基准对比、历史定投、滚动胜率与持仓模拟 |
| `/backtests` | `BacktestsView` | 单标的与批量回测配置、提交及近期任务跟踪 |
| `/experiments` | `ExperimentsView` | 实验批次列表、批量提交与子任务状态追踪 |
| `/reports` | `ReportsHubView` | 报告中心（`?tab=reports\|batches`）：报告检索与批次列表 |
| `/reports/[id]` | `ReportDetailView` | 单份回测报告详情：净值/回撤、交易 K 线、滚动窗口、成交与事件导出 |
| `/reports/batches/[id]` | `ReportBatchDetailView` | 合约池/多窗口报告批次汇总详情 |
| `/templates` | `TemplatesView` | 策略参数模板库、编辑与历史版本抽屉 |
| `/platform` | `PlatformStatusView` | 运行维护：服务进程、队列状态、调度信息、日志查看与完整性检查 |

主导航由 `ConsoleShell`（`src/components/console-shell.tsx`）提供 7 个顶栏入口；在 `/market-data/kline` 与 `/dca-pools` 下自动折叠为左侧抽屉导航（支持 `Ctrl+K` / `Cmd+K` 呼出并聚焦全局搜索），释放最大画布空间。

## 目录与模块边界

| 目录 | 职责 |
| --- | --- |
| `src/app/` | App Router 路由、页面专属 CSS 布局、加载/错误边界以及 `/api`、`/health` 同源代理 |
| `src/components/` | 各业务工作区视图、领域组件、图表包装（如 `ThemedECharts`、`KlineTradingChart`）与局部状态 |
| `src/hooks/` | 共享 React Hooks（如 `useStudioTheme`） |
| `src/lib/` | API 传输（`apiFetch`）、按领域拆分的响应类型、共享数据请求与纯计算工具、主题与副图存储 |
| `src/styles/` | 全局与页面级样式表 |
| `scripts/` | 生产 standalone 组装、单元测试钩子、冒烟与性能采集脚本 |
| `tests/` | 前端单元测试（`tests/unit/`、`tests/lib/`）与 Playwright 回归测试（`tests/smoke/`） |

## 开发与验证约定

1. **防竞态数据流**：延续现有 `apiFetch`、`useApiResource` 和请求作用域机制，切换合约、筛选条件或报告时主动取消过时请求并丢弃过期响应。
2. **双主题与图表一致性**：样式须通过语义 CSS 变量引用颜色，图表统一走主题解析器，切主题时保留缩放与图例状态。详见 [网站主题与配色规范](../doc/主题与配色规范.md)。
3. **K 线副图与键盘交互**：副图显隐偏好统一经 `src/lib/kline-pane-visibility.ts` 维护，`Escape` 遵循逐层关闭约定，详见 [K 线副图管理](../doc/K线副图管理.md)。
4. **回归与视觉检查**：新增或调整页面须验证加载态、空数据、错误态、双主题（清爽蓝灰 / 经典暖白）及窄屏/桌面端布局；页面性能复测方法见 [页面性能基线与复测](../doc/性能基线与复测.md)。
