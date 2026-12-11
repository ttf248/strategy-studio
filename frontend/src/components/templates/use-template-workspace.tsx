"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { TemplateLibraryCard, TemplateLibraryCopyRow } from "@/components/templates/template-cards";


import { type TemplateFormValues, stringifyJsonObject, parseJsonObjectText, buildParameterFieldValues, buildParameterSpaceFromForm, compareTemplateSort, normalizeSearch, buildParameterRows, inferLibraryFilterMatch, inferTemplateStatus, groupTemplatesByStrategyInterval, buildRiskRows, buildSuitableSymbols } from "@/components/templates/template-model";


import { Form, message } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiFetchSafe } from "@/lib/api";
import type { TemplateReportContext, StrategyTemplate, TemplateDeleteResult, TemplateRevision } from "@/lib/api-types/research";
import { buildDefaultParameterSpace, strategyLabel } from "@/lib/strategy-template-config";


import { buildBacktestLaunchHref } from "@/lib/beginner-presets";
import { fuzzyMatch } from "@/lib/fuzzy-search";

export function useTemplateWorkspace() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const reportsEnabled = isModuleEnabled("reports");
  const [form] = Form.useForm<TemplateFormValues>();
  const watchedDrawerStrategy = Form.useWatch("strategy_kind", form) ?? "grid";
  const watchedDrawerInterval = Form.useWatch("interval", form) ?? "15m";
  const [templates, setTemplates] = useState<StrategyTemplate[]>([]);
  const [reports, setReports] = useState<TemplateReportContext[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialError, setPartialError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingTemplate, setEditingTemplate] = useState<StrategyTemplate | null>(null);
  const [editorMode, setEditorMode] = useState<"create" | "edit" | "copy">("create");
  const [showOnlyCustom, setShowOnlyCustom] = useState(false);
  // 分组副本折叠状态：key = `${strategy_kind}::${interval}`。
  // 默认全部折叠，避免每组都把 5+ 张副本卡片全部展开导致左侧密度爆炸。
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set());
  const [searchKeyword, setSearchKeyword] = useState("");
  const [focusedTemplateId, setFocusedTemplateId] = useState<number | null>(null);
  const [secondaryDataEnabled, setSecondaryDataEnabled] = useState(false);
  const [messageApi, contextHolder] = message.useMessage();

  async function loadTemplates(showSpinner: boolean = true) {
    if (showSpinner) setLoading(true);
    const templatesResult = await apiFetchSafe<StrategyTemplate[]>("/api/templates");
    if (templatesResult.ok) {
      setTemplates(templatesResult.data);
      setLoadError(null);
    } else {
      setLoadError(templatesResult.error.message);
    }
    setLoading(false);
  }

  const loadTemplateReports = useCallback(async () => {
    if (!reportsEnabled) return;
    const reportsResult = await apiFetchSafe<TemplateReportContext[]>("/api/templates/report-context");
    if (reportsResult.ok) {
      setReports(reportsResult.data);
      setPartialError(null);
    } else {
      setReports([]);
      setPartialError(`模板使用报告读取失败：${reportsResult.error.message}`);
    }
  }, [reportsEnabled]);
  const enableSecondaryData = useCallback(() => setSecondaryDataEnabled(true), []);
  useEffect(() => {
    if (secondaryDataEnabled) return;
    const timer = window.setTimeout(() => setSecondaryDataEnabled(true), 1500);
    return () => window.clearTimeout(timer);
  }, [secondaryDataEnabled]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadTemplates();
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!secondaryDataEnabled || !reportsEnabled) return;
    const timer = setTimeout(() => {
      void loadTemplateReports();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadTemplateReports, reportsEnabled, secondaryDataEnabled]);

  // 把"每个模板 × reports.filter()"的 N×M 模式换成两段 O(N+M)：
  // 第 1 段按 (strategy_kind, interval) 嵌套 Map 聚合 reports 计数（O(M)）；
  // 第 2 段给每个模板 O(1) Map.get（O(N)）。
  // 原写法 templates.length × reports.filter() ≈ N×M 次比较 + N 个临时数组。
  const reportCountByTemplateHint = useMemo(() => {
    const countByPair = new Map<string, Map<string, number>>();
    for (const report of reports) {
      let inner = countByPair.get(report.strategy_kind);
      if (!inner) {
        inner = new Map();
        countByPair.set(report.strategy_kind, inner);
      }
      inner.set(report.interval, (inner.get(report.interval) ?? 0) + 1);
    }
    const map = new Map<number, number>();
    for (const template of templates) {
      map.set(template.id, countByPair.get(template.strategy_kind)?.get(template.interval) ?? 0);
    }
    return map;
  }, [reports, templates]);

  const filteredTemplates = useMemo(() => {
    const keyword = normalizeSearch(searchKeyword);
    return templates
      .filter((item) => {
        if (!inferLibraryFilterMatch(item, showOnlyCustom)) return false;
        if (!keyword) return true;
        return fuzzyMatch(
          keyword,
          item.template_name,
          item.template_key,
          item.description,
          item.strategy_kind,
          strategyLabel(item.strategy_kind),
        );
      })
      .sort(compareTemplateSort);
  }, [searchKeyword, showOnlyCustom, templates]);

  // 把过滤后的模板按 (策略 × 周期) 分组，供左侧列表分组渲染。
  const groupedTemplates = useMemo(
    () => groupTemplatesByStrategyInterval(filteredTemplates),
    [filteredTemplates],
  );

  // 主卡 / 副本行的 props 计算：deleteDescription 与 launchHref 都被
  // TemplateLibraryCard / TemplateLibraryCopyRow 复用，集中计算避免
  // JSX 内联表达式膨胀。
  function buildTemplatePresentation(template: StrategyTemplate) {
    const reportCount = reportCountByTemplateHint.get(template.id) ?? 0;
    const status = inferTemplateStatus(template);
    const deleteDescription = template.is_default
      ? "默认模板不可删除，请先取消默认标记。"
      : (() => {
          const refs = findInferredReferences(template);
          if (refs.length === 0) {
            return "未发现同策略同周期的报告引用；后端会在 DELETE 时再校验硬引用。";
          }
          const preview = refs
            .slice(0, 5)
            .map((report) => `#${report.id} ${report.report_name || report.symbol || ""}`.trim())
            .filter(Boolean);
          const more = refs.length > 5 ? ` 等 ${refs.length} 份` : "";
          return `可能影响以下同策略同周期的报告（推断）：${preview.join("、")}${more}。后端会再次校验硬引用。`;
        })();
    const launchHref = buildBacktestLaunchHref({
      interval: template.interval,
      strategyKind: template.strategy_kind,
      templateId: template.id,
    });
    return { reportCount, status, deleteDescription, launchHref };
  }

  function renderTemplateMainCard(template: StrategyTemplate) {
    const { reportCount, status, deleteDescription, launchHref } = buildTemplatePresentation(template);
    return (
      <TemplateLibraryCard
        key={template.id}
        template={template}
        isFocused={focusedTemplate?.id === template.id}
        reportCount={reportCount}
        status={status}
        deleteDescription={deleteDescription}
        launchHref={launchHref}
        onFocus={() => setFocusedTemplateId(template.id)}
        onEdit={() => openEditEditor(template)}
        onCopy={() => openCreateEditor(template)}
        onDelete={() => void handleDeleteTemplate(template)}
        deleting={deletingTemplateId === template.id}
        isMain
      />
    );
  }

  function renderTemplateCopyRow(template: StrategyTemplate) {
    const { reportCount, status } = buildTemplatePresentation(template);
    return (
      <TemplateLibraryCopyRow
        key={template.id}
        template={template}
        isFocused={focusedTemplate?.id === template.id}
        status={status}
        reportCount={reportCount}
        onFocus={() => setFocusedTemplateId(template.id)}
        onEdit={() => openEditEditor(template)}
        onCopy={() => openCreateEditor(template)}
        onDelete={() => void handleDeleteTemplate(template)}
        deleting={deletingTemplateId === template.id}
      />
    );
  }

  const focusedTemplate =
    filteredTemplates.find((item) => item.id === focusedTemplateId) ??
    templates.find((item) => item.id === focusedTemplateId) ??
    filteredTemplates[0] ??
    [...templates].sort(compareTemplateSort)[0] ??
    null;

  const activeCount = templates.filter((item) => item.is_active).length;
  const defaultCount = templates.filter((item) => item.is_default).length;
  const highUseCount = useMemo(
    () =>
      templates.filter((item) => {
        const reportCount = reportCountByTemplateHint.get(item.id) ?? 0;
        return reportCount >= 2 || item.jobs >= 2;
      }).length,
    [reportCountByTemplateHint, templates],
  );
  const parameterRows = buildParameterRows(focusedTemplate);
  const recentReports = focusedTemplate
    ? reports
      .filter((item) => item.strategy_kind === focusedTemplate.strategy_kind && item.interval === focusedTemplate.interval)
      .sort((left, right) => right.created_at.localeCompare(left.created_at))
      .slice(0, 4)
    : [];
  const riskRows = buildRiskRows(focusedTemplate);
  const suitableSymbols = buildSuitableSymbols(reports, focusedTemplate);
  const templateFocusHeadline = focusedTemplate
    ? `${focusedTemplate.template_name} · ${strategyLabel(focusedTemplate.strategy_kind)}`
    : activeCount > 0
      ? "已有可用模板"
      : "当前没有可直接用于回测的模板";
  // 4 个统计数字（总数 / 已启用 / 默认 / 高频）原渲染在中间 TemplateStatStrip，
  // 视觉上像核心菜单 tab bar 但与中卡详情无任何关联，语义错位。本任务把
  // 4 个数字并入 hero meta 单行排版，stat strip 退出主舞台。
  const heroStatsLine = `共 ${templates.length} 份模板 · 已启用 ${activeCount} 份 · 默认 ${defaultCount} 份 · 高频 ${highUseCount} 份`;
  const heroMetaText = focusedTemplate
    ? `当前模板库${heroStatsLine}。当前焦点是 ${templateFocusHeadline}。`
    : `当前模板库${heroStatsLine}。`;

  // 模板编辑舞台的初值快照：openCreateEditor / openEditEditor 仅切换
  // editorOpen、editorMode 与 editingTemplate 并把初值写入 ref，初值的
  // setFieldsValue 由 useEffect 在 editorOpen 变 true 时执行；模板舞台
  // 是条件渲染（{editorOpen ? <TemplateEditorStage/> : ...}），原写法
  // 在 Form 未挂载时同步 setFieldsValue 必触发 antd 的 useForm 警告。
  // 用 ref 持有快照避免外部状态变化时把用户输入覆盖。
  const editorDraftRef = useRef<TemplateFormValues | null>(null);
  useEffect(() => {
    if (!editorOpen) return;
    const draft = editorDraftRef.current;
    if (!draft) return;
    form.resetFields();
    form.setFieldsValue(draft);
  }, [editorOpen, form]);

  function openCreateEditor(copyFrom?: StrategyTemplate | null) {
    setEditorMode(copyFrom ? "copy" : "create");
    setEditingTemplate(copyFrom ?? null);
    const source = copyFrom ?? null;
    const strategyKind = source?.strategy_kind ?? "grid";
    const interval = source?.interval ?? "15m";
    const parameterSpace = source?.parameter_space_json ?? buildDefaultParameterSpace(strategyKind, interval);
    editorDraftRef.current = {
      template_key: source ? `${source.template_key}-copy` : undefined,
      template_name: source ? `${source.template_name}_副本` : undefined,
      strategy_kind: strategyKind,
      interval,
      execution_profile: source?.execution_profile ?? "realistic",
      validation_start: source?.validation_start || undefined,
      validation_end: source?.validation_end || undefined,
      lookback_days: source?.lookback_days ?? undefined,
      validation_ratio: source?.validation_ratio ?? 0.25,
      jobs: source?.jobs ?? 1,
      description: source?.description ?? "",
      is_active: source?.is_active ?? true,
      is_default: false,
      parameter_space_values: buildParameterFieldValues(strategyKind, parameterSpace),
      parameter_space_json_text: stringifyJsonObject(parameterSpace),
      execution_overrides_json_text: stringifyJsonObject(source?.execution_overrides_json ?? {}),
    };
    setEditorOpen(true);
  }

  function openEditEditor(template: StrategyTemplate) {
    setEditorMode("edit");
    setEditingTemplate(template);
    const parameterSpace = template.parameter_space_json ?? {};
    editorDraftRef.current = {
      template_key: template.template_key,
      template_name: template.template_name,
      strategy_kind: template.strategy_kind,
      interval: template.interval,
      execution_profile: template.execution_profile,
      validation_start: template.validation_start || undefined,
      validation_end: template.validation_end || undefined,
      lookback_days: template.lookback_days ?? undefined,
      validation_ratio: template.validation_ratio ?? undefined,
      jobs: template.jobs,
      description: template.description,
      is_active: template.is_active,
      is_default: template.is_default,
      parameter_space_values: buildParameterFieldValues(template.strategy_kind, parameterSpace),
      parameter_space_json_text: stringifyJsonObject(parameterSpace),
      execution_overrides_json_text: stringifyJsonObject(template.execution_overrides_json ?? {}),
    };
    setEditorOpen(true);
  }

  // ST-04：版本历史抽屉与删除模板处理。
  const [versionDrawerOpen, setVersionDrawerOpen] = useState(false);
  const [versionLoading, setVersionLoading] = useState(false);
  const [versionList, setVersionList] = useState<TemplateRevision[]>([]);
  const [deletingTemplateId, setDeletingTemplateId] = useState<number | null>(null);

  async function openVersionDrawer(template: StrategyTemplate) {
    setVersionDrawerOpen(true);
    setVersionLoading(true);
    const result = await apiFetchSafe<TemplateRevision[]>(`/api/templates/${template.id}/revisions`);
    if (result.ok) {
      setVersionList(result.data);
    } else {
      messageApi.warning(`版本历史读取失败：${result.error.message}`);
      setVersionList([]);
    }
    setVersionLoading(false);
  }

  function closeVersionDrawer() {
    setVersionDrawerOpen(false);
    setVersionList([]);
  }

  async function handleDeleteTemplate(template: StrategyTemplate) {
    if (template.is_default) {
      messageApi.warning("默认模板不可删除，请先取消默认标记。");
      return;
    }
    setDeletingTemplateId(template.id);
    try {
      const result = await apiFetch<TemplateDeleteResult>(`/api/templates/${template.id}`, {
        method: "DELETE",
      });
      if (result.status === "deleted") {
        messageApi.success(`已删除模板 #${template.id}`);
        await loadTemplates();
      } else if (result.status === "conflict") {
        messageApi.warning(result.reason ?? "该模板不可删除。");
      } else {
        messageApi.error("删除失败，请稍后再试。");
      }
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除模板失败");
    } finally {
      setDeletingTemplateId(null);
    }
  }

  // 复制 template_key 到剪贴板，用于备注卡里的"复制"小按钮。
  // 优先用 navigator.clipboard，失败时回退到 textarea hack 保证
  // 在非 https 或老浏览器下也能用。
  async function copyTemplateKey(templateKey: string) {
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(templateKey);
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = templateKey;
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        document.body.removeChild(textarea);
      }
      messageApi.success(`已复制模板标识：${templateKey}`);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "复制失败");
    }
  }

  // 报告上下文按 strategy_kind + interval 推断使用关系；删除前展示潜在影响。
  function findInferredReferences(template: StrategyTemplate): TemplateReportContext[] {
    return reports.filter(
      (report) =>
        report.strategy_kind === template.strategy_kind &&
        report.interval === template.interval,
    );
  }

  function resetDrawerParameterSpace(strategyKind: string, interval: string) {
    const nextSpace = buildDefaultParameterSpace(strategyKind, interval);
    form.setFieldsValue({
      parameter_space_values: buildParameterFieldValues(strategyKind, nextSpace),
      parameter_space_json_text: stringifyJsonObject(nextSpace),
    });
  }

  async function onFinish(values: TemplateFormValues) {
    setSaving(true);
    try {
      const strategy = values.strategy_kind ?? "grid";
      const interval = values.interval ?? "15m";
      const parameterSpace = buildParameterSpaceFromForm(values, strategy, interval);
      const executionOverrides = parseJsonObjectText(values.execution_overrides_json_text, "执行覆盖 JSON");
      const payload = {
        template_key: values.template_key,
        template_name: values.template_name,
        strategy_kind: strategy,
        interval,
        execution_profile: values.execution_profile,
        validation_start: values.validation_start,
        validation_end: values.validation_end,
        lookback_days: values.lookback_days,
        validation_ratio: values.validation_ratio,
        jobs: values.jobs,
        description: values.description ?? "",
        is_active: values.is_active ?? true,
        is_default: values.is_default ?? false,
        parameter_space_json: parameterSpace,
        execution_overrides_json: executionOverrides,
      };
      if (editorMode === "edit" && editingTemplate) {
        await apiFetch(`/api/templates/${editingTemplate.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        messageApi.success("模板已更新");
      } else {
        await apiFetch("/api/templates", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        messageApi.success(editorMode === "copy" ? "模板副本已创建" : "模板已创建");
      }
      setEditorOpen(false);
      await loadTemplates();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function toggleTemplate(template: StrategyTemplate, isActive: boolean) {
    try {
      await apiFetch(`/api/templates/${template.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: isActive }),
      });
      await loadTemplates(false);
      messageApi.success(isActive ? "模板已启用" : "模板已停用");
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "更新状态失败");
    }
  }
  return {
    loading,
    templates,
    loadError,
    loadTemplates,
    enableSecondaryData,
    contextHolder,
    partialError,
    heroMetaText,
    openCreateEditor,
    focusedTemplate,
    editorOpen,
    form,
    editorMode,
    editingTemplate,
    saving,
    watchedDrawerStrategy,
    watchedDrawerInterval,
    setEditorOpen,
    onFinish,
    resetDrawerParameterSpace,
    defaultCount,
    showOnlyCustom,
    setShowOnlyCustom,
    searchKeyword,
    setSearchKeyword,
    groupedTemplates,
    expandedGroups,
    setExpandedGroups,
    renderTemplateMainCard,
    renderTemplateCopyRow,
    filteredTemplates,
    toggleTemplate,
    openEditEditor,
    openVersionDrawer,
    parameterRows,
    recentReports,
    suitableSymbols,
    copyTemplateKey,
    riskRows,
    versionDrawerOpen,
    closeVersionDrawer,
    versionList,
    messageApi,
    versionLoading,
  };
}
