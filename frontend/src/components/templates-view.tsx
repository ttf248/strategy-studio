"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useTemplateWorkspace } from "@/components/templates/use-template-workspace";

import { TemplateLibraryGroup, TemplateFocusBand } from "@/components/templates/template-library";

import { TemplateEditorStage } from "@/components/templates/template-editor";

import { executionProfileLabel, buildDefaultPreviewSentence, buildTemplateTags, inferTemplateStatus, summarizeParameterSearchRange } from "@/components/templates/template-model";

import { IntentLink } from "@/components/intent-link";
import { CopyOutlined, EditOutlined, HistoryOutlined, PauseCircleOutlined, PlusOutlined, RocketOutlined, SwapOutlined } from "@ant-design/icons";
import { Button, Drawer, Empty, Input, Skeleton, Switch } from "antd";



import { strategyLabel } from "@/lib/strategy-template-config";
import { PageErrorState } from "@/components/platform-ui";
import { PageHero } from "@/components/page-hero";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";
import { formatDateTime } from "@/lib/page-summary";

export function TemplatesView() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const reportsEnabled = isModuleEnabled("reports");
  const {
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
  } = useTemplateWorkspace();


  if (loading && templates.length === 0) return null;
  if (!loading && templates.length === 0 && loadError) {
    return <PageErrorState title="策略模板页暂时不可用" description={loadError} onRetry={() => void loadTemplates()} />;
  }

  return (
    <div
      className="page-stack template-studio-page"
      onPointerDownCapture={enableSecondaryData}
      onKeyDownCapture={enableSecondaryData}
    >
      {contextHolder}
      {partialError ? (
        <div className="banner tone-warning">
          <PauseCircleOutlined />
          <div className="banner-body">
            <span className="banner-title">模板实验报告读取异常</span>
            <span className="banner-desc">{partialError}</span>
          </div>
        </div>
      ) : null}

      <PageHero
        ariaLabel="模板研究正文"
        kicker="模板研究"
        title="策略模板"
        subtitle="维护默认参数与搜索空间，把可复用研究收束成稳定模板。"
        meta={heroMetaText}
        actions={(
          <>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => openCreateEditor(null)}>新模板</Button>
            <Button icon={<CopyOutlined />} disabled={!focusedTemplate} onClick={() => openCreateEditor(focusedTemplate)}>复制模板</Button>
            {isModuleEnabled("backtests") && (focusedTemplate ? (
              <IntentLink href={buildBacktestLaunchHref({ interval: focusedTemplate.interval, strategyKind: focusedTemplate.strategy_kind, templateId: focusedTemplate.id })}>
                <Button icon={<SwapOutlined />}>应用于实验</Button>
              </IntentLink>
            ) : (
              <Button icon={<SwapOutlined />} disabled>应用于实验</Button>
            ))}
          </>
        )}
      />

      <TemplateFocusBand focusedTemplate={focusedTemplate} />

      {editorOpen ? (
        <TemplateEditorStage
          form={form}
          mode={editorMode}
          editingTemplate={editingTemplate}
          saving={saving}
          watchedStrategy={watchedDrawerStrategy}
          watchedInterval={watchedDrawerInterval}
          onCancel={() => setEditorOpen(false)}
          onFinish={onFinish}
          onResetParameterSpace={resetDrawerParameterSpace}
        />
      ) : (
        <section className="template-studio-board" aria-label="模板工作台">
        <aside className="ts-library-panel">
          <div className="ts-panel-head">
            <div>
              <h3>模板库</h3>
              <p>按 (策略 × 周期) 分组浏览，点击分组内的模板进入详情。</p>
            </div>
          </div>

          <div className="ts-library-filters">
            {[
              // chips 仅展示与"全部"有区分的过滤维度；其余 chip 在退化态
              // （如 defaultCount === templates.length 或 highUseCount === 0）
              // 会被自动隐藏，避免"4 个 chip 互相打架"的视觉噪音。
              { key: "all", label: "全部", count: templates.length, alwaysShow: true },
              { key: "custom", label: "我创建的", count: templates.length - defaultCount, isToggle: true },
            ]
              .filter((filter) => {
                if (filter.alwaysShow) return true;
                if (filter.key === "custom" && filter.count === 0) return false;
                return true;
              })
              .map((filter) => (
                <button
                  key={filter.key}
                  type="button"
                  className={`ts-filter-chip${filter.isToggle && showOnlyCustom ? " is-active" : ""}`}
                  onClick={() => {
                    if (filter.isToggle) setShowOnlyCustom((current) => !current);
                  }}
                >
                  {filter.label}
                  <span className="ts-filter-chip-count">{filter.count}</span>
                </button>
              ))}
            {searchKeyword.trim().length > 0 || showOnlyCustom ? (
              <button
                type="button"
                className="ts-filter-chip ts-filter-chip-clear"
                onClick={() => {
                  setShowOnlyCustom(false);
                  setSearchKeyword("");
                }}
                aria-label="清空筛选"
                title="清空筛选"
              >
                清空筛选
              </button>
            ) : null}
          </div>

          <div className="ts-library-search">
            <Input
              value={searchKeyword}
              onChange={(event) => setSearchKeyword(event.target.value)}
              placeholder="搜索模板名称、标签或描述"
              allowClear
            />
          </div>

          <div className="ts-library-list">
            {groupedTemplates.map((group) => {
              // 排序后默认模板在第一位（compareTemplateSort），
              // 剩余为同组非默认副本，单独走紧凑副本行渲染。
              const mainTemplate = group.templates[0];
              const copyTemplates = group.templates.slice(1);
              const copiesVisible = expandedGroups.has(group.key);
              return (
                <TemplateLibraryGroup
                  key={group.key}
                  groupKey={group.key}
                  label={group.label}
                  count={group.templates.length}
                  copiesCount={copyTemplates.length}
                  copiesVisible={copiesVisible}
                  onToggleCopies={() => {
                    setExpandedGroups((current) => {
                      const next = new Set(current);
                      if (next.has(group.key)) {
                        next.delete(group.key);
                      } else {
                        next.add(group.key);
                      }
                      return next;
                    });
                  }}
                  main={mainTemplate ? renderTemplateMainCard(mainTemplate) : null}
                  copies={copyTemplates.map((template) => renderTemplateCopyRow(template))}
                />
              );
            })}
            {filteredTemplates.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配模板，尝试调整筛选条件。" className="ts-list-empty" />
            ) : null}
          </div>
        </aside>

        <section className="ts-detail-panel">
          {focusedTemplate ? (
            <>
              <header className="ts-detail-header">
                <div className="ts-detail-title">
                  <div className="ts-detail-title-row">
                    <h3>{focusedTemplate.template_name}</h3>
                    {(() => {
                      const status = inferTemplateStatus(focusedTemplate);
                      return status ? (
                        <span className={`tag-pill ${status.tone}`}>{status.label}</span>
                      ) : null;
                    })()}
                  </div>
                  <div className="ts-detail-meta">
                    <span>最近更新 {formatDateTime(focusedTemplate.updated_at)}</span>
                    <span>来源 Strategy Studio</span>
                    <span>执行 {executionProfileLabel(focusedTemplate.execution_profile)}</span>
                    <span>并行 {focusedTemplate.jobs} 组</span>
                    <span className="ts-detail-meta-key" title={focusedTemplate.template_key}>{focusedTemplate.template_key}</span>
                  </div>
                </div>
                <div className="ts-detail-actions">
                  <span className="ts-detail-switch">
                    <Switch
                      checked={focusedTemplate.is_active}
                      size="small"
                      onChange={(next) => void toggleTemplate(focusedTemplate, next)}
                      checkedChildren="启用"
                      unCheckedChildren="停用"
                    />
                  </span>
                  <Button icon={<EditOutlined />} onClick={() => openEditEditor(focusedTemplate)}>编辑模板</Button>
                  <Button icon={<HistoryOutlined />} onClick={() => void openVersionDrawer(focusedTemplate)}>版本记录</Button>
                </div>
              </header>

              <div className="ts-detail-grid">
                <div className="ts-detail-main">
                  <article className="ts-detail-card ts-overview-card">
                    <header className="ts-overview-head">
                      <h4>模板简介</h4>
                      <div className="ts-tag-row">
                        {buildTemplateTags(focusedTemplate).map((tag) => (
                          <span key={`overview:${tag.label}`} className={`tag-pill ${tag.tone}`}>
                            {tag.label}
                          </span>
                        ))}
                      </div>
                    </header>
                    <p>{focusedTemplate.description || "当前模板尚未填写摘要说明，可补充策略定位、风险假设与适用市场。"}</p>
                    <div className="ts-step-grid" role="list" aria-label="核心逻辑步骤">
                      <div className="ts-step" role="listitem">
                        <span className="ts-step-index">1</span>
                        <div className="ts-step-body">
                          <strong>默认节奏</strong>
                          <p>按 {strategyLabel(focusedTemplate.strategy_kind)} 的默认节奏与执行假设发起实验。</p>
                        </div>
                      </div>
                      <div className="ts-step" role="listitem">
                        <span className="ts-step-index">2</span>
                        <div className="ts-step-body">
                          <strong>周期与参数搜索</strong>
                          <p>支持 {focusedTemplate.interval} 周期下的参数搜索与默认模板复用。</p>
                        </div>
                      </div>
                      <div className="ts-step" role="listitem">
                        <span className="ts-step-index">3</span>
                        <div className="ts-step-body">
                          <strong>执行口径</strong>
                          <p>结合 {executionProfileLabel(focusedTemplate.execution_profile)} 控制回测与优化路径。</p>
                        </div>
                      </div>
                    </div>
                  </article>

                  <article className="ts-parameter-card">
                    <header className="ts-parameter-head">
                      <h4>参数与搜索空间</h4>
                      <span className="ts-parameter-count">{parameterRows.length} 个参数</span>
                    </header>
                    {/* 默认参数预览从独立卡片合并到参数表头下方作为 banner：
                        用户无需再上下跳读即可看到"默认组合的一句话摘要 + 详细参数表"。 */}
                    <p className="ts-parameter-preview-banner">{buildDefaultPreviewSentence(focusedTemplate, parameterRows)}</p>
                    {parameterRows.length > 0 ? (
                      <div className="ts-parameter-table">
                        <div className="ts-parameter-table-head">
                          <span>参数名称</span>
                          <span>默认值</span>
                          <span>搜索范围</span>
                          <span>说明</span>
                        </div>
                        {parameterRows.map((row) => {
                          const rawValues = (focusedTemplate?.parameter_space_json ?? {})[row.key];
                          const values = Array.isArray(rawValues) ? rawValues : rawValues == null ? [] : [rawValues];
                          return (
                            <div key={row.key} className="ts-parameter-table-row">
                              <span className="ts-parameter-name">
                                <strong>{row.label}</strong>
                                <span className="ts-parameter-kind-chip">{row.kindLabel}</span>
                              </span>
                              <span className="ts-parameter-default">{row.defaultValue}</span>
                              <span className="ts-parameter-range">
                                {summarizeParameterSearchRange(values, row.stepValue, row.kindLabel)}
                              </span>
                              <span className="ts-parameter-desc">{row.description}</span>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前模板没有显式参数空间" className="ts-param-empty" />
                    )}
                  </article>
                </div>

                <aside className="ts-detail-side">
                  {reportsEnabled && <article className="ts-detail-card ts-usage-card">
                    <header className="ts-side-head">
                      <h4>使用记录</h4>
                      <span className="ts-side-count is-neutral">
                        {recentReports.length}
                      </span>
                    </header>
                    {recentReports.length > 0 ? (
                      <>
                        <div className="ts-report-table">
                          {recentReports.map((report) => (
                            <div key={report.id} className="ts-report-row">
                              <div>
                                <strong>{report.report_name || `报告 #${report.id}`}</strong>
                                <span>{report.symbol} · {report.interval} · {formatDateTime(report.created_at)}</span>
                              </div>
                              <span className={`tag-pill ${Number(report.validation_net_return_pct ?? 0) >= 0 ? "value-up" : "value-down"}`}>
                                {Number(report.validation_net_return_pct ?? 0).toFixed(2)}%
                              </span>
                            </div>
                          ))}
                        </div>
                        <IntentLink
                          href={`/reports?strategy=${focusedTemplate.strategy_kind}&interval=${focusedTemplate.interval}`}
                          className="ts-side-link"
                        >
                          查看全部使用记录 →
                        </IntentLink>
                      </>
                    ) : (
                      <p className="ts-inline-empty">暂无同策略同周期的实验报告，先发起一轮回测看看效果。</p>
                    )}
                  </article>}

                  {reportsEnabled && <article className="ts-detail-card ts-symbol-card">
                    <header className="ts-side-head">
                      <h4>适用标的</h4>
                      <span className="ts-side-count is-neutral">
                        {suitableSymbols.length}
                      </span>
                    </header>
                    {suitableSymbols.length > 0 ? (
                      <>
                        <p className="ts-side-hint">来自同策略同周期的历史实验报告候选。</p>
                        <div className="ts-tag-row">
                          {suitableSymbols.map((symbol) => (
                            <span key={symbol} className="tag-pill tone-info">{symbol}</span>
                          ))}
                        </div>
                      </>
                    ) : (
                      <div className="ts-symbol-empty">
                        <p className="ts-inline-empty">暂无同策略同周期的实验报告，发起回测后自动汇总。</p>
                        <IntentLink href={buildBacktestLaunchHref({ interval: focusedTemplate.interval, strategyKind: focusedTemplate.strategy_kind, templateId: focusedTemplate.id })}>
                          <Button size="small" type="primary" icon={<RocketOutlined />}>用此模板回测</Button>
                        </IntentLink>
                      </div>
                    )}
                  </article>}

                  <article className="ts-detail-card ts-meta-card">
                    <header className="ts-side-head">
                      <h4>备注</h4>
                      <Button
                        size="small"
                        type="text"
                        icon={<CopyOutlined />}
                        onClick={() => void copyTemplateKey(focusedTemplate.template_key)}
                        aria-label="复制 template_key"
                        title="复制 template_key"
                      />
                    </header>
                    <dl className="ts-meta-grid">
                      <div>
                        <dt>创建时间</dt>
                        <dd>{formatDateTime(focusedTemplate.created_at)}</dd>
                      </div>
                      <div>
                        <dt>模板标识</dt>
                        <dd className="ts-meta-mono">{focusedTemplate.template_key}</dd>
                      </div>
                      <div>
                        <dt>验证起点</dt>
                        <dd>{focusedTemplate.validation_start || "未设置"}</dd>
                      </div>
                      <div>
                        <dt>验证终点</dt>
                        <dd>{focusedTemplate.validation_end || "未设置"}</dd>
                      </div>
                      <div>
                        <dt>验证比例</dt>
                        <dd>{focusedTemplate.validation_ratio ?? "—"}</dd>
                      </div>
                      <div>
                        <dt>回看天数</dt>
                        <dd>{focusedTemplate.lookback_days ?? "—"}</dd>
                      </div>
                    </dl>
                  </article>

                  {riskRows.length > 0 ? (
                    <article className="ts-detail-card ts-risk-card">
                      <header className="ts-side-head">
                        <h4>执行覆盖</h4>
                        <span className="ts-side-count is-neutral">
                          {riskRows.length}
                        </span>
                      </header>
                      <p className="ts-side-hint">以下字段会覆盖默认执行参数；留空则沿用系统默认。</p>
                      <div className="ts-risk-list">
                        {riskRows.slice(0, 4).map((row) => (
                          <div key={row.key} className="ts-risk-row">
                            <span>{row.label}</span>
                            <strong>{row.value}</strong>
                          </div>
                        ))}
                      </div>
                    </article>
                  ) : null}
                </aside>
              </div>
            </>
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前没有可展示的模板详情" className="ts-detail-empty" />
          )}
        </section>
      </section>
      )}

      <Drawer
        title={focusedTemplate ? `版本历史 · ${focusedTemplate.template_name}` : "版本历史"}
        open={versionDrawerOpen}
        size={520}
        onClose={closeVersionDrawer}
        extra={
          versionList.length >= 2 ? (
            <Button
              size="small"
              icon={<SwapOutlined />}
              onClick={() => messageApi.info("差异预览尚未实现，后续版本接入版本对比 API 后启用。")}
            >
              对比 v{versionList[1].version} ↔ v{versionList[0].version}
            </Button>
          ) : null
        }
      >
        {versionLoading ? (
          <Skeleton active paragraph={{ rows: 6 }} />
        ) : versionList.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无版本记录。" />
        ) : (
          <ul className="ts-revision-list">
            {versionList.map((revision) => (
              <li key={revision.id}>
                <div className="ts-revision-head">
                  <span className="ts-revision-version">v{revision.version}</span>
                  <span className="ts-revision-date">{formatDateTime(revision.created_at)}</span>
                </div>
                <div className="ts-revision-summary">{revision.change_summary || "（无变更摘要）"}</div>
                <div className="ts-revision-author">by {revision.created_by || "未知"}</div>
              </li>
            ))}
          </ul>
        )}
      </Drawer>
    </div>
  );
}
