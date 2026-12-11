# 定投模块易用性与看板直观化重构技术落地方案（`market-data/kline` & `dca-pools`）

> **文档性质**：纯架构分析与技术落地方案（本阶段未修改任何源码文件）。  
> **目标范围**：`/market-data/kline`（单标的 K 线定投工作台）与 `/dca-pools`（股票池定投 / 滚动回测 / 多标的组合定投），及配套的少量向后兼容后端读模型增强。  
> **核心原则**：**100% 保留现有定投业务功能与计算引擎精度**（4 策略 × 3 投入模式 × 26 项参数 × 历史/滚动/组合三大回测引擎 × K 线双向联动 × 导出能力），通过**配置分层统一、流程减步联动、看板结论先行、缺陷一并修复**实现易用性与直观性的代际提升。

---

## 一、当前项目架构与定投模块现状诊断

### 1.1 整体全栈架构总览

```mermaid
flowchart TB
  subgraph FE["Frontend (Next.js 16 + React 19 + AntD 6 + ECharts 6 + KLineCharts 9)"]
    KLinePage["/market-data/kline<br/>MarketDataKlineView + useKlineWorkspace"]
    PoolsPage["/dca-pools<br/>DcaPoolsView + usePoolWorkspace + DcaPortfolioView"]
    Hooks["Hooks: useDcaWorkspace / useDcaComparison / useDcaRolling / usePoolResource"]
    Libs["Libs: dca-workspace / dca-presets / dca-schedule / dca-opening / dca-rolling / dca-pools / dca-portfolio / dca-export"]
    Styles["Styles: tokens.css + theme.ts (cool-blue / classic-warm) + page-market-data.css + page-dca-pools.css"]
  end

  subgraph BE["Backend (FastAPI + SQLAlchemy + ProcessPoolExecutor)"]
    Routes["API Routes (14 DCA 端点)<br/>routes/market_data.py (5) | routes/dca_pools.py (9)"]
    UC["Use Cases<br/>smart_dca.py | dca_rolling.py | dca_pools.py | dca_portfolio.py | dca_prices.py"]
    Domain["Domain Layer (strategy_studio/domains/dca/)<br/>engine.py | rolling.py | portfolio.py | metrics.py | risk.py | performance.py | exit.py | cashflows.py"]
    Worker["Background Worker<br/>PoolWorker (2s 轮询 + 30s 租约心跳)"]
    Persist["Persistence<br/>dca_pool_jobs / dca_pool_items + Rolling LRU(8)/Disk Gzip(128)"]
  end

  KLinePage --> Hooks --> Libs
  PoolsPage --> Hooks --> Libs
  Hooks -->|HTTP JSON / NDJSON Stream| Routes
  Routes --> UC --> Domain
  UC --> Persist
  Worker --> UC
```

### 1.2 从易用性与看板直观性出发的核心痛点（均已定位到精确代码）

| 编号 | 类别 | 现存问题与代码证据 | 对用户的直接影响 |
|---|---|---|---|
| **P1** | **配置割裂与重复** | 存在 **3 套平行定投配置表单**：`dca-settings-form.tsx`（430 行）、`dca-pools-view.tsx`（L132–212）、`dca-portfolio-view.tsx`（L136–191）。且 `dca-pools` 未接入 `dca-presets.ts`，每次刷新重置参数；缺失 `take_profit_sell_ratio_pct`、「总成本+持股数」已有持仓模式、费用模板及 `ideal_amount`/`close` 联动隐藏。 | 同一套定投概念在两页长得不一样、能力不一致，用户调好的方案无法跨页复用。 |
| **P2** | **表单冗长与认知过载** | `dca-settings-form.tsx` 垂直全展开 5 个 `<fieldset>` 共 26 个字段，高频项（每期金额、周期、止盈）与低频专业项（成交量参与率、买入上限幅度 bp、无风险利率 Rf）同等权重；混用原生 `<select>`/`<input>` 与 AntD 组件；改金额还需先将「基准金额方式」从自动切为自定义才能解除 `readOnly`（L179–181）。 | 在 520px 默认侧栏内需大幅长滚，新手无从下手、老手调参步骤冗余。 |
| **P3** | **操作流程冗余与状态割裂** | ① K 线页历史/滚动两套参数独立存储（`dca-workspace.ts` L14–17），改完需手动点「同步至滚动/历史」；② 滚动页进「参数设置」Tab 默认**不展开表单**，需再点一次「修改回测参数」（`dca-rolling-panel.tsx` L691–708）；③ K 线大屏阅读（1200px）**无显式按钮**，全靠悬停 0.5s 才发现「双击标题栏 / Alt+Enter」（`kline-panel-tabs.tsx` L30–31）；④ 三模式对照切 Tab 后一片空白需再点一次按钮（`dca-mode-comparison.tsx` L17–20）；⑤ 股票池页历史任务下拉框只显示 `池名 · 时间 · 状态`，无法区分实验参数，也不能「基于此任务复制并微调重算」。 | 每完成一次“调参 → 看结果 → 跨模式/跨页复盘”需要 5–8 次无效点击，操作路径断层严重。 |
| **P4** | **跨页上下文丢失** | 从 `dca-pools`（主表行、明细抽屉、滚动极值窗口）跳转 `/market-data/kline` 时，`poolKlineHref` 仅带 `symbol`、`interval=1d`（最多加 `dca_mode`），丢弃了起止日期、策略及全部 26 项参数；`use-kline-route.ts` 也未解析这些参数。 | 跳到 K 线复盘后收益率与股票池表格完全对不上，破坏研究闭环。 |
| **P5** | **看板信息平铺与视觉过载** | ① K 线历史「收益概览」单页竖排 10 个异构大块；「资金与亏损」平铺 **47 个指标格** + 2 图 + 完整退出分析 + 2 表；② K 线「滚动回测」全量 **11 个重量级板块**全堆在唯一一个 Tab 中（`dca-panel-navigation.tsx` L13）；③ `dca-pools` 主列表**零池级汇总 KPI、零可视化分布图**，全靠纯表格扫读；④ `DcaPoolDetail` 抽屉内不能切换策略、滚动模式不能切持有月数（图表点击也不联动）、不能「上一只/下一只」翻阅；⑤ 12+ 处重复散落的 `<details>` 计算说明占用大量版面。 | 很难在 3 秒内抓住核心结论（赚了多少、跑赢基准没、回本多快、哪些标的最好/最差）。 |
| **P6** | **已发现的阻断性体验与功能缺陷** | ① **样式加载缺失**：`app/dca-pools/page.tsx` 仅引 `page-dca-pools.css`，而 `.dca-portfolio-*`、`.dca-risk-*`、`.dca-recovery-card`、`.dca-schedule-box`、`.dca-opening-toggle` 写在 `page-market-data.css` 中，直接打开 `/dca-pools` 切组合定投会丢失排版；② **组合定投缺周期子控件**：`dca-portfolio-view.tsx` L149–159 漏渲染 `month_day` / 周几选择器；③ **无风险利率口径写死**：`DcaRiskMetricsGrid`、`DcaRollingPanel`、`POOL_METRIC_HINTS` 硬编码 `Rf = 0%`，与用户可配 `risk_free_rate_pct` 冲突；④ **导出静默截断 20 条**：`dca-pools-view.tsx` L93–100 仅导出当前分页 `rows.data.items`；⑤ **隐藏 Tab 持续轮询**：`usePoolWorkspace` 对已完成任务及隐藏 Tab 仍每 2s/4s 持续轮询。 | 直接影响生产可用性与数据信任度，须在本次方案中一并根治。 |

---

## 二、总体设计方案（功能不变，体验重构）

### 2.1 四大架构支柱

```mermaid
flowchart LR
  A["支柱 1：统一配置引擎<br/>DcaConfigComposer (L0/L1/L2 渐进披露)"]
  B["支柱 2：极简操作流与跨页无损联动<br/>参数默认共享 + 一步直达 + Handoff 协议"]
  C["支柱 3：结论先行的分层看板<br/>K 线三段叙事/滚动四子页 + 股票池洞察带/双图"]
  D["支柱 4：共享样式层与缺陷清零<br/>dca-shared.css + 全量导出 + 停用无效轮询"]

  A --> KLine["/market-data/kline"]
  A --> Pools["/dca-pools"]
  B --> KLine
  B --> Pools
  C --> KLine
  C --> Pools
  D --> KLine
  D --> Pools
```

1. **支柱 1 · 统一配置引擎（3 套表单 → 1 套分层组件）**
   - 抽离共享组件 `DcaConfigComposer`、`DcaSchedulePicker`、`DcaPresetRibbon`、`DcaOpeningEditor`、`DcaAdvancedSection`，在 `market-data/kline` 与 `dca-pools`（含新建抽屉、微调复制、组合定投周期/日期子模块）统一复用。
   - 推行 **L0 / L1 / L2 三层渐进披露**：
     - **L0 方案预设条**：内置 4 套高频场景模板（`每周稳健` / `日定投平滑` / `月定投+20%止盈` / `水下持仓回本`）+ 最多 12 套用户自定义方案，跨页共享 `localStorage`。
     - **L1 核心四要素（首屏仅 4 组，30 秒完成配置）**：① 投入方式与每期金额/股数（单控件合并，支持快捷金额胶囊与「自动一手」一键切换，消除二段解锁）；② 统一定投周期选择器 `DcaSchedulePicker`；③ 场景专属时间/精度（历史快捷时间胶囊 / 滚动「每周快速(推荐) vs 每日精确」）；④ 3 张轻量场景开关卡（`已有持仓`、`止盈落袋`、`红利再投资`），关闭零占位，开启原地展开且展示实时摘要（含期初成本反推预览与全部 `take_profit_sell_ratio_pct`）。
     - **L2 专业与模拟参数（默认折叠 `Collapse`，折叠头带「已自定义 N 项」标签）**：算法规则（`reference_symbol` 升级为 `InstrumentAutocomplete` 选股）、成交与费用（费用模板胶囊，`ideal_amount` 自动禁用提示，`close` 自动隐藏 `price_limit_bps`）、风险口径（`risk_free_rate_pct`、`max_total_investment`）。
2. **支柱 2 · 流程减步与跨页无损联动**
   - **默认共享历史↔滚动参数**：两页均引入 `sharedParameters: boolean`（默认 `true`），改一次参数两模式同步生效；提供显式「独立配置滚动参数」开关按需解耦。
   - **消除所有多余中转点击**：
     - K 线面板顶栏新增显式「大屏阅读 / 收回侧栏」按钮（`ExpandOutlined` / `CompressOutlined`），仍兼容双击与 `Alt+Enter`。
     - 滚动模式点「参数设置」直接展示配置表单，移除 `editing` 二次开关；长历史未自动计算时提供单卡双选引导（「推荐：每周快速约 X 秒」主按钮 +「每日精确约 Y 秒」次按钮）。
     - 历史「三模式对照」切入 Tab 自动触发计算（带请求去重与错误重试）。
     - 股票池新增「基于当前任务微调」与「用此参数跑滚动/历史」一键复用按钮；历史任务下拉项升级为双行结构化摘要。
   - **跨页无损直达协议（`DcaKlineHandoff`）**：从 `dca-pools` 任意入口跳往 `/market-data/kline` 时，将当前任务/极值窗口的 `symbol`、`mode`、`strategy`、`start_date`、`end_date`、`parameters`、`lockRange: true` 写入 `sessionStorage` 短时凭证并通过 `?dca_handoff=<token>` 传递，K 线页接管后自动锁定区间、套用完整参数并展示轻提示条（「已从股票池任务还原参数与区间 · 恢复本地记忆」）。
3. **支柱 3 · 结论先行的分层看板**
   - **`market-data/kline` 看板重构**：
     - 研究数据侧栏 `DcaComparisonPanel` 瘦身为「最佳策略横幅 + 4 策略紧凑结论卡」（单卡 4 行，不再折行挤压）。
     - 历史「收益概览」收敛为清晰的**3 段式叙事**：① 4 策略横评条 → ② 核心 4 KPI Hero 带 + 一行可点击语义诊断徽章（一次性对比 / 回本提速 / 止盈落袋 / 风险评级，点击展开详情卡，不再竖排堆砌 5 张巨卡）→ ③ 四策略对比主图 + 区间极值时间轴。
     - 历史「资金与亏损」内通过 `Segmented` 拆为 3 个清爽子视图：`风险画像` / `提前退出分析` / `资金占用与回本`（彻底解决 47 格平铺）。
     - 滚动「回测概览」拆分为 **4 个高内聚子 Tab**：`核心结论`（双问答可视化分位尺 + 4 策略卡 + 胜率曲线）｜`收益与回本分布`（扇形图 + 回本耗时直方图 + 收益分布表）｜`路径风险与超额`（盈亏时间 + 波动率表 + 配对超额表 + 路径风险表）｜`极值与重放`（持满/过程极值 + 点击原地重放 `WindowDetails` + 不可评估样本）。
   - **`dca-pools` 看板重构**：
     - 顶部新增 **全池洞察概览带（4 张池级 KPI 卡）** + **可折叠「可视化排行与风险散点」双图**（点击柱子或散点直接打开该股明细抽屉），数据由后端 `/results` 新增的可选 `summary` 字段零额外请求返回。
     - 表格新增 **列密度预设**（`精简扫读` 6 核心列无横滚 vs `完整对比` 全部列）+ 收益率/胜率 **微型背景数据条（Micro Data Bar）**；策略切为 4 格 `Segmented`；滚动持有月数前置 `3月/6月/1年/2年/3年/5年` 快捷胶囊 + 300ms 防抖输入框。
     - 单股明细抽屉 `DcaPoolDetail` 升级为沉浸式工作台：抽屉头支持 **策略快切**、**滚动期限快切 + 图表点击联动切期限**、**「← 上一只 / 下一只 →」键盘翻阅**。
     - 组合定投 `DcaPortfolioView` 升级：`InstrumentAutocomplete` 选股 +「从股票池一键导入」+「一键等权」+ 权重可视化堆叠条 + 币种混配提示 + 快捷日期范围 + 完整 `DcaSchedulePicker` + 本地组合方案持久化 + 相关性热力着色矩阵 + 目标/期末权重对比条。
4. **支柱 4 · 共享样式与缺陷清零**
   - 抽取 `frontend/src/styles/dca-shared.css` 同时被 `page-market-data.css` 和 `page-dca-pools.css` 导入，根治直接访问 `/dca-pools` 样式丢失问题。
   - 全量异步导出（分批按 `page_size=100` 拉全量，按钮标明实际只数）。
   - 动态透传 `risk_free_rate_pct` 至所有夏普/索提诺文案与 Tooltip。
   - `usePoolWorkspace` 仅在当前 Tab 可见且存在活跃任务时启用轮询。

---

## 三、精确新建与修改文件路径清单

### 3.1 新建文件清单

| 路径 | 职责说明 |
|---|---|
| **前端共享配置与通用组件** | |
| `frontend/src/components/dca/dca-config-composer.tsx` | 统一定投参数配置引擎（实现 L0 预设条 + L1 核心四要素 + L2 折叠专业参数，兼容 `kline-history` / `kline-rolling` / `pool-history` / `pool-rolling` 四种场景） |
| `frontend/src/components/dca/dca-preset-ribbon.tsx` | 跨页共享方案预设条（内置 4 套场景方案 + 最多 12 套用户自定义方案一键载入/保存/删除，含匹配高亮） |
| `frontend/src/components/dca/dca-schedule-picker.tsx` | 统一定投周期选择器（`按天/每周一次/每周多次/每月一次` + 周一~周五胶囊 / 多选胶囊 / 每月快捷日 1·10·15·25 + 数字框；同时供单标的、股票池、组合定投复用） |
| `frontend/src/components/dca/dca-opening-editor.tsx` | 统一已有持仓编辑器（支持「持有金额+涨跌幅」与「总成本+持股数」双模式、实时反推成本/浮盈亏预览、完整表单与精简摘要双形态） |
| `frontend/src/components/dca/dca-metric-hint.tsx` | 统一口径 Tooltip/Popover 轻组件（支持动态插值 `risk_free_rate_pct`，替代分散硬编码文案与重复 `<details>`） |
| **前端看板与洞察组件** | |
| `frontend/src/components/dca-pools/dca-pool-insights-band.tsx` | 股票池全池洞察概览带（4 张池级 KPI 卡 + 可折叠 Top/Bottom 排行条形图 & 风险-收益散点图，点击联动打开明细抽屉） |
| `frontend/src/components/dca-pools/dca-pool-task-option.tsx` | 历史任务结构化双行选项渲染与任务规则自然语言摘要生成器 |
| `frontend/src/components/dca-pools/dca-portfolio-presets.ts` | 组合定投本地方案与最近 5 次配置记忆（`localStorage` 读写与清洗） |
| `frontend/src/components/market-data/dca-compact-bar.tsx` | K 线定投侧栏顶部精简单行控制条（替代割裂的 `DcaRangeControl` + `DcaQuickBar` + 10+ 灰色 chips，提供方案摘要、高频内联修改、区间锁定与参数展开入口） |
| `frontend/src/components/market-data/dca-diagnostic-strip.tsx` | 历史定投「收益概览」一行语义诊断徽章条（浓缩一次性对比、回本提速、止盈落袋、夏普/波动提示，点击按需展开对应详情卡片） |
| **前端共享逻辑与协议** | |
| `frontend/src/lib/dca-handoff.ts` | 跨页面无损上下文传递协议（`dca-pools` → `market-data/kline` 的 `sessionStorage` 凭证写入、校验、消费、TTL 过期清理与 URL 构造） |
| `frontend/src/lib/dca-config-rules.ts` | 纯函数：统一参数规范化（`ideal_amount` 归零规则、`bounded_close` 规则、L2 自定义项计数、自然语言规则摘要、按场景校验规则） |
| `frontend/src/lib/dca-pool-insights.ts` | 纯函数：股票池洞察指标降级计算、Top/Bottom 条形图与风险-收益散点图 ECharts option 构建、全量分页导出拉取器 `fetchAllPoolRows` |
| **前端共享样式** | |
| `frontend/src/styles/dca-shared.css` | 定投跨页共享样式表（承载配置引擎、周期/持仓/止盈卡片、风险与回本卡片、组合定投、看板 KPI 带、微数据条、相关性热力格；同时由 `page-market-data.css` 与 `page-dca-pools.css` 导入） |
| **新增测试文件** | |
| `frontend/tests/unit/dca-config-rules.test.ts` | 统一配置规范化、L2 变更计数、自然语言摘要与跨场景校验单测 |
| `frontend/tests/unit/dca-handoff.test.ts` | 跨页 Handoff 协议序列化、校验、TTL 过期、损坏数据兜底单测 |
| `frontend/tests/unit/dca-pool-insights.test.ts` | 股票池洞察汇总、图表 option 构建与全量分页拉取边界单测 |
| `frontend/tests/unit/dca-portfolio-presets.test.ts` | 组合预设读写、等权分配、去重与清洗单测 |
| `frontend/tests/smoke/dca-ux-flows.spec.ts` | 覆盖渐进配置、跨页无损直达、滚动四子页、股票池洞察带与抽屉策略/标的翻阅、组合周期选择与全量导出的 E2E 冒烟测试 |
| `tests/应用层单测/test_dca_pool_results_summary.py` | 后端 `summarize_pool_rows` 及 `/results` 响应 `summary` 字段的单元测试与边界测试 |

### 3.2 修改文件清单

| 路径 | 修改内容摘要 |
|---|---|
| **后端（仅向后兼容的读模型增强，零 DB 迁移）** | |
| `strategy_studio/application/use_cases/dca_pools.py` | 新增 `summarize_pool_rows(rows, mode)`，在 `results()` 返回字典中增加可选聚合字段 `summary`（对当前筛选集合全部有效行做内存统计，不改变既有字段 `items`/`total`/`currencies`/`counts`） |
| **前端 K 线定投页（`/market-data/kline`）** | |
| `frontend/src/lib/dca-workspace.ts` | 新增 `sharedParameters: boolean`（默认 `true`）联动逻辑；扩展 `DcaRollingTab`（`"summary" \| "distribution" \| "risk" \| "extremes"`）；支持应用 Handoff 快照与一键恢复本地参数 |
| `frontend/src/lib/dca-presets.ts` | 扩充内置预设至 4 套（新增「水下持仓回本」模板），增加预设命中检测 `matchDcaPreset` 与跨页通用默认值适配 |
| `frontend/src/hooks/use-dca-workspace.ts` | 消费 `routeDcaHandoff` 一次性恢复区间/策略/参数并记录 `handoffBanner`；根据 `sharedParameters` 自动双向同步历史与滚动参数 |
| `frontend/src/components/market-data/use-kline-route.ts` | 解析新增 URL 参数 `dca_handoff`（及可读回退参数 `dca_strategy`、`dca_start`、`dca_end`），消费后清理一次性 `dca_handoff` query 避免刷新重复覆写 |
| `frontend/src/components/market-data/use-kline-workspace.tsx` | 将 `routeDcaHandoff` 传给 `useDcaWorkspace`；优化从 Tab 进入历史模式时的图层联动文案与提示 |
| `frontend/src/components/market-data/kline-panel-tabs.tsx` | 右侧新增显式「大屏阅读 / 收回侧栏」图标按钮（`ExpandOutlined` / `CompressOutlined`），保留双击标题栏与 `Alt+Enter` |
| `frontend/src/components/market-data/dca-workspace-toolbar.tsx` | 替换透明原生 `<select>` 为 AntD 轻量下拉/分段控件并消除策略名截断；将「盈利窗口」更名为语义清晰的「清仓曲线」并配明确 Tooltip |
| `frontend/src/components/market-data/dca-panel-navigation.tsx` | 滚动模式 `DCA_CONTENT_TABS.rolling` 由 1 个 Tab 升级为 4 个语义 Tab（`核心结论` / `收益与回本` / `风险与超额` / `极值与重放`）+ `参数设置` |
| `frontend/src/components/market-data/dca-research-panel.tsx` | 支持 Handoff 还原轻提示横幅；配合新子 Tab 更新 `scrollKey` 与面板头部显式放大按钮 |
| `frontend/src/components/market-data/dca-settings-form.tsx` | 重构为对 `DcaConfigComposer` 的轻量适配包装层（保留 `DEFAULT_DCA_PARAMETERS`、`DcaParameters` 导出契约，消除 430 行冗长原生表单） |
| `frontend/src/components/market-data/dca-history-panel.tsx` | 用 `DcaCompactBar` 替换分散的快捷栏与 10+ 灰色 chips；收益概览重构为「策略横评条 + 核心 KPI Hero + `DcaDiagnosticStrip` 诊断条 + 主图 + 极值条」；收敛底部计算说明 |
| `frontend/src/components/market-data/dca-account-analysis.tsx` | 通过 `Segmented` 将 47 格平铺拆分为 `风险画像` / `提前退出` / `资金与回本` 3 个清晰子视图，透传动态 `riskFreeRatePct` |
| `frontend/src/components/market-data/dca-mode-comparison.tsx` | 切入 Tab 自动触发对比计算（移除额外手动启动点击），保留重试与刷新按钮 |
| `frontend/src/components/market-data/dca-rolling-panel.tsx` | 移除 `editing` 二次点击开关，进「参数设置」直接显示 `DcaConfigComposer`；按 4 个滚动子 Tab 拆解原 11 板块长页；长历史提供单卡双选引导；动态展示 `risk_free_rate_pct` |
| `frontend/src/components/market-data/dca-comparison-panel.tsx` | 研究数据侧栏瘦身为「最佳策略横幅 + 4 策略紧凑结论卡（每卡 4 行，无拥挤折行）」 |
| `frontend/src/components/market-data/dca-risk-metrics-card.tsx` | 新增 `riskFreeRatePct?: number` 参数，动态渲染 `Rf = {rf}%` 口径说明（修复硬编码 `Rf = 0%` 缺陷） |
| **前端股票池定投页（`/dca-pools`）** | |
| `frontend/src/lib/dca-pools.ts` | 新增 `PoolResultsSummary`、`PoolSummaryExtreme`、`PoolScatterPoint` 类型；扩展 `PoolResults` 增加 `summary?: PoolResultsSummary \| null`；提供 `buildPoolKlineHandoffHref` |
| `frontend/src/lib/dca-pool-metrics.ts` | 将 `POOL_METRIC_HINTS` 中硬编码的 `Rf = 0%` 改为支持动态文案格式化函数 `formatPoolMetricHint(key, riskFreeRatePct)` |
| `frontend/src/components/dca-pools/use-pool-workspace.tsx` | 新增 `active: boolean` 参数控制仅可见 Tab 且存在活跃任务时才轮询；新增 `cloneJobToDraft(job, targetMode?)`、跨模式共享参数、列密度 `density` 状态、`months` 300ms 防抖与全量导出动作 `exportAll` |
| `frontend/src/components/dca-pools-view.tsx` | ① 传入 `active` 停用隐藏轮询；② 历史任务下拉使用 `DcaPoolTaskOption`；③ 新增「基于此任务微调」与「跨模式复用」按钮；④ 新建抽屉宽化至 540px 并复用 `DcaConfigComposer`（补齐 `take_profit_sell_ratio_pct`、双模式已有持仓、费用模板、池成分预览）；⑤ 接入 `DcaPoolInsightsBand`；⑥ 策略切 `Segmented`、滚动月数前置快捷胶囊、新增列密度切换与全量导出；⑦ 抽屉支持策略/月数切换与上下只翻阅 |
| `frontend/src/components/dca-pool-columns.tsx` | 支持 `density: "compact" \| "full"` 两种列视图；为收益率/胜率列增加微型背景数据条；标的跳转改用 Handoff 链接 |
| `frontend/src/components/dca-pool-detail.tsx` | 抽屉头内置策略快切 `Segmented`、滚动期限快捷胶囊 + 图表点击联动切换 `months`、「上一只/下一只」导航按钮（含键盘 `[`/`]` 快捷键）；跳转 K 线与滚动极值窗口复盘全面接入 `DcaKlineHandoff` |
| `frontend/src/components/dca-pools/dca-portfolio-view.tsx` | 接入 `InstrumentAutocomplete` +「从股票池导入」+「一键等权」+ 权重堆叠条 + 币种混配预警 + 快捷日期胶囊 + 完整 `DcaSchedulePicker`（修复缺失买入日选择 bug）+ 组合本地预设 + 拆开费率/滑点独立标签 + 相关性热力着色矩阵 + 目标/期末权重对比条 |
| **前端样式文件** | |
| `frontend/src/styles/page-market-data.css` | 顶部 `@import "./dca-shared.css";`，移除已迁移至 `dca-shared.css` 的重复规则，补充 `dca-compact-bar`、`dca-diagnostic-strip`、显式放大按钮与滚动四子页样式 |
| `frontend/src/styles/page-dca-pools.css` | 顶部 `@import "./dca-shared.css";`，补充洞察概览带、排行/散点双图、任务双行选项、列密度与微型数据条、抽屉上下翻阅头部样式 |
| `frontend/src/styles/dca-pool-detail.css` | 适配抽屉顶部策略/期限快切控件与上下只切换按钮布局 |
| **已有测试同步更新** | |
| `frontend/tests/unit/dca-panel-navigation.test.ts` | 适配滚动模式 4 子 Tab 定义 |
| `frontend/tests/unit/dca-workspace.test.ts` | 补充 `sharedParameters` 默认联动、解耦与 Handoff 应用用例 |
| `frontend/tests/smoke/dca-pools.spec.ts` | 适配新抽屉组件选择器、验证「基于此任务微调」、洞察带与全量导出行为 |
| `frontend/tests/smoke/dca-historical-backtest.spec.ts` | 适配 `DcaCompactBar`、显式大屏放大按钮与滚动四子 Tab 冒烟验证 |

> **清理说明**：重构完成后，`dca-quick-bar.tsx` 与 `dca-range-control.tsx` 的全部功能将内聚整合至 `dca-compact-bar.tsx`；落地实现时如无外部引用，应按 `AGENTS.md` 规范一并移除旧组件文件（`frontend/src/components/market-data/dca-quick-bar.tsx`、`frontend/src/components/market-data/dca-range-control.tsx`），不保留双轨兼容代码。

---

## 四、核心数据结构、接口签名与边界条件处理

### 4.1 后端增量读模型数据结构（向后兼容）

文件：`strategy_studio/application/use_cases/dca_pools.py`

```python
from typing import Any, Literal, TypedDict

class PoolSummaryExtreme(TypedDict):
    symbol: str
    name: str
    currency: str
    primary_value: float        # history: return_pct; rolling: win_rate_pct
    secondary_value: float | None  # history: max_drawdown; rolling: median_return_pct

class PoolScatterPoint(TypedDict):
    symbol: str
    name: str
    currency: str
    x: float  # 风险轴：history -> max_drawdown (正值%); rolling -> drawdown_p90 (正值%)
    y: float  # 收益轴：history -> return_pct (%); rolling -> win_rate_pct (%)

class PoolResultsSummary(TypedDict):
    mode: Literal["history", "rolling"]
    valid_count: int                    # 当前筛选条件下 status == "succeeded" 且主指标非空的只数
    currency_count: int                 # 当前筛选结果的币种种类数（>1 时前端提示多币种口径）
    # 历史模式统计（rolling 时为 None）
    median_return_pct: float | None
    p25_return_pct: float | None
    p75_return_pct: float | None
    positive_return_count: int
    positive_return_ratio_pct: float | None
    median_max_drawdown_pct: float | None
    # 滚动模式统计（history 时为 None）
    median_win_rate_pct: float | None
    high_win_count: int                 # win_rate_pct >= 80 的标的数
    high_win_ratio_pct: float | None
    median_recovery_days: float | None
    # 通用排行与散点（按主指标排序）
    top_performers: list[PoolSummaryExtreme]     # 最多 5 只
    bottom_performers: list[PoolSummaryExtreme]  # 最多 5 只（去重，不与 top 重复）
    scatter_points: list[PoolScatterPoint]       # 最多 120 只（超 120 只时优先保留首尾极值 + 等距抽样）


def summarize_pool_rows(
    rows: list[dict[str, Any]],
    mode: Literal["history", "rolling"],
) -> PoolResultsSummary:
    """对当前过滤后的全量行（分页前）计算池级统计、排行和散点坐标。"""
```

`GET /api/dca-pools/jobs/{job_id}/results` 响应保持完全兼容，仅追加一个字段：

```json
{
  "items": [ "...PoolRow (当前页)..." ],
  "total": 30,
  "currencies": ["HKD"],
  "counts": { "succeeded": 28, "failed": 0, "insufficient": 2, "pending": 0, "running": 0, "cancelled": 0 },
  "summary": { "...PoolResultsSummary..." }
}
```

### 4.2 前端核心 TypeScript 数据结构与接口签名

#### 1. 统一配置引擎（`frontend/src/components/dca/dca-config-composer.tsx` & `frontend/src/lib/dca-config-rules.ts`）

```ts
export type DcaConfigSurface =
  | "kline-history"
  | "kline-rolling"
  | "pool-history"
  | "pool-rolling";

export type DcaConfigValidationResult = {
  valid: boolean;
  error: string | null;
  fieldErrors: Partial<Record<keyof DcaParameters | "dates" | "pool_key" | "opening", string>>;
  customizedAdvancedCount: number; // L2 专业参数中偏离默认值的项数
  naturalSummary: string;          // 如 "每周三 · 每期 1,000 · 红利复投 · 目标止盈 +20%"
};

export type DcaConfigComposerProps = {
  surface: DcaConfigSurface;
  value: DcaParameters;
  onChange: (next: DcaParameters) => void;
  currency: string;
  orderRule?: DcaComparisonResponse["order_rule"] | null;
  quantityReference?: DcaQuantityReference | null;
  // 股票池场景专属插槽（可选）
  poolSlot?: {
    pools: MarketDataSyncOptionItem[];
    selectedPoolKey?: string;
    onPoolChange: (poolKey: string) => void;
    onPreviewPool?: (poolKey: string) => void;
  };
  // 时间区间插槽（pool-history 或 kline-history 使用）
  dateRangeSlot?: {
    startDate: string;
    endDate: string;
    preset: string; // "6" | "12" | "24" | "36" | "60" | "120" | "visible" | "custom"
    onChange: (next: { startDate: string; endDate: string; preset: string }) => void;
    allowFollowVisible?: boolean;
  };
  // 滚动抽样精度插槽（*-rolling 使用）
  rollingSlot?: {
    startStep: RollingStartStep;
    onStartStepChange: (step: RollingStartStep) => void;
    estimatedDailyMs?: number | null;
    estimatedWeeklyMs?: number | null;
  };
  // 历史/滚动参数共享开关（kline 场景使用）
  sharedSyncSlot?: {
    shared: boolean;
    onSharedChange: (shared: boolean) => void;
  };
  disabled?: boolean;
  submitLabel?: string;
  cancelLabel?: string;
  onSubmit?: (normalized: DcaParameters) => void;
  onCancel?: () => void;
};

// 纯函数签名（frontend/src/lib/dca-config-rules.ts）
export function normalizeDcaParameters(
  draft: DcaParameters,
  surface: DcaConfigSurface,
): DcaParameters;

export function validateDcaConfig(params: {
  draft: DcaParameters;
  surface: DcaConfigSurface;
  orderRule?: DcaComparisonResponse["order_rule"] | null;
  poolKey?: string;
  startDate?: string;
  endDate?: string;
  todayIso?: string;
}): DcaConfigValidationResult;

export function countCustomizedAdvancedFields(params: DcaParameters): number;

export function formatDcaNaturalSummary(
  params: DcaParameters,
  options?: { currency?: string; poolLabel?: string; dateRangeLabel?: string; startStep?: RollingStartStep },
): string;
```

#### 2. 跨页无损直达协议（`frontend/src/lib/dca-handoff.ts`）

```ts
export const DCA_HANDOFF_STORAGE_PREFIX = "strategy-studio:dca:handoff:v1:";
export const DCA_HANDOFF_TTL_MS = 10 * 60 * 1000; // 10 分钟有效，防止垃圾累积
export const DCA_HANDOFF_MAX_ENTRIES = 16;

export type DcaKlineHandoffPayload = {
  version: 1;
  createdAt: number;
  source: "pool-table" | "pool-detail" | "pool-rolling-extreme";
  sourceLabel: string;           // 如 "科技股票池 · 历史定投" 或 "极值窗口 2022-10-12 ~ 2024-10-12"
  symbol: string;
  mode: DcaMode;                 // "history" | "rolling"
  strategy: StrategyKey;
  parameters: DcaParameters;
  startDate?: string | null;     // history 模式必传，自动锁定 K 线定投固定区间
  endDate?: string | null;
  rollingMonths?: number | null; // rolling 模式可选，直达指定持有月数
  rollingStartStep?: RollingStartStep | null;
};

/** 写入 sessionStorage 并返回带 ?symbol=...&interval=1d&dca_mode=...&dca_handoff=<id> 的 URL */
export function createPoolToKlineHref(payload: Omit<DcaKlineHandoffPayload, "version" | "createdAt">): string;

/** 在 K 线页读取、清洗校验并消费（单次消费或按 symbol 校验匹配）；异常/过期返回 null */
export function consumeDcaKlineHandoff(
  token: string | null,
  expectedSymbol: string,
): DcaKlineHandoffPayload | null;

/** 清理过期的 handoff 条目 */
export function pruneExpiredHandoffs(now?: number): void;
```

#### 3. 滚动子页与工作区状态扩展（`frontend/src/lib/dca-workspace.ts`）

```ts
export type DcaHistoryTab = "overview" | "risk" | "modes" | "transactions" | "assets" | "funding";
export type DcaRollingTab = "summary" | "distribution" | "risk" | "extremes";
export type DcaTab = DcaHistoryTab | DcaRollingTab;

export type DcaWorkspaceState = {
  mode: DcaMode;
  panel: DcaPanel | null;
  expanded: boolean;
  sharedParameters: boolean; // 新增，默认 true：历史与滚动共享同一套定投参数
  parameters: DcaParameters;
  historyDraft: DcaParameters | null;
  strategy: StrategyKey;
  showTrades: boolean;
  range: DcaRange | null;
  tabs: { history: DcaHistoryTab; rolling: DcaRollingTab };
  panels: Record<DcaMode, DcaPanel>;
  rolling: {
    parameters: DcaParameters;
    draft: DcaParameters | null;
    activated: boolean;
    strategy: StrategyKey;
    startStep: RollingStartStep;
    monthsOverride: number | null; // 新增：来自 Handoff 的初始持有月数
  };
  handoffNotice: { sourceLabel: string; previousParameters: DcaParameters } | null; // 新增：还原后一键撤回
  records: Record<string, DcaRecordView>;
  assetPages: Record<string, number>;
  focus: { source: string; date: string; sequence: number; token: number } | null;
  exitOverlay: { history: boolean; rolling: boolean };
  temporaryHistoryExit: boolean;
};

export function setDcaSharedParameters(state: DcaWorkspaceState, shared: boolean): DcaWorkspaceState;
export function applyDcaParameters(state: DcaWorkspaceState, next: DcaParameters, origin: DcaMode): DcaWorkspaceState;
export function applyDcaHandoff(state: DcaWorkspaceState, payload: DcaKlineHandoffPayload): DcaWorkspaceState;
export function dismissDcaHandoff(state: DcaWorkspaceState, restorePrevious: boolean): DcaWorkspaceState;
```

#### 4. 全量异步导出与组合预设签名

```ts
// frontend/src/lib/dca-pool-insights.ts
export async function fetchAllPoolRows(params: {
  jobId: string;
  strategy: PoolStrategy;
  months: number;
  query: string;
  currency: string;
  status: string;
  sort: string;
  descending: boolean;
  signal?: AbortSignal;
  onProgress?: (loaded: number, total: number) => void;
}): Promise<PoolRow[]>;

// frontend/src/components/dca-pools/dca-portfolio-presets.ts
export type SavedPortfolioPreset = {
  id: string;
  name: string;
  builtin?: boolean;
  allocations: PortfolioAllocation[];
  base_amount?: number;
  schedule?: DcaScheduleFields;
  rebalance_mode?: PortfolioRebalanceMode;
  rebalance_drift_pct?: number;
};

export function loadPortfolioPresets(): SavedPortfolioPreset[];
export function savePortfolioPreset(preset: Omit<SavedPortfolioPreset, "id" | "builtin">): SavedPortfolioPreset[];
export function deletePortfolioPreset(id: string): SavedPortfolioPreset[];
export function equalizeWeights(allocations: PortfolioAllocation[]): PortfolioAllocation[];
```

### 4.3 边界条件与异常防御矩阵

| 场景类别 | 边界条件 | 处理策略 |
|---|---|---|
| **金额模式基准差异** | K 线页允许 `base_amount: null`（自动按起点一手含费计算），而股票池后端 `PoolRequest` 规定 `investment_mode !== "quantity"` 时 `base_amount` **必填（1..1e9 整数）**。 | `DcaConfigComposer` 根据 `surface` 动态控制：`kline-*` 显示「自动一手」快捷胶囊并允许留空；`pool-*` 隐藏「自动一手」并强制正整数（当从 K 线预设载入 `base_amount: null` 到股票池时，自动安全回填为 `1000` 并给出一行浅色提示「已将自动一手调整为 1,000 原币」）。 |
| **`ideal_amount` 脏字段残留** | 用户先在 `amount` 模式改了 `fee_rate_bps=15`、`execution_mode="bounded_close"`，再切为 `ideal_amount`。 | `normalizeDcaParameters` 在提交与预览时强制覆写 `fee_rate_bps: 0, minimum_fee: 0, slippage_bps: 0, execution_mode: "close", price_limit_bps: 200, volume_participation_pct: 100`；UI 将「成交与费用」整组置灰折叠并标明「理想模式免佣免滑点」。 |
| **已有持仓双模式互斥** | 同时存在 `opening_amount` 和 `opening_cost` 字段会导致后端 `DcaOpeningFieldsMixin` 返回 422 校验失败；或在快捷栏修改金额时破坏原 `cost_units` 模式。 | `DcaOpeningEditor` 与 `DcaCompactBar` 切换模式时一律先调用 `stripOpeningFields` 再 `applyOpeningFields`；若当前为 `cost_units` 模式，`DcaCompactBar` 明确展示 `成本 X / Y 股` 胶囊，点击原地弹出 `Popover` 编辑而非静默隐藏。 |
| **已有持仓分母临界** | `opening_return_pct <= -100`（数学上 `1 + r <= 0` 无法反推期初成本）或小数位超限（金额 > 2 位、股数 > 6 位）。 | 前端 `validateOpeningDraft` 即时拦截并高亮该输入项，禁止提交；不渲染 `NaN` / `Infinity` 预览。 |
| **日期越界与倒挂** | `start_date > end_date`、`end_date > today`（后端校验拒绝未来日期）、或节假日短区间无成交。 | 快捷范围计算固定以本地 `today` 为上限；手动改起止日期时联动更新 `min`/`max` 属性；`validateDcaConfig` 在提交前阻断并给出明确字段级错误提示。 |
| **滚动持有月数高频输入** | 用户在 `dca-pools` 输入框快速键入 `36`（触发 `3` → `36` 两次请求）或清空输入框（`null`）或输入超出 `3..1200`。 | 输入框本地草稿 + 300ms 防抖同步至 `months` 查询状态；`onBlur` 或回车时 clamp 到 `[3, 1200]` 整数，空值回退为上一个有效值；点击快捷胶囊立即生效无延迟。 |
| **多币种池级聚合口径** | 同一股票池同时包含 `USD` / `HKD` / `CNY`（如全球指数合集）。 | 池级 `summary` **只对无量纲百分比/天数指标**（收益率 %、胜率 %、回撤 %、回本天数）做跨股中位数与占比聚合，**绝不对不同币种的绝对金额求和或求均值**；当 `summary.currency_count > 1` 时在洞察带右上角显示柔和提示「含多币种，金额按原币展示」。 |
| **后端旧响应/空池降级** | 单元测试 mock 或老快照未返回 `summary` 字段；或当前筛选后 `valid_count === 0`。 | `DcaPoolInsightsBand` 若 `rows.data.summary` 缺失，自动基于当前 `items` 降级计算（并标注「基于当前页统计」）；当 `valid_count === 0` 时折叠图表区，仅展示友好空态提示，不渲染空 ECharts 坐标系。 |
| **全量导出并发与中断** | 500 只股票的股票池需分 5 页拉取；用户中途切换任务、切换筛选条件或关闭页面。 | `fetchAllPoolRows` 绑定 `AbortController`，任务/筛选变更时自动 abort；单次最多并发 2 页防止压垮本地 SQLite/PG；按钮显示 `导出中 100/320...`；任一分页报错中止导出并 `message.error` 提示重试，绝不导出残缺 CSV。 |
| **Handoff 失效/跨标签/损坏** | 用户复制 K 线 URL 分享给他人（无对应 `sessionStorage`）、超过 10 分钟 TTL、或浏览器隐私模式禁用 `sessionStorage`。 | `createPoolToKlineHref` 同时写入 URL 基础可读参数（`symbol`, `interval=1d`, `dca_mode`, `dca_strategy`, `dca_start`, `dca_end`）+ `dca_handoff`；若 `sessionStorage` 不可用或凭证缺失/过期，优雅降级为应用 URL 基础参数 + 本地记忆参数，不报错、不白屏；消费后通过 `history.replaceState` 清理 `dca_handoff` 避免 F5 刷新重复覆写用户后续修改。 |
| **隐藏 Tab 与终态任务轮询** | `dca-pools` 三个 Tab 通过 `hidden` 挂载在 DOM 中；任务完成后仍处于页面中。 | `usePoolWorkspace` 接收 `active: boolean`：仅当 `active && isPoolActive(job.status)` 时开启 `job` 与 `rows` 2000ms 轮询；`jobs` 列表仅在 `active && hasAnyActiveJob(jobs)` 时 4000ms 轮询；从非活跃切回 `active` 时执行单次增量刷新，并监听 `document.visibilitychange` 在页面不可见时暂停轮询。 |
| **组合定投重复/无效标的与币种混配** | 用户输入重复标的代码、少于 2 只、超 10 只、权重为 0、或混配 `CNY` 与 `USD` ETF。 | 去重校验高亮重复行并禁用提交；不足 2 只禁用删除；满 10 只禁用添加；从 `InstrumentAutocomplete` 选股时记录 `exchange`/推测币种，检测到跨币种时显示黄色非阻断提醒（后端本身按原始数值等权/加权，提醒用户注意汇率敞口）。 |
| **SSR / Hydration 安全** | `localStorage` / `sessionStorage` / `window.matchMedia` 在 Next.js SSR 阶段不可用。 | 所有存储读取仅在 `useEffect` 或 `useSyncExternalStore`（显式提供 `getServerSnapshot`）中执行，严格避免 Hydration Mismatch 警告。 |

---

## 五、界面样式说明与交互逻辑详案

### 5.1 共享样式体系与双主题规范

- **文件重构**：新建 `frontend/src/styles/dca-shared.css`，在 `frontend/src/styles/page-market-data.css` 和 `frontend/src/styles/page-dca-pools.css` 第一行统一 `@import "./dca-shared.css";`。
- **双主题零硬编码约束**：严格遵守 `frontend/src/lib/theme.ts` 与 `frontend/src/styles/tokens.css` 语义变量（兼容 `cool-blue` 清爽蓝灰 与 `classic-warm` 经典暖白），禁止硬编码任何 `#hex` 色值：
  - 表面层级：`--bg-canvas`（画布）→ `--bg-surface`（主卡）→ `--bg-soft`（次级区块/表格斑马纹）→ `--bg-sunken`（分段控件底座/输入底）。
  - 边框与阴影：`--line`（外框）、`--line-soft`（内分割线）、`--brand-border-soft`（高亮卡框）、`--shadow-1`。
  - 盈亏与状态语义（A 股红涨绿跌约定，已在 `theme.ts` 统一）：正收益/盈利 `--up` / `--up-soft`；负收益/亏损/回撤 `--down` / `--down-soft`；风险/警示 `--warning` / `--warning-soft`；品牌强调 `--brand` / `--brand-soft` / `--brand-ink`。
  - 数字排版：所有金额、百分比、天数、分位数、表格数值强制 `font-variant-numeric: tabular-nums;`，保证纵向对齐无抖动。

### 5.2 统一配置引擎（`DcaConfigComposer`）样式与交互详案

#### 布局线框（适配 480px~540px 抽屉/侧栏 & 1200px 大屏双栏）

```text
┌──────────────────────────────────────────────────────────┐
│ [L0 常用方案]  (每周三1000) (日投200) (月投+20%止盈) (持仓回本) │
│                [★ 我的方案 ▾]  [+ 存为方案]               │
├──────────────────────────────────────────────────────────┤
│ [L1 核心配置]                                             │
│  ① 股票池 (仅 pool 场景): [ 科技股票池 (30只) ▾ ] [预览成分] │
│  ② 时间/精度:                                             │
│     • history: [近6月][1年][2年][*3年*][5年][10年][自定义] │
│                起始 [2023-12-07]  截止 [2026-12-07]       │
│     • rolling: (● 每周快速 · 约0.8s 推荐) (○ 每日精确 · 3.4s)│
│  ③ 投入金额与方式:                                         │
│     投入方式: [定额金额 ▾]    每期金额: [ 1000 ] 原币      │
│     快捷额: [自动一手*] [500] [*1000*] [3000] [5000]      │
│  ④ 定投周期 (DcaSchedulePicker):                          │
│     [ 按天 ] [*每周一次*] [ 每周多次 ] [ 每月一次 ]        │
│     [周一] [周二] [*周三*] [周四] [周五]                   │
│  ⑤ 场景增强开关 (3 张紧凑折叠卡，关闭时仅单行 38px):        │
│     ┌─ [○] 已有持仓回本 ─────────── 从零开始定投 ────────┐ │
│     ├─ [●] 止盈落袋 ────────────── 目标 +20% · 卖 100% ─┤ │
│     │   止盈方式 [目标收益率 ▾] 触发 [20]% 卖出 [100]%   │ │
│     └─ [●] 红利再投资 (DRIP) ────── 除息日自动复投 ─────┘ │
├──────────────────────────────────────────────────────────┤
│ ▶ [L2 专业与模拟参数] (算法参考 · 费率滑点 · 风险口径) [已改1项]│
├──────────────────────────────────────────────────────────┤
│ 规则预览：对科技股票池 30 只，近3年每周三投 1,000，目标止盈+20% │
│ [ 取消 ]                            [  应用并计算 / 开始计算  ]│
└──────────────────────────────────────────────────────────┘
```
*(注：`[自动一手*]` 仅在 `kline-*` 场景展示。)*

#### 精确样式规格（`dca-shared.css`）
- 容器 `.dca-config-composer`：`display: flex; flex-direction: column; gap: var(--s-3); container-type: inline-size; container-name: dca-config;`
- **L0 预设条 `.dca-preset-ribbon`**：`padding: 10px 12px; border-radius: var(--r-2); background: var(--bg-soft); border: 1px solid var(--line-soft);`。胶囊按钮 `.dca-preset-pill` 高度 `26px`、圆角 `var(--radius-pill)`、字号 `12px`；当当前草稿与某预设完全匹配时附加 `.is-active`（`background: var(--brand-soft); border-color: var(--brand-border); color: var(--brand-ink); font-weight: 600;`）。点击「+ 存为方案」通过紧凑 `Popover` 输入名称保存（不再常驻占一行高度）。
- **L1 卡片 `.dca-config-section`**：`padding: 12px 14px; border-radius: var(--r-2); background: var(--bg-surface); border: 1px solid var(--line);`。字段网格 `.dca-config-grid`：默认 2 列 `grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 12px;`；当 `@container dca-config (max-width: 400px)` 时退化为 1 列；当大屏阅读 `@container dca-config (min-width: 820px)` 时核心区可排为 3 列，避免超宽拉伸。
- **场景增强开关卡 `.dca-feature-card`**：
  - 关闭态：单行 `min-height: 38px; padding: 6px 12px; border-radius: var(--r-1); border: 1px solid var(--line-soft); background: var(--bg-soft);`，左为 `Switch` + 标题（`13px`, `600`），右为淡灰状态词（`--ink-3`, `12px`）。
  - 开启态 `.is-enabled`：`border-color: var(--brand-border); background: var(--bg-surface);`，头部右侧状态词升级为 `.dca-feature-badge`（`background: var(--brand-soft); color: var(--brand-ink);`），下方以 `1px solid var(--line-soft)` 分隔展开参数行。
- **L2 专业折叠区 `.dca-advanced-collapse`**：使用 AntD `Collapse` `ghost`，折叠头右侧展示 AntD `Tag`（当 `customizedAdvancedCount > 0` 时显示 `已改 N 项`，`--brand-soft` 底色；为 0 时显示 `默认设置`，`--ink-3`）。内部拆为 3 小节（算法参考 / 成交与费用 / 资金与风险口径），小节标题 `12px font-weight: 600; color: var(--ink-2);`。
- **底部自然语言预览条 `.dca-config-summary-bar`**：`padding: 8px 12px; border-radius: var(--r-1); background: var(--brand-tint); border: 1px solid var(--brand-border-soft); font-size: 12px; color: var(--ink-2); line-height: 1.6;`。

#### 核心交互逻辑
1. **快捷金额单控件联动**：用户点快捷额胶囊（如 `1000`）立即写入 `base_amount = 1000` 并高亮该胶囊；手动输入任意整数自动取消胶囊高亮；在 K 线页点击「自动一手」或清空输入框即设为 `base_amount = null` 并展示估算的一手含费参考价。
2. **均线参考标的升级**：L2 中的「均线参考标的」使用 `<InstrumentAutocomplete lookupLocal allowRemoteLookup={false} size="middle" />`，支持按中文名（如“沪深300”“标普500”）或代码模糊搜索本地已入库标的，选中自动填入大写代码。
3. **表单热键**：支持 `Ctrl+Enter` / `Cmd+Enter` 快捷提交；校验失败时聚焦首个出错字段并滚动可视。

---

### 5.3 `/market-data/kline` 页面样式与交互详案

#### 1. 顶部工具栏与显式大屏按钮
- **`KlinePanelTabs`（`kline-panel-tabs.tsx`）**：
  - 在 3 个主 Tab（研究数据 / 历史定投 / 滚动回测）右侧新增 `margin-left: auto;` 的显式图标按钮 `.kline-panel-expand-btn`（28×28px，`border-radius: 6px`）：
    - 未展开时显示 `<ExpandOutlined />`，Tooltip：`大屏阅读（Alt+Enter）`；
    - 已展开（1200px 居中模态）时显示 `<CompressOutlined />`，Tooltip：`收回侧栏（Alt+Enter）`；
    - 仍保留标题栏双击与 `Alt+Enter` 快捷键。
- **`DcaWorkspaceToolbar`（`dca-workspace-toolbar.tsx`）**：
  - 将原 108px 固定宽透明 `<select>` 替换为 AntD `Select`（`size="small"`, `variant="filled"`, `popupMatchSelectWidth={false}`, 最小宽 `118px` 自适应），确保「支付宝涨跌幅」「蛋卷智能定投」完整可读。
  - 图层切换按钮清晰命名：`买入点`（叠加买点/成本线/收益副图）、`清仓曲线`（原「盈利窗口」，Tooltip 明确说明「在主图叠加扣除卖出成本后的实时清仓收益率曲线与回本参考线」）。

#### 2. 侧栏顶部精简控制条（`DcaCompactBar`，替代原 3 层 200px 堆叠）
- 高度压缩至 **单行 40px**（移动端自动折为两行），底色 `--bg-soft`，底边框 `1px solid var(--line-soft)`：
  - 左区（可点击摘要胶囊）：显示 `周期 + 金额 + 生效特性徽章`（如 `每周三 · 1,000 HKD · +20%止盈`），悬停浅蓝边框，点击弹出快速微调 `Popover`（直接改周期/金额/已有持仓/红利复投，失焦或回车即时重算）。
  - 中区（历史模式显示区间胶囊）：`2023-12 ~ 2026-12` + 锁形图标按钮（一键切换「跟随可视区间 ↔ 锁定当前区间」；跟随态时提供「锁定此区间」）。滚动模式显示抽样精度迷你切换 `每周快 / 每日精`。
  - 右区：`[⚙ 全部设置]` 按钮（直接切换至 `settings` Tab 展示 `DcaConfigComposer`）。
- **Handoff 还原轻提示条**（仅从股票池跳转带入时显示于 `DcaCompactBar` 上方）：`32px` 高度浅品牌底横条，`已还原「科技股票池 · 历史定投」的参数与区间` + 右侧 `[恢复本地记忆]` 文字按钮 + `[×]` 关闭按钮。

#### 3. 历史定投「收益概览」三段式看板（`DcaHistoryPanel`）
- **第一段：4 策略横评选择条 `.dca-strategy-strip`**
  - `display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px;`（当 `@container dca-panel (max-width: 560px)` 时 `2×2`）。
  - 每卡顶部 `3px` 策略色条，展示：策略简称 + `基准` 角标（fixed）、大号收益率（`18px font-weight: 700`）、副行超额 pp 或买入次数。选中态高亮 `--brand-border` + `--brand-tint`。
  - 卡片下方紧凑元信息栏（1 行）：公式说明 Popover 按钮 + 导出 MD + 导出 CSV。
- **第二段：核心结论 Hero 带 + 诊断徽章条**
  - **4 格 Hero KPI（`.dca-hero-kpis`）**：
    - 主卡（放大权重）：`期末总收益率`（`24px bold`）与 `累计盈亏额`（副行），若带入已有持仓自动标明「含期初持仓合并口径」。
    - 次卡 3 格：`年化 XIRR`、`最大净值回撤`、`累计投入本金`（副行直接标 `含补资 X`）。
  - **一行语义诊断徽章条（`DcaDiagnosticStrip`）**：
    - 水平 `flex-wrap: wrap; gap: 6px;` 的可点击胶囊，浓缩展示当前策略的关键对比结论（**默认收起 5 张重型详情卡，点击任意徽章原地展开对应详情卡，再点收起**）：
      1. 一次性投入对比胶囊：`跑赢一次性 +5.0pp`（`--up-soft`）或 `落后一次性 -3.2pp`（`--neutral-soft`）→ 点击展开 `DcaLumpSumBenchmarkCard`；
      2. 已有持仓回本胶囊（仅开启持仓时）：`较旧仓提前 42 天回本` → 点击展开 `DcaRecoveryBenchmarkCard`；
      3. 止盈落袋胶囊（仅开启止盈时）：`已止盈 2 次 · 落袋 12,400` → 点击展开 `DcaTakeProfitEventsCard`；
      4. 风险画像胶囊：`波动 22.5% · 夏普 1.15 (Rf 2%)` → 点击展开 `DcaRiskMetricsGrid (compact)` 或跳转「资金与亏损」；
      5. 盈亏时间胶囊：`盈利占比 70%`（带 32px 迷你三色条）→ 点击展开 `DcaIntervalExposure`。
- **第三段：核心可视化主图 + 关键极值时间轴**
  - `DcaComparisonChart`（四策略对比曲线，高度 `280px`，大屏模式 `360px`）。
  - `DcaPerformanceSummary`（精炼为横向 4 格关键时刻卡：区间最高 / 区间最低 / 最大回撤过程 / 期末回落）。
  - 底部单个折叠块：`资金与计算口径明细`（合并原资金明细表与计算说明）。

#### 4. 历史定投「资金与亏损」子视图拆分（`DcaAccountAnalysis`）
- 顶部放置 3 项 `Segmented`（`block` 等宽，高度 `34px`）：
  1. `风险画像`：按「收益质量 / 波动与回撤 / 极端尾部」3 组呈现 14 项风险指标（带动态 `Rf` 提示）+ 水下回撤图 + 本金浮亏面积图。
  2. `提前退出`：独立清爽渲染 `DcaExitAnalysis`（退出汇总 + 目标收益率 + 扣费净收益率曲线 + 盈利退出窗口表）。
  3. `资金与回本`：核心资金占用 8 格卡片 + 月度资金需求表 + 亏损与回本区间表。

#### 5. 滚动回测 4 子 Tab 架构（`DcaRollingPanel` & `DcaPanelNavigation`）
- 二级导航升级为 4 个内容 Tab + `参数设置`：
  1. **`核心结论`（`summary`，默认）**：
     - 期限快捷胶囊栏（`3月 / 6月 / 1年 / 2年 / 3年 / 5年` + 完整下拉）+ 导出 MD/CSV；
     - **双问答可视化 Hero 卡（`.dca-rolling-hero-pair`，大屏 2 列、窄栏 1 列）**：
       - 卡 1「历史上多久能回本」：顶部超大回本成功率 + **横向可视分位刻度尺**（直观标出 `P25 — [P50 中位] — P75 — P90` 天数位置，不再只看 6 个干数字）+ 对比旧仓不动结论句；
       - 卡 2「持满 X 到期能赚多少」：顶部超大中位盈亏额与中位收益率 + **横向收益分布条**（标出 `P10 悲观 ~ P50 中位 ~ P90 乐观` 区间与 0 轴位置）；
     - 4 策略胜率对比卡片（点击切换全局高亮策略）+ 期限胜率折线图（点击任意月数联动切换期限）。
  2. **`收益与回本`（`distribution`）**：P10~P90 分位数扇形图 + 回本耗时分布直方图 + 到期收益分布表。
  3. **`风险与超额`（`risk`）**：盈亏时间暴露条与分位表 + 波动率与风险调整收益表（动态 `Rf`）+ 跑赢常规定投配对表 + 路径风险表。
  4. **`极值与重放`（`extremes`）**：持满/过程极值卡片 + 四算法极值对照表 + 点击窗口就地重放 `WindowDetails`（保留「在 K 线历史区间打开此窗口 ↗」）+ 不可评估样本折叠。
- **长历史引导态（未自动计算时）**：展示一张居中引导卡 `.dca-rolling-gate-card`，清晰列出样本覆盖范围（`YYYY-MM-DD ~ YYYY-MM-DD · N 根日线`），提供并排双按钮：
  - 主按钮（`type="primary"`）：`每周快速立即计算（约 X.Xs，推荐）`
  - 次按钮：`每日精确完整计算（约 Y.Ys）`

#### 6. 研究数据侧栏 `DcaComparisonPanel` 瘦身
- 顶部 1 行：**最佳策略徽章**（如 `最佳：蛋卷定投 +18.4%`）+ 快捷入口「深入分析 ↗」「设置」。
- 下方 4 策略卡改为紧凑 `2×2`（单卡固定 4 行，总高 `<= 124px`）：
  1. 策略名 + 公式图标按钮 + `基准`标；
  2. 大号收益率（`16px bold`）+ 相对基准 pp；
  3. `盈亏额 / 本金`（单行 `11.5px`）；
  4. 6px 高度三色盈亏时间条（悬停 Tooltip 显示具体天数）。
  - 整卡可点击切换主图选中策略，悬浮右上角显示「明细 ↗」。

---

### 5.4 `/dca-pools` 页面样式与交互详案

#### 1. 页面主视觉层级（历史定投 / 滚动回测）

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ 股票池定投    [● 历史定投] [ 滚动回测 ] [ 组合定投 ]     统一规则 · 逐股对比 │
├─────────────────────────────────────────────────────────────────────────┤
│ 当前任务 [ 科技股票池 · 近3年 · 每周三 1,000 · 已完成 ▾ ]                 │
│ [已完成] 30只 (成功28 / 不足2)  [基于此任务微调] [跑滚动回测] [删除] [+新建计算]│
├─────────────────────────────────────────────────────────────────────────┤
│ ┌ 全池洞察概览带 (DcaPoolInsightsBand) ────────────────────────────────┐ │
│ │ 中位收益率      正收益占比        中位最大回撤      领跑 / 垫底标的    │ │
│ │  +18.4%        23/28 (82.1%)      -14.2%         ↑ 0700.HK (+42%)   │ │
│ │ P25 +6% ~ P75 +29%  [▓▓▓▓▓▓▓░░]  (历史净值口径)  ↓ 9888.HK (-11%)   │ │
│ ├────────────────────────────────────────────────── [▼ 展开排行与散点图] ┤ │
│ │ (展开态双图 50%/50%) 左: Top5/Bottom5 横向条形图  右: 风险-收益散点图 │ │
│ └──────────────────────────────────────────────────────────────────────┘ │
├─────────────────────────────────────────────────────────────────────────┤
│ 策略: [*常规定投*] [支付宝均线] [支付宝涨跌幅] [蛋卷]                      │
│ (滚动专属) 期限: [3月][6月][1年][*2年*][3年][5年] [24]月                 │
│ [🔍 代码/名称] [全部币种▾] [全部状态▾] [更多指标排序▾][↓]                │
│                      密度:[精简|完整]  [导出全部CSV(28只)] [导出MD] [口径]│
├─────────────────────────────────────────────────────────────────────────┤
│ 标的(固定) | 有效区间 | 累计收益率(微数据条) | 年化IRR | 最大回撤 | 操作  │
│ ...                                                                     │
└─────────────────────────────────────────────────────────────────────────┘
```

#### 2. 全池洞察概览带（`DcaPoolInsightsBand`）样式与交互
- **KPI 带 `.dca-pool-kpi-band`**：`display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px;`（`<= 1024px` 时 `2×2`，`<= 560px` 时 `1` 列）。每卡 `padding: 12px 14px; border-radius: var(--r-2); border: 1px solid var(--line-soft); background: var(--bg-soft);`。
  - 卡片 4（「领跑 / 垫底标的」）中的标的为可点击按钮（`.dca-pool-extreme-chip`），点击直接打开该股 `DcaPoolDetail` 抽屉！
- **可折叠可视化双图 `.dca-pool-charts-grid`**：
  - 默认折叠（记忆在 `localStorage` 键 `strategy-studio:dca-pools:charts-open:v1`，桌面端首次有结果时可默认展开或一键展开），展开后 `display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px;`（`<= 960px` 变 1 列），图高 `260px`。
  - **左图（Top 5 & Bottom 5 横向条形图）**：正值使用 `var(--up)`、负值使用 `var(--down)`，末端标注数值，点击柱体直接打开对应股票明细抽屉。
  - **右图（风险-收益散点图）**：X 轴为最大净值回撤（或 P90 回撤，左低右高），Y 轴为收益率（或胜率），添加全池中位数十字虚线划分 4 象限（左上象限淡绿底标注「高收益/低回撤」），悬停展示标的与双指标，点击散点直接打开明细抽屉。

#### 3. 主表列密度与微型数据条（`dca-pool-columns.tsx`）
- **列密度切换（`Segmented`：`精简` / `完整`，默认 `精简`）**：
  - `精简`（历史 6 列 + 操作，总宽 `<= 1120px`，1280px 屏幕零横向滚动）：标的、有效区间、累计收益率（含年化 XIRR 副行 + 微型数据条）、最大净值回撤（含最大本金亏损副行）、盈亏时间占比条、累计投入（含补资副行）、操作（查看明细）。
  - `精简`（滚动 6 列 + 操作）：标的、样本数、历史到期胜率（含微数据条）、中位收益率（含 P10~P90 副行）、净值回撤 P90（含中位回本天数副行）、平均盈亏时间条、操作。
  - `完整`：保留当前全部 11 列完整信息；当在「更多指标排序」选中非当前显示列时，两种密度均自动插入高亮临时排序列 `.dca-pool-extra-column`。
- **微型背景数据条 `.dca-cell-bar`**：在收益率/胜率单元格底部渲染 `3px` 圆角进度条，宽度按当前页/池内最大绝对值归一化（上限 100%），正值 `--up`，负值 `--down`，零干扰文字对比度。

#### 4. 单股明细抽屉沉浸式升级（`DcaPoolDetail`）
- **抽屉头部（`size={1120}`，窄屏 `100vw`）**：
  - 左侧：标的图标 + 名称/代码 + 当前序号（如 `3 / 20`）+ **`[← 上一只]` `[下一只 →]`** 翻阅按钮（支持快捷键 `[` / `]`，输入框聚焦时不拦截）；
  - 中部：**4 策略快切 `Segmented`**（抽屉内直接切换 `strategy` 并请求新策略明细，无需关闭抽屉；关闭抽屉时不破坏外层表格策略或可选择同步）；
  - 右侧（滚动模式专属）：**持有月数快捷胶囊**（`3月 / 6月 / 1年 / 2年 / 3年 / 5年`）并与抽屉内胜率曲线、P10~P90 扇形图 `onEvents.click` 双向联动切换！
- **跨页复盘按钮**：抽屉上下文条「在 K 线定投打开 ↗」及滚动极值窗口「打开 K 线历史复盘 ↗」均调用 `createPoolToKlineHref`，把当前策略、参数与起止区间完整无损带入 K 线页。

#### 5. 组合定投页签重构（`DcaPortfolioView`）
- **左/上配置区（宽屏 `>= 1280px` 采用左右双栏：左侧 440px 吸顶配置栏 + 右侧 `1fr` 看板结果区；`< 1280px` 退化为上下堆叠）**：
  - **组合方案条**：内置 3 套经典组合 + 用户自定义保存方案（`dca-portfolio-presets.ts`）。
  - **成分编辑器**：
    - 每行左侧替换裸 `<Input>` 为 `<InstrumentAutocomplete lookupLocal allowRemoteLookup={false} />`；
    - 权重改为直观「目标权重」数值框 + 右侧实时归一化百分比；顶部工具行提供 **`[一键等权]`** 与 **`[从股票池导入 ▾]`**（选择股票池后勾选 2~10 只标的或一键导入前 5 只等权）；
    - 下方渲染 **可视化权重堆叠条 `.dca-portfolio-weight-bar`**（使用 `theme.ts` 的 `--series-blue/amber/purple/teal/slate/pink` 顺序着色）+ 跨币种混配提示。
  - **时间与周期**：
    - 补全快捷时间胶囊（`近1年 / 2年 / 3年 / 5年 / 10年 / 自定义`）+ 起止日期；
    - 接入完整 **`<DcaSchedulePicker />`**（彻底修复按月/按周/按周几无法选具体买入日的 bug！）。
  - **再平衡与费用（分层清晰）**：
    - 再平衡策略 + 偏离度阈值（仅 `drift` 展开）；
    - 费率（bp）、滑点（bp）、无风险利率 Rf（%）、红利再投资（DRIP）放入独立子标签与折叠区，不再把费率与滑点挤在同一标签内。
- **右/下看板区**：
  - **核心 4 KPI + 分散化效果卡片 + 14 项风险指标（透传动态 `Rf`）**；
  - **组合曲线图**：新增 `Segmented` 切换「资产与投入」/「组合收益率 vs 成分单资产收益率」；
  - **成分资产归因表**：增加「目标 vs 期末权重」双条视觉对比列；
  - **相关性热力矩阵 `.dca-corr-matrix`**：按相关系数 `r ∈ [-1, 1]` 映射语义透明度底色（`r >= 0.7` 使用 `rgba(var(--up-rgb), 0.24)` 警示高同向波动，`0.3 <= r < 0.7` 使用 `rgba(var(--warning-rgb), 0.14)`，`r < 0.3` 使用 `rgba(var(--down-rgb), 0.16)` 标示良好分散，对角线 `1.00` 使用 `--bg-soft` 弱化），同时保留清晰数值与高对比文字色 `--ink-1`。

---

## 六、分阶段实施路线（推荐提交拆分）

遵循 `AGENTS.md`「每个提交只处理一个主题并只纳入相关文件」原则，建议拆分为 5 个独立可验证的迭代 PR/提交：

1. **阶段 1（共享底座与缺陷清零）**：新建 `dca-shared.css`、`dca-config-rules.ts`、`dca-schedule-picker.tsx`、`dca-opening-editor.tsx`、`dca-preset-ribbon.tsx`、`dca-config-composer.tsx`、`dca-metric-hint.tsx`；修复 `/dca-pools` 样式丢失、组合定投缺失周期子控件、`Rf = 0%` 硬编码。
2. **阶段 2（后端轻量聚合与全量导出）**：更新 `strategy_studio/application/use_cases/dca_pools.py` 增加 `summary` 字段及单测；新建 `dca-pool-insights.ts`（含 `fetchAllPoolRows`）。
3. **阶段 3（`/dca-pools` 易用性与看板重构）**：改造 `use-pool-workspace.tsx`（停用无效轮询、克隆微调、列密度、防抖）、`dca-pools-view.tsx`、`dca-pool-insights-band.tsx`、`dca-pool-columns.tsx`、`dca-pool-detail.tsx`、`dca-portfolio-view.tsx`、`dca-portfolio-presets.ts`。
4. **阶段 4（`/market-data/kline` 易用性与看板重构）**：改造 `dca-workspace.ts`（默认共享参数 + 滚动 4 子 Tab）、`dca-compact-bar.tsx`、`dca-diagnostic-strip.tsx`、`kline-panel-tabs.tsx`（显式大屏按钮）、`dca-history-panel.tsx`、`dca-account-analysis.tsx`、`dca-rolling-panel.tsx`、`dca-mode-comparison.tsx`、`dca-comparison-panel.tsx`、`dca-workspace-toolbar.tsx`，移除旧 `dca-quick-bar.tsx` 与 `dca-range-control.tsx`。
5. **阶段 5（跨页无损直达与全链路验收）**：落地 `dca-handoff.ts` 并打通 `dca-pools` ↔ `use-kline-route.ts` ↔ `use-dca-workspace.ts` 完整闭环，补齐单元测试与 Playwright 冒烟测试并完成双主题、多视口验收。

---

## 七、单元测试、构建与验收命令清单

### 7.1 后端单元测试（工作目录：`F:\dev\etf-strategy`）

```powershell
# 1. 新增股票池结果汇总单测
python -m pytest -q tests/应用层单测/test_dca_pool_results_summary.py

# 2. 全部定投相关后端单测（含 Web 接口契约、应用层与领域服务层）
python -m pytest -q tests/Web接口契约/test_api_dca_rolling.py tests/Web接口契约/test_api_smart_dca.py tests/Web接口契约/test_dca_pool_boundary.py tests/应用层单测/test_dca_pools.py tests/应用层单测/test_dca_pool_results_summary.py tests/服务层单测/test_*dca*.py

# 3. 后端全量非性能测试套件回归
python tools/run_unit_suite.py
```

### 7.2 前端单元测试与静态检查（工作目录：`F:\dev\etf-strategy\frontend`）

```powershell
# 1. 运行新增与修改的 DCA 前端单元测试
node --require ./scripts/register-unit-tests.cjs --test tests/unit/dca-config-rules.test.ts tests/unit/dca-handoff.test.ts tests/unit/dca-pool-insights.test.ts tests/unit/dca-portfolio-presets.test.ts tests/unit/dca-workspace.test.ts tests/unit/dca-panel-navigation.test.ts

# 2. 运行全部 DCA 前端单测
node --require ./scripts/register-unit-tests.cjs --test tests/unit/dca-*.test.ts

# 3. 运行全量前端单元测试
npm run test:unit

# 4. TypeScript 类型检查 + ESLint + 生产构建验证
npm run typecheck
npm run lint
npm run build
```

### 7.3 Playwright E2E 冒烟测试（工作目录：`F:\dev\etf-strategy\frontend`）

```powershell
# 1. 定向运行定投及 K 线相关冒烟测试（前置需已执行 npm run build 或服务已启动）
npx playwright test tests/smoke/dca-pools.spec.ts tests/smoke/dca-historical-backtest.spec.ts tests/smoke/dca-ux-flows.spec.ts tests/smoke/kline-view.spec.ts

# 2. 主题与响应式全路由回归（核对 cool-blue / classic-warm 双主题无样式缺失）
npx playwright test tests/smoke/themes.spec.ts

# 3. 完整冒烟套件（自动构建 + 全量执行）
npm run test:smoke
```

### 7.4 核心单元测试用例覆盖要求

| 测试文件 | 必测用例要点 |
|---|---|
| `tests/应用层单测/test_dca_pool_results_summary.py` | 历史/滚动两种模式的 `summary` 统计精度（偶数/奇数样本中位数、P25/P75、正收益占比、胜率 ≥80% 计数）；`top_performers` 与 `bottom_performers` 在样本不足 10 只时不重复；>120 只时散点抽样上限生效且保留极值；空筛选集返回 `valid_count=0` 且无除零异常；多币种计数 `currency_count`。 |
| `frontend/tests/unit/dca-config-rules.test.ts` | `ideal_amount` 强制清零费率/滑点/成交模式；`pool-*` 场景下 `base_amount=null` 拦截与回填；`opening_amount` 与 `opening_cost` 互斥清洗；`opening_return_pct <= -100` 校验阻断；`countCustomizedAdvancedFields` 精确计数；`formatDcaNaturalSummary` 文案正确性。 |
| `frontend/tests/unit/dca-handoff.test.ts` | 写入与消费往返一致；超过 10 分钟 TTL 返回 `null` 并清理；`expectedSymbol` 不匹配拒绝消费；`sessionStorage` 抛异常或 JSON 损坏时安全降级；超 16 条自动淘汰最旧条目。 |
| `frontend/tests/unit/dca-pool-insights.test.ts` | 无后端 `summary` 时前端降级聚合；排行图与散点图 option 仅含合法数值坐标；`fetchAllPoolRows` 多页拼接、进度回调、中途 `AbortSignal` 取消、分页报错中止。 |
| `frontend/tests/unit/dca-workspace.test.ts` | `sharedParameters=true` 时历史/滚动参数自动同步；切换为 `false` 后独立修改互不干扰；`applyDcaHandoff` 锁定区间并记录 `previousParameters`，`dismissDcaHandoff(true)` 完整还原。 |

### 7.5 人工与交互验收检查清单（DoD）

1. **直接访问 `/dca-pools`（未先打开 `/market-data/kline`）**：
   - 切到「组合定投」Tab，表单、按钮、权重条、KPI、风险网格、相关性热力矩阵均排版完整，无裸 HTML 退化。
   - 在组合定投中切换 `按天 / 每周一次 / 每周多次 / 每月一次`，对应买入日子控件均可正常选择并传入 `/api/dca-pools/portfolio-backtest` 请求体。
   - 测试 `InstrumentAutocomplete` 搜中文/代码、从股票池导入、一键等权、保存自定义组合并刷新页面复原。
2. **股票池历史与滚动工作流**：
   - 选任务下拉框可一眼区分日期区间、周期、金额与止盈标记；点「基于此任务微调」完整回填抽屉；点「用此参数跑滚动回测」一键切换。
   - 展开洞察带排行图与散点图，点击任意柱子/散点直接打开该股明细抽屉；在抽屉内直接切换 4 策略、滚动期限（含点击图表切换）、按 `[` / `]` 翻阅上下只标的。
   - 对超过 20 只标的的股票池点击「导出全部 CSV」，核对导出的 CSV 行数与全池/筛选总数一致。
   - 打开浏览器 DevTools Network 面板：终态任务或切至「组合定投」Tab 后，确认不再出现每 2s/4s 的 `/api/dca-pools/jobs` 无效轮询请求。
3. **跨页无损直达闭环**：
   - 从股票池历史结果行、明细抽屉、滚动极值窗口分别点击跳转 K 线：新页面自动打开对应定投面板、锁定相同起止日期、选中相同策略与全部参数（含止盈/已有持仓/Rf），展示还原横幅且「期末收益率」与股票池一致；点击「恢复本地记忆」后正常切回原参数。
4. **K 线定投配置与看板流畅度**：
   - 首屏修改周期/金额/止盈不超过 2 次点击；`DcaSettingsForm` L2 专业参数默认折叠并实时计数；滚动回测点「参数设置」直接展示表单（无二次点击）；显式点击顶栏放大按钮顺利切换 1200px 大屏阅读。
   - 历史「收益概览」点击诊断徽章原地展开/收起对应基准卡；「资金与亏损」3 子视图切换流畅；滚动回测 4 子 Tab（核心结论 / 收益与回本 / 风险与超额 / 极值与重放）完整覆盖原全部 11 板块功能无遗漏。
   - 设置 `risk_free_rate_pct = 2.5` 后，核对 K 线与股票池所有夏普/索提诺卡片及指标 Tooltip 均动态显示 `Rf = 2.5%`。
5. **双主题与多视口回归**：
   - 在 `cool-blue`（清爽蓝灰）与 `classic-warm`（经典暖白）两套主题下，分别检查 `1920×1080`、`1280×800`、`768×1024`、`390×844` 四个视口无水平溢出、无文字截断、对比度清晰。
