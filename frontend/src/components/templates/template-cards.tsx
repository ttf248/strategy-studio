"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";


import { IntentLink } from "@/components/intent-link";
import { CalendarOutlined, CopyOutlined, DeleteOutlined, EditOutlined, FileTextOutlined, PlayCircleOutlined } from "@ant-design/icons";
import { Button, Popconfirm } from "antd";


import type { StrategyTemplate } from "@/lib/api-types/research";


// 模板库单卡渲染：原本内联在 <aside className="ts-library-panel"> 里 ~100 行，
// 抽出成独立组件供分组列表与未来折叠 / 主备卡视觉复用。
export type TemplateLibraryCardProps = {
  template: StrategyTemplate;
  isFocused: boolean;
  reportCount: number;
  status: { tone: "tone-brand"; label: string } | null;
  deleteDescription: string;
  launchHref: string;
  onFocus: () => void;
  onEdit: () => void;
  onCopy: () => void;
  onDelete: () => void;
  deleting: boolean;
  // 该组中的"主卡"标记：默认模板上提为主卡，inline 加 brand 左 border
  // 与 brand-soft 浅底，让"默认"语义在视觉上不再与副本平级。
  isMain?: boolean;
};

export function TemplateLibraryCard({
  template,
  isFocused,
  reportCount,
  status,
  deleteDescription,
  launchHref,
  onFocus,
  onEdit,
  onCopy,
  onDelete,
  deleting,
  isMain,
}: TemplateLibraryCardProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  return (
    <article
      className={`ts-library-card${isFocused ? " is-active" : ""}${isMain ? " is-main" : ""}`}
      style={isMain ? {
        borderLeft: "3px solid var(--brand)",
        background: "var(--brand-soft)",
      } : undefined}
    >
      <button
        type="button"
        className="ts-library-card-main action-button-reset"
        onClick={onFocus}
      >
        <div className="ts-library-card-head">
          <strong>{template.template_name}</strong>
          {status ? (
            <span className={`tag-pill ${status.tone}`}>{status.label}</span>
          ) : null}
        </div>
        {/* 策略 / 周期 / 执行口径 三个 ts-pill-mini 与 template_key 长字符串
            与中卡焦点摘要 / 备注区信息重复，省略以减少单卡视觉密度；研究员
            点入模板即可在右侧中卡看到完整上下文。 */}
        <div className="ts-library-card-meta">
          <span>
            <FileTextOutlined />
            {isModuleEnabled("reports") && reportCount > 0 ? `${reportCount} 份报告` : `并行 ${template.jobs} 组任务`}
          </span>
          <span>
            <CalendarOutlined />
            更新 {template.updated_at.slice(0, 10)}
          </span>
        </div>
      </button>
      <div className="ts-library-card-actions-overlay" aria-label={`${template.template_name} 快捷操作`}>
        <Button
          size="small"
          type="text"
          icon={<EditOutlined />}
          onClick={onEdit}
          aria-label="编辑模板"
          title="编辑模板"
        />
        <Button
          size="small"
          type="text"
          icon={<CopyOutlined />}
          onClick={onCopy}
          aria-label="复制模板"
          title="复制模板"
        />
        {isModuleEnabled("backtests") && <IntentLink href={launchHref} aria-label="应用于实验" title="应用于实验">
          <Button size="small" type="text" icon={<PlayCircleOutlined />} />
        </IntentLink>}
        <Popconfirm
          title={`确认删除模板 “${template.template_name}”?`}
          description={deleteDescription}
          okText="删除"
          cancelText="取消"
          okButtonProps={{ danger: true, disabled: template.is_default }}
          onConfirm={onDelete}
        >
          <Button
            size="small"
            type="text"
            danger
            icon={<DeleteOutlined />}
            disabled={deleting || template.is_default}
            aria-label="删除模板"
            title="删除模板"
          />
        </Popconfirm>
      </div>
    </article>
  );
}

// 模板库"副本"紧凑行：同组非默认模板用单行紧凑布局，差异化于主卡。
// 默认折叠在主卡下方，避免 15 张同型卡片纵列压迫视觉。
export type TemplateLibraryCopyRowProps = {
  template: StrategyTemplate;
  isFocused: boolean;
  status: { tone: "tone-brand"; label: string } | null;
  reportCount: number;
  onFocus: () => void;
  onEdit: () => void;
  onCopy: () => void;
  onDelete: () => void;
  deleting: boolean;
};

export function TemplateLibraryCopyRow({
  template,
  isFocused,
  status,
  reportCount,
  onFocus,
  onEdit,
  onCopy,
  onDelete,
  deleting,
}: TemplateLibraryCopyRowProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  return (
    <div
      className={`ts-library-copy-row${isFocused ? " is-active" : ""}`}
      role="button"
      tabIndex={0}
      onClick={onFocus}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onFocus();
        }
      }}
    >
      <span className="ts-library-copy-name">
        {template.template_name}
      </span>
      {status ? (
        <span className={`tag-pill ${status.tone}`}>{status.label}</span>
      ) : null}
      <span className="ts-library-copy-meta">
        {isModuleEnabled("reports") && reportCount > 0 ? `${reportCount} 份报告` : `${template.jobs} 组任务`}
      </span>
      <span className="ts-library-copy-actions">
        <Button
          size="small"
          type="text"
          icon={<EditOutlined />}
          onClick={(event) => {
            event.stopPropagation();
            onEdit();
          }}
          aria-label="编辑模板"
          title="编辑模板"
        />
        <Button
          size="small"
          type="text"
          icon={<CopyOutlined />}
          onClick={(event) => {
            event.stopPropagation();
            onCopy();
          }}
          aria-label="复制模板"
          title="复制模板"
        />
        <Popconfirm
          title={`确认删除模板 “${template.template_name}”?`}
          description="非默认副本删除前请确认无报告引用。"
          okText="删除"
          cancelText="取消"
          okButtonProps={{ danger: true, disabled: template.is_default }}
          onConfirm={(event) => {
            event?.stopPropagation?.();
            onDelete();
          }}
        >
          <Button
            size="small"
            type="text"
            danger
            icon={<DeleteOutlined />}
            disabled={deleting || template.is_default}
            onClick={(event) => event.stopPropagation()}
            aria-label="删除模板"
            title="删除模板"
          />
        </Popconfirm>
      </span>
    </div>
  );
}
