# K 线副图管理与键盘交互

`/market-data/kline` 支持对主图之外的各类副图进行独立显隐管理，帮助用户在有限屏幕高度内聚焦主图 K 线或按需展开多组指标与定投收益视图。核心状态管理实现见 [kline-pane-visibility.ts](../frontend/src/lib/kline-pane-visibility.ts) 与 [kline-pane-controls.tsx](../frontend/src/components/market-data/kline-pane-controls.tsx)。

## 副图管理入口与可用范围

- **工具栏入口**：在 K 线工具栏点击 `副图 N ▾`（`aria-label="管理副图"`）打开浮层，顶部展示「已显示 / 总可用数」，并提示「关闭仅收起图表，指标与研究参数保留」。
- **逐项与批量操作**：浮层内支持通过复选框逐一显示/隐藏当前可用副图，底部提供「关闭全部副图」与「显示全部副图」一键操作（仅作用于当前上下文中的可用副图）。
- **就地关闭与焦点恢复**：成交量副图、各后端指标副图卡片以及定投/情景收益副图标题右侧均带有独立 `×` 关闭按钮。点击关闭后，键盘焦点自动回到工具栏的 `副图 N ▾` 按钮，便于无障碍与纯键盘继续操作。
- **主图不可关闭**：主图蜡烛/面积区域（`candle_pane`）始终保留；隐藏副图后主图自动扩展高度，原有缩放区间、十字光标、交易标记及研究参数全部保持不变。

### 受管理的 8 个副图 Key（`KLINE_PANE_KEYS`）

| 副图 Key | 界面名称 | 呈现方式与可用条件 |
| --- | --- | --- |
| `volume` | 成交量 | 始终可用；KLineCharts 原生副图（`volume_pane`） |
| `macd` | MACD | 选择包含 MACD 的后端指标模板时可用；SVG 副图卡片 |
| `atr` | ATR | 选择包含 ATR 的后端指标模板时可用；SVG 副图卡片 |
| `rsi` | RSI | 选择包含 RSI 的后端指标模板时可用；SVG 副图卡片 |
| `stochastic` | KDJ / 随机指标 | 选择包含 Stochastic 的后端指标模板时可用；SVG 副图卡片 |
| `volume_ma` | 成交量均线 | 选择包含 Volume MA 的后端指标模板时可用；SVG 副图卡片 |
| `obv` | OBV | 选择包含 OBV 的后端指标模板时可用；SVG 副图卡片 |
| `dca-profit` | 定投收益 / 情景收益 | 日线模式且已激活历史定投或持仓情景研究时可用；KLineCharts 原生副图（`STUDIO_DCA_PROFIT`）+ 收益叠层 |

> 主图叠加层（SMA、EMA、BOLL、宏观视图与「盈利窗口」回本线/盈亏时间带）由各自独立开关控制，不在副图列表内。

## 浏览器持久化与同步

- **存储键**：`strategy-studio.kline-panes.v1`（`localStorage`）。
- **只存隐藏列表**：为确保未来新增指标副图默认可见，本地仅以规范排序后的 JSON 数组保存「已隐藏的副图 Key」。
- **跨标签与隐私模式兼容**：通过 `useSyncExternalStore` 监听自定义事件 `studio:kline-panes-change` 与 `window.storage` 实现同源多标签即时同步；隐私浏览模式无法写入 `localStorage` 时自动回退到内存态，不阻断页面交互。
- **跨上下文保留**：切换合约、周期或指标模板时，系统沿用同一份隐藏偏好。

## `Escape` 逐层关闭约定

K 线工作区对 `Escape` 按键实施严格的**由内向外、每次只关闭最顶层一层**策略，避免一次按键误退出全屏或丢失研究面板：

1. **原生 `<select>` 与已展开的 Ant Design 下拉框**：优先交由表单控件自身处理关闭。
2. **工具栏弹层与下拉菜单（`KlinePopover` / `KlineDropdown`）**：由模块级 LIFO 栈 `openSettingsLayers` 管理（覆盖副图管理、时间范围、画线工具、紧凑设置等），在捕获阶段仅关闭栈顶弹层并将焦点还原至触发按钮。
3. **图内定投交易标记弹层与退出估值点选中态**：捕获阶段关闭已固定的交易明细气泡或取消选中的退出估值点。
4. **右侧定投研究面板**：冒泡阶段在无打开弹层时关闭研究抽屉。
5. **页内图表全屏**：仅当研究面板、数据浮层、设置项与工具栏弹层均已关闭时，退出全屏模式。

相关前端回归覆盖位于 [frontend/tests/smoke/kline-view.spec.ts](../frontend/tests/smoke/kline-view.spec.ts)。
