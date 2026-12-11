import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { IntentLink } from "@/components/intent-link";
import {
  ExportOutlined,
  LineChartOutlined,
  ReloadOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import { memo } from "react";
import {
  buildReportResearchHrefs,
  decisionSummary,
  decisionTitle,
  formatSigned,
  readNumberMetric,
} from "@/lib/report-detail-format";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";
import { strategyLabel } from "@/lib/strategy-template-config";
import type { ReportDetail } from "@/lib/api-types/research";

type DecisionRailGuidesProps = {
  report: ReportDetail;
  netReturn: number;
  maxDrawdown: number;
  closedTrades: number;
  compareHref: string;
};

export function DecisionRailGuidesImpl({ report, netReturn, maxDrawdown, closedTrades, compareHref }: DecisionRailGuidesProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const validation = report.summary_metrics.validation ?? {};
  const vsBuyHold = readNumberMetric(validation, "StrategyVsBuyHold", "GridVsBuyHold");
  const winRate = readNumberMetric(validation, "WinRatePct");
  const decision = decisionSummary({ netReturn, maxDrawdown, closedTrades, vsBuyHold });
  const rerunHref = buildBacktestLaunchHref({
    symbol: report.symbol,
    interval: report.interval,
    strategyKind: report.strategy_kind,
  });
  const researchHrefs = buildReportResearchHrefs(report);
  const actionTone = closedTrades === 0
    ? "先确认触发"
    : netReturn > 0 && maxDrawdown <= 8
      ? "进入对比"
      : netReturn > 0
        ? "压低回撤"
        : "换样本复测";
  const benchmarkText = vsBuyHold === null
    ? "缺少买入持有基准，先和同标的报告横向比较。"
    : `相对买入持有 ${formatSigned(vsBuyHold)}，${vsBuyHold >= 0 ? "已形成超额收益" : "暂未跑赢基准"}。`;
  const tradeText = closedTrades === 0
    ? "本次没有成交，单看收益和曲线都不足以下结论。"
    : `完成 ${closedTrades} 笔交易${winRate === null ? "" : `，胜率 ${winRate.toFixed(2)}%`}，下一步要看这些交易是否集中在少数行情。`;
  const quickActions = [
    {
      key: "compare",
      icon: <ExportOutlined />,
      title: "带入对比区继续判断",
      description: "把当前报告和其它样本放进同一对比区，直接确认排位和差距。",
      href: compareHref,
    },
    {
      key: "overlay",
      icon: <LineChartOutlined />,
      title: isModuleEnabled("macro_data") ? "回到联立观察" : "查看价格 K 线",
      description: isModuleEnabled("macro_data") ? "结合价格与宏观环境核对成交。" : "结合价格走势核对成交。",
      href: isModuleEnabled("macro_data") ? researchHrefs.overlayHref : researchHrefs.priceHref,
    },
    {
      key: "rerun",
      icon: <ReloadOutlined />,
      title: "按当前配置重跑",
      description: "沿用当前标的、周期和策略种类，再补一份同条件样本。",
      href: rerunHref,
    },
    {
      key: "reports",
      icon: <UnorderedListOutlined />,
      title: "回到结果库",
      description: "返回报告中心继续筛选、命名和补充横向对照。",
      href: "/reports",
    },
  ] as const;
  const steps = [
    {
      label: "先下结论",
      value: decisionTitle(netReturn, maxDrawdown, closedTrades),
      description: decision.description,
    },
    {
      label: "再找参照",
      value: benchmarkText,
      description: "不要只看单份报告，至少和同标的、同周期的其它结果并排判断。",
    },
    {
      label: "最后看交易",
      value: tradeText,
      description: "成交数量决定这份报告是可复盘样本，还是仅能作为触发条件诊断。",
    },
  ];

  return (
    <section className="section-card rd-rail-card rd-decision-card" aria-label="报告复盘动作">
      <header className="rd-rail-head">
        <div className="rd-rail-heading-stack">
          <span className="rd-rail-kicker">快速操作</span>
          <h3 className="rd-rail-title">复盘动作</h3>
        </div>
        <span className="tag-pill tone-info">{actionTone}</span>
      </header>
      <div className="rd-rail-body">
        <div className="rd-decision-summary">
          <span>{strategyLabel(report.strategy_kind)} · {report.interval}</span>
          <strong>{decision.title}</strong>
          <p>{closedTrades === 0 ? "当前首要任务是让策略产生有效成交。" : `验证收益 ${formatSigned(netReturn)}%，最大回撤 ${maxDrawdown.toFixed(2)}%。`}</p>
        </div>

        <div className="rd-action-panel">
          {quickActions.filter((action) => action.key !== "rerun" || isModuleEnabled("backtests")).map((action) => (
            <IntentLink key={action.key} className="rd-action-entry" href={action.href}>
              <span className="rd-action-entry-icon">{action.icon}</span>
              <span className="rd-action-entry-body">
                <strong>{action.title}</strong>
                <small>{action.description}</small>
              </span>
            </IntentLink>
          ))}
        </div>

        <div className="rd-decision-steps">
          {steps.map((step) => (
            <article key={step.label} className="rd-decision-step">
              <span>{step.label}</span>
              <strong>{step.value}</strong>
              <p>{step.description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染。DecisionRailGuides 内部调 5 个 helper
// (decisionSummary / decisionTitle / buildReportResearchHrefs /
// readNumberMetric / buildBacktestLaunchHref) + 多次 formatSigned。
// 5 个 props 都是稳定引用；prop 没变就跳过整个函数体。
export const DecisionRailGuides = memo(DecisionRailGuidesImpl);
