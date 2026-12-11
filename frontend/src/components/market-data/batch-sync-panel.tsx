"use client";

/**
 * 按市场批量同步表单片段。
 *
 * 从原独立卡片拆分为纯表单内容，外层由 market-data-view 根据当前模式统一渲染。
 */

import { ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, Select } from "antd";
import type { MarketUniverseFreshness } from "@/lib/api-types/market-data";

function formatFreshnessLabel(freshness: MarketUniverseFreshness | undefined): string {
  if (!freshness || freshness.count === 0) return "尚未拉取当前市场的合约代码";
  return `已落库 ${freshness.count.toLocaleString()} 条合约代码`;
}

function freshnessTone(freshness: MarketUniverseFreshness | undefined): "success" | "warning" | "info" {
  if (!freshness || freshness.count === 0) return "info";
  return "success";
}

type BatchSyncPanelProps = {
  effectiveSelectedMarket: string;
  marketSelectOptions: Array<{ label: string; value: string }>;
  marketUniverseFreshness: Record<string, MarketUniverseFreshness>;
  submitting: boolean;
  refreshingMarketUniverse: string | null;
  onMarketChange: (market: string) => void;
  onRefreshMarketUniverse: (market: string) => void;
  onBatchSync: () => void;
};

export function BatchSyncPanel({
  effectiveSelectedMarket,
  marketSelectOptions,
  marketUniverseFreshness,
  submitting,
  refreshingMarketUniverse,
  onMarketChange,
  onRefreshMarketUniverse,
  onBatchSync,
}: BatchSyncPanelProps) {
  const currentFreshness = marketUniverseFreshness[effectiveSelectedMarket];

  return (
    <div className="md-batch-form">
      <div className="bt-block-grid is-two">
        <div>
          <label className="bt-field-label">目标市场</label>
          <Select
            value={effectiveSelectedMarket || undefined}
            options={marketSelectOptions}
            onChange={(value) => onMarketChange(value)}
            placeholder="选择市场"
            size="middle"
            style={{ width: "100%" }}
          />
        </div>
        <div>
          <label className="bt-field-label">码表状态</label>
          <div className="md-freshness-row">
            <span className={`tag-pill tone-${freshnessTone(currentFreshness)}`}>
              {formatFreshnessLabel(currentFreshness)}
            </span>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={refreshingMarketUniverse === effectiveSelectedMarket}
              disabled={!effectiveSelectedMarket || Boolean(refreshingMarketUniverse)}
              onClick={() => onRefreshMarketUniverse(effectiveSelectedMarket)}
              title="从 Yahoo 拉取当前市场全部合约代码并落库"
            >
              拉取市场合约代码
            </Button>
          </div>
        </div>
      </div>

      {currentFreshness?.is_stale ? (
        <Alert
          type="warning"
          showIcon
          title={`${effectiveSelectedMarket} 码表已 ${currentFreshness.age_days?.toFixed(0)} 天未更新，建议先刷新码表再批量同步。`}
        />
      ) : null}

      <div className="md-form-hint">
        严格按数据库码表逐合约同步价格。具体下载哪些周期、每个周期的下载窗口，以及同步后自动重算哪些指标与信号，统一由后端运行时配置文件决定；未配置时默认只下载日 K。
      </div>

      <div className="bt-submit-band">
        <div className="bt-config-summary">
          <span>预计同步</span>
          <span className="tag-pill tone-brand">{effectiveSelectedMarket}</span>
          <span className="tag-pill tone-info">{currentFreshness ? currentFreshness.count.toLocaleString() : 0} 个合约</span>
        </div>
        <Button
          type="primary"
          size="middle"
          loading={submitting}
          disabled={!effectiveSelectedMarket}
          onClick={onBatchSync}
        >
          同步市场价格并全量重算
        </Button>
      </div>
    </div>
  );
}
