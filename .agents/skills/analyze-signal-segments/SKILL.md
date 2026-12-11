---
name: analyze-signal-segments
description: 从 Strategy Studio 采集指定合约与信号的全历史和所选范围数据，逐段核对同期基准、公司事件、行业与宏观证据，生成有引用的信号胜率和盈亏归因 Markdown 报告。用于复盘闭环信号段、解释信号盈亏和对照 K 线区间。
---

# 信号段归因分析

## 收集范围

从用户给出的合约代码、K 线 URL 或上下文取得 `symbol` 和至少一个 `signal_key`。范围可为单年、年份区间或精确日期区间，省略时使用全历史。结果同时保留全历史基线和所选范围。

## 采集、归因与验收

1. 在项目根目录检查 API `/health`。已有健康服务可直接复用。需要启动时使用 [.vscode 的 Server 后端配置](../../../.vscode/launch.json)，或按同一配置选择 Python 解释器与服务参数。
2. 阅读 [接口参考](references/api-contracts.md)，在系统临时目录保存采集 JSON。对多个信号重复传 `--signal-key`，范围参数按所选区间填写。

   ```powershell
   python .agents/skills/analyze-signal-segments/scripts/collect_signal_analysis_data.py --symbol 1810.HK --signal-key ema_cross_20_100 --year 2025 --output <临时目录>/signal-data.json
   ```

3. 对照 JSON 的 `all_history`、`analysis_scope`、`segments`、`analysis_metrics` 和警告。若版本在分页期间变化，需重新采集。所选范围无信号段时也输出报告，说明按开仓日期计入，并记录覆盖情况。
4. 阅读 [归因与报告框架](references/analysis-framework.md)。按开仓时间逐段联网核对公司公告、财务、板块、同期市场和相关宏观证据。完整覆盖包括亏损段和进行中段。大量记录按不重叠范围分批，保留每段各自的解释和证据。
5. 按要求写 Markdown。未指定路径时使用 `outputs/signal-analysis/<symbol>-<signal-key>-<scope>.md`。用下列命令验证全部 ID、必需章节及引用，修复问题后交付。

   ```powershell
   python .agents/skills/analyze-signal-segments/scripts/validate_signal_report.py --data <临时目录>/signal-data.json --report <报告路径>
   ```

胜负采用 `direction_return`；标的原始涨跌保留为 `since_ret`。沪深 300 ETF `510300.SS` 是系统基准，比较多空时按方向调整。进行中段按最近可用日盯市，财务证据以当时已公告的信息为准。报告明确样本量、置信度、证据不足处与研究局限。
