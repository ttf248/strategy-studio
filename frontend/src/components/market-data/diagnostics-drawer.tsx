"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { DatabaseOutlined, DeleteOutlined, PlayCircleOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Drawer, Popconfirm, Tag } from "antd";
import { IntentLink } from "@/components/intent-link";
import type { MarketDataSymbolDiagnostics } from "@/lib/api-types/market-data";
import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";
import { StatusTag } from "@/components/platform-ui";
import { formatDateTime } from "@/lib/page-summary";
import { buildIngestionJobErrorMessage, buildJobLabel, ingestionStatusLabel } from "@/components/market-data/market-data-shared";

type DiagnosticsDrawerProps = {
  open: boolean;
  symbol: string;
  loading: boolean;
  result: MarketDataSymbolDiagnostics | null;
  knownInstruments: Array<{ symbol: string; name: string; exchange: string; intervals: string[] }>;
  onClose: () => void;
  onSymbolChange: (symbol: string) => void;
  onLoad: () => void;
  onEmptySubmit: () => void;
  deleting?: boolean;
  onDelete?: (symbol: string) => void;
};

export function DiagnosticsDrawer({
  open,
  symbol,
  loading,
  result,
  knownInstruments,
  onClose,
  onSymbolChange,
  onLoad,
  onEmptySubmit,
  deleting = false,
  onDelete,
}: DiagnosticsDrawerProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  return (
    <Drawer
      title={
        <span className="md-drawer-title">
          <DatabaseOutlined /> 标的诊断
        </span>
      }
      size="large"
      open={open}
      onClose={onClose}
      destroyOnHidden
    >
      <div className="md-input-row">
        <div className="md-drawer-autocomplete">
          <InstrumentAutocomplete
            value={symbol}
            onChange={onSymbolChange}
            knownInstruments={knownInstruments}
            enableChartLink
            placeholder="输入代码 / 名称 / 英文名，例如 1810.HK、Tencent"
            size="large"
            onSubmit={(raw) => {
              if (!raw.trim()) {
                onEmptySubmit();
                return;
              }
              onLoad();
            }}
          />
        </div>
        <Button type="primary" size="large" icon={<SearchOutlined />} loading={loading} onClick={onLoad}>
          读取诊断
        </Button>
      </div>

      {result ? (
        <div className="md-drawer-result">
          <DiagnosticsSummary result={result} />
          <DiagnosticsSeriesTable result={result} />
          <DiagnosticsJobTable result={result} />
          <div className="md-drawer-actions">
            {onDelete ? (
              <Popconfirm
                title={`删除 ${result.symbol} 的合约数据`}
                description="会删除该标的的统一序列、K 线和覆盖摘要；若没有报告引用，孤立标的元数据也会一起删除。"
                okText="删除"
                cancelText="取消"
                okButtonProps={{ danger: true, loading: deleting }}
                onConfirm={() => onDelete(result.symbol)}
              >
                <Button
                  danger
                  icon={<DeleteOutlined />}
                  loading={deleting}
                  aria-label={`删除 ${result.symbol} 的合约数据`}
                  title={`删除 ${result.symbol} 的合约数据`}
                >
                  删除合约数据
                </Button>
              </Popconfirm>
            ) : null}
            {isModuleEnabled("backtests") && <IntentLink
              href={`/backtests?symbol=${encodeURIComponent(result.symbol)}`}
              onClick={onClose}
            >
              <Button type="primary" icon={<PlayCircleOutlined />}>用该标的创建回测</Button>
            </IntentLink>}
          </div>
        </div>
      ) : (
        <div className="rp-empty">
          <DatabaseOutlined />
          <span>输入标的代码后读取最近任务和统一序列。</span>
        </div>
      )}
    </Drawer>
  );
}

function DiagnosticsSummary({ result }: { result: MarketDataSymbolDiagnostics }) {
  return (
    <div className="md-provider-card">
      <div className="md-provider-head">
        <div className="md-provider-icon"><DatabaseOutlined /></div>
        <div className="md-provider-info">
          <div className="md-provider-name">{result.symbol}</div>
          <div className="md-provider-meta">{result.instrument_name || "无名称"} · {result.exchange || "未指定市场"}</div>
        </div>
      </div>
      <div className="md-provider-stats">
        <div className="md-provider-stat">
          <span>序列数</span>
          <strong>{result.summary.series_count}</strong>
        </div>
        <div className="md-provider-stat">
          <span>最近任务</span>
          <strong>{result.summary.recent_job_count}</strong>
        </div>
      </div>
      <div className="md-provider-tags">
        <Tag color="blue">{result.symbol}</Tag>
        {result.exchange ? <Tag>{result.exchange}</Tag> : null}
        <Tag color="default">序列 {result.summary.series_count}</Tag>
        <Tag color="default">最近任务 {result.summary.recent_job_count}</Tag>
      </div>
    </div>
  );
}

function DiagnosticsSeriesTable({ result }: { result: MarketDataSymbolDiagnostics }) {
  return (
    <section className="section-card">
      <header className="md-section-head">
        <h3 className="md-section-title">统一序列</h3>
      </header>
      <table className="table-clean">
        <thead>
          <tr>
            <th>渠道</th>
            <th>周期</th>
            <th>K 线</th>
            <th>最近 K 线时间</th>
          </tr>
        </thead>
        <tbody>
          {result.series_rows.map((series) => (
            <tr key={series.series_id}>
              <td>
                <div className="table-cell-stack">
                  <strong>{series.provider_name}</strong>
                  <span>{series.provider_key}</span>
                </div>
              </td>
              <td><span className="tag-pill tone-brand">{series.interval}</span></td>
              <td className="table-cell-numeric">{series.bar_count.toLocaleString()}</td>
              <td className="md-section-meta">{formatDateTime(series.last_bar_time)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DiagnosticsJobTable({ result }: { result: MarketDataSymbolDiagnostics }) {
  return (
    <section className="section-card">
      <header className="md-section-head">
        <h3 className="md-section-title">最近任务</h3>
      </header>
      <table className="table-clean">
        <thead>
          <tr>
            <th>任务</th>
            <th>状态</th>
            <th>写入 / 更新</th>
          </tr>
        </thead>
        <tbody>
          {result.recent_ingestion_jobs.map((job) => (
            <tr key={job.id}>
              <td>
                <div className="table-cell-stack">
                  <strong>{buildJobLabel(job)}</strong>
                  <span>{job.provider_name || job.provider_key}</span>
                  {buildIngestionJobErrorMessage(job) ? (
                    <small className="negative-value">{buildIngestionJobErrorMessage(job)}</small>
                  ) : null}
                </div>
              </td>
              <td><StatusTag value={job.status} label={ingestionStatusLabel(job.status)} /></td>
              <td className="table-cell-numeric">{job.rows_inserted.toLocaleString()} / {job.rows_updated.toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
