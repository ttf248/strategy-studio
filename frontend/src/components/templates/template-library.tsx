"use client";


import { executionProfileLabel } from "@/components/templates/template-model";

import { DownOutlined, FieldTimeOutlined, ThunderboltOutlined } from "@ant-design/icons";

import { type ReactNode } from "react";

import type { StrategyTemplate } from "@/lib/api-types/research";
import { strategyLabel } from "@/lib/strategy-template-config";


// 模板库分组容器：渲染分组标题 + 主卡 + 可折叠副本区。
export type TemplateLibraryGroupProps = {
  groupKey: string;
  label: string;
  count: number;
  main: ReactNode;
  copies: ReactNode;
  copiesVisible: boolean;
  copiesCount: number;
  onToggleCopies: () => void;
};

export function TemplateLibraryGroup({
  groupKey,
  label,
  count,
  main,
  copies,
  copiesVisible,
  copiesCount,
  onToggleCopies,
}: TemplateLibraryGroupProps) {
  return (
    <section
      key={groupKey}
      className="ts-library-group"
      aria-label={`${label} 模板分组`}
    >
      <header className="ts-library-group-head">
        <strong>{label}</strong>
        <span className="ts-library-group-count">{count}</span>
      </header>
      <div className="ts-library-group-list">
        {main}
        {copiesCount > 0 ? (
          <>
            {copiesVisible ? (
              <div className="ts-library-copies">{copies}</div>
            ) : null}
            <button
              type="button"
              className="ts-library-toggle-copies action-button-reset"
              onClick={onToggleCopies}
              aria-expanded={copiesVisible}
              aria-controls={`${groupKey}-copies`}
            >
              <DownOutlined className={`ts-copy-toggle-icon${copiesVisible ? " is-open" : ""}`} />
              {copiesVisible
                ? `收起 ${copiesCount} 个副本`
                : `展开 ${copiesCount} 个副本`}
            </button>
          </>
        ) : null}
      </div>
    </section>
  );
}

// 独立成行的"当前焦点"摘要带：用与库卡片相同的 mini pill 语言
// 展示焦点模板的策略 / 周期 / 成交口径，让用户在工作台任何位置
// 都能快速识别正在查看的模板。没有焦点时显示空态提示。
export type TemplateFocusBandProps = {
  focusedTemplate: StrategyTemplate | null;
};

export function TemplateFocusBand({ focusedTemplate }: TemplateFocusBandProps) {
  if (!focusedTemplate) {
    return (
      <section className="ts-focus-band" aria-label="当前焦点模板">
        <span className="ts-focus-band-label">当前焦点</span>
        <span className="ts-focus-band-empty">尚未选择焦点模板</span>
      </section>
    );
  }
  return (
    <section className="ts-focus-band" aria-label="当前焦点模板">
      <span className="ts-focus-band-label">当前焦点</span>
      <strong className="ts-focus-band-value">{focusedTemplate.template_name}</strong>
      <span className="ts-pill-mini" title="策略">{strategyLabel(focusedTemplate.strategy_kind)}</span>
      <span className="ts-pill-mini" title="周期">
        <FieldTimeOutlined />
        {focusedTemplate.interval}
      </span>
      <span className="ts-pill-mini" title="执行口径">
        <ThunderboltOutlined />
        {executionProfileLabel(focusedTemplate.execution_profile)}
      </span>
    </section>
  );
}
