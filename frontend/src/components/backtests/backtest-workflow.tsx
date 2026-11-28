"use client";

/**
 * 回测实验页顶部横向流程指示器。
 *
 * 设计取舍：
 * - 取代原先散落在"配置实验"和"运行记录"两个 section 里的 Step 1/2/3/4 小标签，
 *   把"选合约 → 选策略/模板 → 执行配置 → 跟踪运行"串联成一条主线，让用户一眼
 *   看出当前在哪个阶段、前面是否完成、后面还差什么。
 * - 单标的模式用四节点（① 选合约与周期 ② 选策略与模板 ③ 执行配置 ④ 跟踪运行）；
 *   批量模式把第 1 步并入"选市场 / 标的池"，节点收为三个。
 * - 节点状态：已完成 = 实心品牌色 + 勾；当前步骤 = 描边品牌色 + 序号；待开始 = 灰底。
 *   节点之间用横线连接，已完成段染品牌色，未完成段灰底。
 * - 只做只读展示，不承载交互；用户点击节点不会触发跳转，由上层按需监听。
 */

import { CheckOutlined } from "@ant-design/icons";

export type BacktestWorkflowStatus = "done" | "current" | "pending";

export type BacktestWorkflowStep = {
  /** 节点唯一 id，便于父组件按需 highlight 当前节点。 */
  key: string;
  /** 主标题（必填）。 */
  label: string;
  /** 副标题：可填写已完成/当前的上下文摘要，例如"网格 · 15m · 1810.HK"。 */
  hint?: string;
  /** 节点状态。 */
  status: BacktestWorkflowStatus;
};

type BacktestWorkflowProps = {
  /** 步骤数组，渲染顺序与数组顺序一致。 */
  steps: BacktestWorkflowStep[];
  /** 节点总宽度约束：单 / 批量模式分别传不同的列数。 */
  columns?: 3 | 4;
  /** 容器额外 class。 */
  className?: string;
};

export function BacktestWorkflow({ steps, columns, className }: BacktestWorkflowProps) {
  // 默认列数取步骤数与 columns 之中较大者；columns 未传时由 CSS 控制响应式。
  const columnHint = columns ?? (steps.length >= 4 ? 4 : 3);
  return (
    <ol
      className={`bt-workflow${className ? ` ${className}` : ""}`}
      data-columns={columnHint}
      aria-label="回测流程指示"
    >
      {steps.map((step, index) => {
        const isLast = index === steps.length - 1;
        return (
          <li
            key={step.key}
            className={`bt-workflow-node is-${step.status}`}
            aria-current={step.status === "current" ? "step" : undefined}
          >
            <span className="bt-workflow-marker" aria-hidden="true">
              {step.status === "done" ? <CheckOutlined /> : <span>{index + 1}</span>}
            </span>
            <div className="bt-workflow-copy">
              <strong>{step.label}</strong>
              {step.hint ? <span>{step.hint}</span> : null}
            </div>
            {!isLast ? <span className="bt-workflow-connector" aria-hidden="true" /> : null}
          </li>
        );
      })}
    </ol>
  );
}
