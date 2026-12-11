"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useReportLibrary } from "@/components/reports/use-report-library";

import { type ListMode, type ReportSortKey, type ReportModeFilter, REPORT_SORT_OPTIONS, buildVerdict, buildRerunHref, reportInputLabel, VERDICT_TONE_TO_TAG, reportDataProfile } from "@/components/reports/library-model";

import { ArrowRightOutlined, DeleteOutlined, DownOutlined, DownloadOutlined, MoreOutlined, PlusOutlined, SearchOutlined, StarFilled, StarOutlined, SwapOutlined, UpOutlined } from "@ant-design/icons";
import { Button, Dropdown, Empty, Input, Pagination, Popconfirm, Segmented, Select, Skeleton, Tag, Tooltip } from "antd";
import { IntentLink } from "@/components/intent-link";




import { InlineErrorBanner, PageErrorState } from "@/components/platform-ui";
import { PageHero } from "@/components/page-hero";
import { formatDateTime } from "@/lib/page-summary";



import { buildReportSparkline, getValidationMetrics } from "@/lib/report-detail-format";
import { ReportBatchStrip } from "@/components/report-batch-strip";

export function ReportsView() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const canRerun = isModuleEnabled("backtests");
  const {
    loading,
    reports,
    contextHolder,
    heroSubtitleText,
    heroMetaText,
    heroActions,
    loadError,
    loadReports,
    enableSecondaryData,
    secondaryDataEnabled,
    comparedReports,
    isComparePanelOpen,
    setIsComparePanelOpen,
    toggleCompare,
    emptyCompareHint,
    topReport,
    compareMetricRows,
    setSelectedReportIds,
    lowSampleMode,
    insightItems,
    symbolFilter,
    setSymbolFilter,
    symbolOptions,
    interval,
    setInterval,
    intervalOptions,
    strategy,
    setStrategy,
    strategyOptions,
    modeFilter,
    setModeFilter,
    textKeyword,
    setTextKeyword,
    sortKey,
    setSortKey,
    listMode,
    setListMode,
    clearFilters,
    hasActiveFilters,
    filterSummaryText,
    librarySummary,
    latestFilteredReportAt,
    filteredReports,
    averageNetReturn,
    positiveReports,
    favoriteReports,
    sortedReports,
    handleBulkExport,
    handleBulkAction,
    showFavoritesOnly,
    marketGroups,
    paginatedReports,
    validFavoriteReportIds,
    selectedReportIds,
    toggleFavorite,
    deleteReport,
    pageSize,
    page,
    setPage,
    setPageSize,
  } = useReportLibrary();


  if (loading && reports.length === 0) {
    return (
      <div className="page-stack reports-workbench">
        {contextHolder}
        <PageHero
          ariaLabel="结果复盘正文"
          kicker="报告中心"
          title="结果复盘"
          subtitle={heroSubtitleText}
          meta={heroMetaText}
          actions={heroActions}
        />
        <Skeleton active paragraph={{ rows: 10 }} />
      </div>
    );
  }

  if (!loading && reports.length === 0 && loadError) {
    return <PageErrorState title="结果列表暂时不可用" description={loadError} onRetry={() => void loadReports()} />;
  }

  return (
    <div
      className="page-stack reports-workbench"
      onClickCapture={enableSecondaryData}
      onKeyUpCapture={enableSecondaryData}
    >
      {contextHolder}
      {loadError && reports.length > 0 ? <InlineErrorBanner message={loadError} onRetry={() => void loadReports(false)} /> : null}

      <PageHero
        ariaLabel="结果复盘正文"
        kicker="报告中心"
        title="结果复盘"
        subtitle={heroSubtitleText}
        meta={heroMetaText}
        actions={heroActions}
      />

      {secondaryDataEnabled ? <ReportBatchStrip /> : null}

      {/* 对比面板：从 PageHero side 移出，作为列表页独立可折叠区块。
          折叠态保留标题与已选报告 mini tag，避免首屏信息过载；
          展开态恢复完整 pills、指标矩阵与 sparkline。 */}
      <section className="rp-side-card rp-compare-panel" aria-label="对比面板">
        <div className="rp-compare-panel-header">
          <div className="rp-compare-panel-title">
            <strong>对比面板 ({comparedReports.length}/4)</strong>
            {!isComparePanelOpen && comparedReports.length > 0 ? (
              <div className="rp-compare-mini-pills">
                {comparedReports.map((report) => (
                  <span key={report.id} className="tag-pill rp-compare-mini-pill">
                    {report.report_name || `#${report.id}`}
                  </span>
                ))}
              </div>
            ) : null}
          </div>
          <Button
            size="small"
            type="text"
            icon={isComparePanelOpen ? <UpOutlined /> : <DownOutlined />}
            onMouseDown={() => setIsComparePanelOpen((current) => !current)}
            onClick={(event) => {
              if (event.detail === 0) setIsComparePanelOpen((current) => !current);
            }}
          >
            {isComparePanelOpen ? "收起" : "展开"}
          </Button>
        </div>
        {isComparePanelOpen ? (
          <div className="rp-compare-panel-body" aria-label="对比面板明细">
            <div className="rp-compare-pills">
              {comparedReports.length > 0 ? comparedReports.map((report) => (
                <button
                  key={report.id}
                  type="button"
                  className="rp-compare-pill action-button-reset"
                  aria-label={`移出对比报告 #${report.id} ${report.symbol}`}
                  onClick={() => toggleCompare(report.id)}
                >
                  <span className="dot tone-success" />
                  <strong>{report.report_name || `#${report.id}`}</strong>
                  <small>{`#${report.id} · ${report.symbol}`}</small>
                </button>
              )) : (
                <div className="rp-empty-compare-state">
                  <strong>当前还没有对比样本</strong>
                  <p>{emptyCompareHint}</p>
                  {topReport ? (
                    <div className="rp-empty-compare-actions">
                      <Button size="small" type="primary" onClick={() => toggleCompare(topReport.id)}>
                        把当前焦点加入对比
                      </Button>
                      {canRerun && <IntentLink href={buildRerunHref(topReport)}>
                        <Button size="small">按此配置重跑</Button>
                      </IntentLink>}
                    </div>
                  ) : null}
                </div>
              )}
            </div>
            {comparedReports.length > 0 ? (
              <>
                <div className="rp-compare-matrix">
                  <div className="rp-compare-matrix-head">
                    <span />
                    {comparedReports.map((report) => (
                      <strong key={`head:${report.id}`}>{report.report_name || `#${report.id}`}</strong>
                    ))}
                  </div>
                  {compareMetricRows.map((row) => (
                    <div key={row.key} className="rp-compare-matrix-row">
                      <span>
                        {"tooltip" in row && row.tooltip ? (
                          <Tooltip title={row.tooltip} placement="topLeft">
                            <span>{row.label}</span>
                          </Tooltip>
                        ) : (
                          row.label
                        )}
                      </span>
                      {comparedReports.map((report) => (
                        <strong key={`${row.key}:${report.id}`} className={row.tone(report)}>
                          {row.getValue(report)}
                        </strong>
                      ))}
                    </div>
                  ))}
                  <div className="rp-compare-matrix-row rp-compare-sparkline-row">
                    <span>收益曲线</span>
                    {comparedReports.map((report) => {
                      const metrics = getValidationMetrics(report);
                      return (
                        <div key={`spark:${report.id}`} className="rp-compare-sparkline">
                          <svg viewBox="0 0 132 84" aria-hidden="true">
                            <polyline
                              points={buildReportSparkline(report)}
                              className={`rp-sparkline-line ${metrics.netReturn >= 0 ? "is-positive" : "is-negative"}`}
                            />
                          </svg>
                        </div>
                      );
                    })}
                  </div>
                </div>
                <div className="rp-compare-panel-actions">
                  <IntentLink href={`/reports/${comparedReports[0].id}`} className="report-summary-button primary">
                    查看详细对比
                  </IntentLink>
                  <Button size="small" type="text" onClick={() => setSelectedReportIds([])}>清空对比</Button>
                </div>
              </>
            ) : null}
          </div>
        ) : null}
      </section>

      <section className="rp-side-card rp-insight-board">
        <div className="rp-side-head">
          <strong>复盘摘要</strong>
          <span>{lowSampleMode ? "先补样本" : topReport ? "更多洞察" : "等待结果"}</span>
        </div>
        <div className="rp-insight-list">
          {insightItems.map((item) => (
            <article key={item.key} className="rp-insight-item">
              <span className={`dot ${item.tone}`} />
              <div>
                <strong>{item.title}</strong>
                <p>{item.description}</p>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="rp-filter-strip">
        <div className="rp-filter-group">
          <Select allowClear placeholder="标的" value={symbolFilter || undefined} onChange={(value) => setSymbolFilter(value ?? "")} options={symbolOptions} />
          <Select allowClear placeholder="周期" value={interval} onChange={setInterval} options={intervalOptions} />
          <Select allowClear placeholder="策略" value={strategy} onChange={setStrategy} options={strategyOptions} />
          <Segmented<ReportModeFilter>
            value={modeFilter}
            onChange={(value) => setModeFilter(value as ReportModeFilter)}
            options={[
              { label: "全部", value: "all" },
              { label: "策略", value: "strategy" },
              { label: "信号", value: "signal" },
            ]}
          />
          <Input
            placeholder="搜索报告名称或备注"
            value={textKeyword}
            onChange={(event) => setTextKeyword(event.target.value)}
            prefix={<SearchOutlined />}
            allowClear
            className="rp-table-search"
          />
        </div>
        <div className="rp-filter-group is-secondary">
          <Select
            value={sortKey}
            onChange={(value) => setSortKey(value as ReportSortKey)}
            options={REPORT_SORT_OPTIONS}
            className="rp-sort-select"
            aria-label="排序方式"
          />
          <Segmented<ListMode>
            value={listMode}
            onChange={(value) => setListMode(value as ListMode)}
            options={[
              { label: "表格", value: "table" },
              { label: "卡片", value: "card" },
              { label: "市场", value: "market" },
            ]}
          />
          <Button onMouseDown={clearFilters} onClick={clearFilters} disabled={!hasActiveFilters}>清空筛选</Button>
        </div>
        <div className="rp-filter-strip-meta">{filterSummaryText}</div>
      </section>

      <section className="rp-summary-row">
        <article className="rp-summary-card">
          <span>结果库</span>
          <strong>{librarySummary?.total_count ?? reports.length}</strong>
          <small>{latestFilteredReportAt ? `最新 ${formatDateTime(latestFilteredReportAt)}` : "当前还没有结果"}</small>
        </article>
        <article className="rp-summary-card">
          <span>当前筛选</span>
          <strong>{filteredReports.length}</strong>
          <small>
            平均收益
            {" "}
            <span className={averageNetReturn >= 0 ? "value-up" : "value-down"}>{averageNetReturn.toFixed(2)}%</span>
            {positiveReports > 0 ? ` · 正收益 ${positiveReports}` : ""}
          </small>
        </article>
        <article className="rp-summary-card">
          <span>收藏池</span>
          <strong>{favoriteReports.length}</strong>
          <small>
            {comparedReports.length > 0
              ? `已加入对比 ${comparedReports.length} 份`
              : favoriteReports.length > 0
                ? "可直接切到只看收藏继续筛选"
                : "收藏后可沉淀下一轮复盘样本"}
          </small>
        </article>
      </section>

      <section className="section-card rp-list-board">
        <header className="rp-list-shell-head">
          <div>
            <h3>报告列表</h3>
            <span>共 {sortedReports.length} 个</span>
          </div>
          <div className="wb-row-actions">
            <Button icon={<DownloadOutlined />} onClick={() => void handleBulkExport()}>
              导出
            </Button>
            <Dropdown
              menu={{
                items: [
                  {
                    key: "bulk-favorite",
                    label: "批量收藏",
                    icon: <StarOutlined />,
                    onClick: () => void handleBulkAction("favorite"),
                  },
                  {
                    key: "bulk-unfavorite",
                    label: "批量取消收藏",
                    icon: <StarFilled />,
                    onClick: () => void handleBulkAction("unfavorite"),
                  },
                  { type: "divider" },
                  {
                    key: "clear-compare",
                    label: "清空对比",
                    onClick: () => void handleBulkAction("clear-compare"),
                  },
                ],
              }}
              trigger={["click"]}
            >
              <Button icon={<MoreOutlined />}>批量操作</Button>
            </Dropdown>
            {canRerun && <IntentLink href="/backtests">
              <Button type="primary" icon={<PlusOutlined />}>带入重跑</Button>
            </IntentLink>}
          </div>
        </header>
        {sortedReports.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={showFavoritesOnly ? "当前筛选下暂无收藏报告" : "暂无报告"}
            className="rp-empty-tight"
          />
        ) : listMode === "market" ? (
          <div className="rp-market-view">
            {marketGroups.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前筛选下暂无报告" className="rp-empty-tight" />
            ) : marketGroups.map((group) => (
              <section key={group.market} className="rp-market-group">
                <header className="rp-market-group-head">
                  <div>
                    <strong>{group.market}</strong>
                    <span className="tag-pill tone-info">{group.count} 份报告</span>
                  </div>
                  <div className="rp-market-group-stats">
                    <span>
                      平均收益{" "}
                      <strong className={group.avgReturn >= 0 ? "value-up" : "value-down"}>
                        {group.avgReturn.toFixed(2)}%
                      </strong>
                    </span>
                    <span>
                      正收益{" "}
                      <strong>{group.positiveCount}/{group.count}</strong>
                      {" "}({(group.positiveRate * 100).toFixed(0)}%)
                    </span>
                    <span>
                      平均夏普{" "}
                      <strong>{group.avgSharpe.toFixed(2)}</strong>
                    </span>
                  </div>
                </header>
                {group.bestReport ? (
                  <div className="rp-market-best">
                    <span className="tag-pill tone-success">最佳</span>
                    <IntentLink href={`/reports/${group.bestReport.id}`}>
                      <strong>{group.bestReport.report_name || `#${group.bestReport.id}`}</strong>
                    </IntentLink>
                    <span>{group.bestReport.symbol}</span>
                    <strong className="value-up">
                      {getValidationMetrics(group.bestReport).netReturn.toFixed(2)}%
                    </strong>
                  </div>
                ) : null}
                <div className="rp-market-leaderboard">
                  {[...group.reports]
                    .sort((a, b) => getValidationMetrics(b).netReturn - getValidationMetrics(a).netReturn)
                    .slice(0, 10)
                    .map((report, rank) => {
                      const { netReturn, maxDrawdown } = getValidationMetrics(report);
                      return (
                        <IntentLink key={report.id} href={`/reports/${report.id}`} className="rp-market-leaderboard-row">
                          <span className="rp-market-rank">#{rank + 1}</span>
                          <strong>{report.symbol}</strong>
                          <span className="rp-market-strategy">{reportInputLabel(report)}</span>
                          <span className={netReturn >= 0 ? "value-up" : "value-down"}>
                            {netReturn.toFixed(2)}%
                          </span>
                          <span className="value-down">回撤 {maxDrawdown.toFixed(2)}%</span>
                        </IntentLink>
                      );
                    })}
                  {group.count > 10 ? (
                    <div className="rp-market-leaderboard-more">
                      还有 {group.count - 10} 份报告…
                    </div>
                  ) : null}
                </div>
              </section>
            ))}
          </div>
        ) : listMode === "table" ? (
          <table className="data-table rp-report-table">
            <thead>
              <tr>
                <th className="rp-col-pick" />
                <th className="rp-col-fav" />
                <th>报告名称</th>
                <th className="rp-col-symbol">标的</th>
                <th className="rp-col-interval">周期</th>
                <th className="rp-col-return">累计收益</th>
                <th className="rp-col-drawdown">最大回撤</th>
                <th className="rp-col-sharpe">夏普</th>
                <th className="rp-col-winrate">胜率</th>
                <th className="rp-col-updated">最近更新时间</th>
                <th className="rp-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              {paginatedReports.map((row) => {
                const { netReturn, maxDrawdown, closedTrades } = getValidationMetrics(row);
                const verdict = buildVerdict(netReturn, maxDrawdown, closedTrades);
                const isFav = validFavoriteReportIds.includes(row.id);
                const isCompared = selectedReportIds.includes(row.id);
                return (
                  <tr key={row.id}>
                    <td className="table-cell-numeric">
                      <input
                        type="checkbox"
                        checked={isCompared}
                        onChange={() => toggleCompare(row.id)}
                        aria-label={`对比报告 #${row.id}`}
                      />
                    </td>
                    <td className="table-cell-numeric">
                      <button type="button" className="rp-icon-button" onClick={() => toggleFavorite(row.id)} aria-label={isFav ? `取消收藏报告 #${row.id}` : `收藏报告 #${row.id}`}>
                        {isFav ? <StarFilled className="rp-fav-icon is-on" /> : <StarOutlined />}
                      </button>
                    </td>
                    <td>
                      <div className="rp-report-main">
                        <div className="rp-report-name-row">
                          <strong>{row.report_name || `报告 #${row.id}`}</strong>
                          {topReport?.id === row.id ? <span className="tag-pill tone-success">当前焦点</span> : null}
                        </div>
                        <span>{reportInputLabel(row)} · {row.name || "未命名"}</span>
                        <div className="rp-report-tags">
                          <span className="tag-pill tone-info">{row.backtest_mode === "signal" ? "信号" : "策略"}</span>
                          <span className={`tag-pill ${VERDICT_TONE_TO_TAG[verdict.tone]}`}>{verdict.label}</span>
                          <span className="tag-pill">{reportDataProfile(row)}</span>
                        </div>
                      </div>
                    </td>
                    <td>{row.symbol}</td>
                    <td>{row.interval}</td>
                    <td>
                      <div className="rp-metric-cell">
                        <svg viewBox="0 0 132 84" className="rp-sparkline" aria-hidden="true">
                          <polyline points={buildReportSparkline(row)} className={`rp-sparkline-line ${netReturn >= 0 ? "is-positive" : "is-negative"}`} />
                        </svg>
                        <strong className={netReturn > 0 ? "value-up" : netReturn < 0 ? "value-down" : "value-neutral"}>{netReturn.toFixed(2)}%</strong>
                      </div>
                    </td>
                    <td className="value-down">{maxDrawdown.toFixed(2)}%</td>
                    <td>{Number(row.summary_metrics.validation?.SharpeRatio ?? 0).toFixed(2)}</td>
                    <td>{Number(row.summary_metrics.validation?.WinRatePct ?? 0).toFixed(2)}%</td>
                    <td>{formatDateTime(row.created_at)}</td>
                    <td>
                      <div className="rp-row-actions">
                        <IntentLink href={`/reports/${row.id}`}>
                          <Button size="small">查看详情</Button>
                        </IntentLink>
                        <Button size="small" type={isCompared ? "primary" : "default"} onClick={() => toggleCompare(row.id)}>
                          {isCompared ? "移出对比" : "加入对比"}
                        </Button>
                        <Popconfirm
                          title={`删除报告 #${row.id}`}
                          description="只删除这份报告及其曲线、成交和事件明细，不会删除回测任务。"
                          okText="删除"
                          cancelText="取消"
                          okButtonProps={{ danger: true }}
                          onConfirm={() => void deleteReport(row.id)}
                        >
                          <Button size="small" danger icon={<DeleteOutlined />} aria-label={`删除报告 #${row.id}`} />
                        </Popconfirm>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <div className="report-mobile-list">
            {paginatedReports.map((report) => {
              const { netReturn, maxDrawdown, closedTrades } = getValidationMetrics(report);
              const verdict = buildVerdict(netReturn, maxDrawdown, closedTrades);
              const isFavorite = validFavoriteReportIds.includes(report.id);
              const isCompared = selectedReportIds.includes(report.id);
              return (
                <article key={report.id} className="report-mobile-card">
                  <div className="report-mobile-card-head">
                    <div>
                      <strong>{report.report_name || `#${report.id}`}</strong>
                      <span>{report.symbol} · {report.interval} · {reportInputLabel(report)}</span>
                    </div>
                    <div className="report-mobile-card-tags">
                      {isFavorite ? <Tag color="gold">收藏</Tag> : null}
                      <span className={`tag-pill ${VERDICT_TONE_TO_TAG[verdict.tone]}`}>{verdict.label}</span>
                    </div>
                  </div>
                  <div className="report-mobile-metrics">
                    <span>收益 {netReturn.toFixed(2)}%</span>
                    <span>回撤 {maxDrawdown.toFixed(2)}%</span>
                    <span>交易 {closedTrades}</span>
                  </div>
                  <div className="report-mobile-actions">
                    <IntentLink href={`/reports/${report.id}`}><Button type="primary" size="small" icon={<ArrowRightOutlined />}>详情</Button></IntentLink>
                    <Button size="small" onClick={() => toggleCompare(report.id)} icon={<SwapOutlined />}>{isCompared ? "已加入" : "对比"}</Button>
                    <Button size="small" onClick={() => toggleFavorite(report.id)} icon={isFavorite ? <StarFilled /> : <StarOutlined />}>{isFavorite ? "取消" : "收藏"}</Button>
                    {canRerun && <IntentLink href={buildRerunHref(report)}><Button size="small">重跑</Button></IntentLink>}
                  </div>
                </article>
              );
            })}
          </div>
        )}
        {sortedReports.length > pageSize ? (
          <div className="rp-pagination-wrap">
            <Pagination
              current={page}
              pageSize={pageSize}
              total={sortedReports.length}
              showSizeChanger
              showTotal={(total) => `共 ${total} 份报告`}
              onChange={(newPage, newPageSize) => {
                setPage(newPage);
                setPageSize(newPageSize);
              }}
            />
          </div>
        ) : null}
      </section>
    </div>
  );
}
