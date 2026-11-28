"use client";

import { DatabaseOutlined, SettingOutlined } from "@ant-design/icons";
import { Alert, Button, Empty, Select, Skeleton } from "antd";
import type { MarketDataSyncOptionItem, SymbolPoolDetail } from "@/lib/api-types/market-data";

type SymbolPoolSyncPanelProps = {
  pools: MarketDataSyncOptionItem[];
  selectedPoolKey: string;
  detail: SymbolPoolDetail | null;
  loading: boolean;
  error: string | null;
  submitting: boolean;
  onPoolChange: (poolKey: string) => void;
  onSubmit: () => void;
  onManage: () => void;
  onRetry: () => void;
};

export function SymbolPoolSyncPanel({
  pools,
  selectedPoolKey,
  detail,
  loading,
  error,
  submitting,
  onPoolChange,
  onSubmit,
  onManage,
  onRetry,
}: SymbolPoolSyncPanelProps) {
  if (loading && !detail) {
    return <Skeleton active paragraph={{ rows: 4 }} />;
  }

  if (error) {
    return (
      <Alert
        type="warning"
        showIcon
        title="合约池读取失败"
        description="可能是 API 暂时不可用。可重试读取，或进入管理面板检查合约池状态。"
        action={<Button size="small" onClick={onRetry}>重试</Button>}
      />
    );
  }

  if (pools.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description="当前没有启用的合约池。请先创建合约池并添加成员。"
      >
        <Button type="primary" icon={<SettingOutlined />} onClick={onManage}>管理合约池</Button>
      </Empty>
    );
  }

  return (
    <div className="md-pool-sync-form">
      <div className="md-pool-sync-head">
        <div className="md-pool-select-field">
          <label className="bt-field-label">目标合约池</label>
          <Select
            value={selectedPoolKey || undefined}
            options={pools.map((pool) => ({
              value: pool.key ?? "",
              label: `${pool.label}${pool.is_default ? " · 默认" : ""} (${pool.symbol_count.toLocaleString()})`,
            }))}
            onChange={onPoolChange}
            placeholder="选择合约池"
            showSearch
            optionFilterProp="label"
            style={{ width: "100%" }}
          />
        </div>
        <Button icon={<SettingOutlined />} onClick={onManage}>管理合约池</Button>
      </div>

      <div className="md-pool-summary-grid" aria-label="当前合约池摘要">
        <div>
          <span>成员数量</span>
          <strong>{(detail?.symbol_count ?? 0).toLocaleString()}</strong>
        </div>
        <div>
          <span>主要市场</span>
          <strong>{detail?.market_code || "多市场"}</strong>
        </div>
        <div>
          <span>来源日期</span>
          <strong>{detail?.source_date || "未记录"}</strong>
        </div>
      </div>

      <div className="md-form-hint">
        {detail?.description || "按池内成员逐合约同步价格；实际下载周期与默认重算的指标/信号由后端运行时配置文件决定。"}
      </div>

      <div className="bt-submit-band">
        <div className="bt-config-summary">
          <span>预计同步</span>
          <span className="tag-pill tone-brand">{detail?.name || selectedPoolKey}</span>
          <span className="tag-pill tone-info">{(detail?.symbol_count ?? 0).toLocaleString()} 个合约</span>
          <span className="tag-pill tone-success">env 配置</span>
        </div>
        <Button
          type="primary"
          icon={<DatabaseOutlined />}
          loading={submitting}
          disabled={!selectedPoolKey || !detail || detail.symbol_count <= 0}
          onClick={onSubmit}
        >
          同步合约池并全量重算
        </Button>
      </div>
    </div>
  );
}
