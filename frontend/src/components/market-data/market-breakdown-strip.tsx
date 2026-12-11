"use client";

/**
 * 分市场行情 6 列单行徽标条。
 *
 * v4 起从侧栏移到顶部汇总条正下方，6 张市场徽标按 6 列均分横向铺开，
 * 超过 6 个市场时容器允许横向滚动；空态只渲染一行"暂无市场数据"。
 *
 * 业务规则：
 * - 单个市场"关注"提示：stale_interval_count > 0 时挂"陈旧"徽标；
 *   否则 without_kline_symbol_count > 0 时挂"无日K"徽标；
 *   都没有时显示"总合约"普通态。
 * - 点击徽标切换当前市场（单标的同步 / 批量同步等下游操作会读取这个状态）。
 */

import type { MarketDataMarketBreakdown } from "@/lib/api-types/market-data";
import { healthClassName } from "@/components/market-data/overview-panels";
import { marketCodeLabel } from "@/lib/platform-meta";

type MarketBreakdownStripProps = {
  markets: MarketDataMarketBreakdown[];
  selectedMarket: string;
  onSelectMarket: (market: string) => void;
};

function pickAttentionNumber(market: MarketDataMarketBreakdown): {
  label: string;
  value: string;
  highlight: boolean;
} {
  // 优先级：陈旧周期数 → 无日K合约数 → 总合约数
  if (market.stale_interval_count > 0) {
    return {
      label: "陈旧周期",
      value: market.stale_interval_count.toLocaleString(),
      highlight: true,
    };
  }
  if (market.without_kline_symbol_count > 0) {
    return {
      label: "无日K",
      value: market.without_kline_symbol_count.toLocaleString(),
      highlight: true,
    };
  }
  return {
    label: "总合约",
    value: market.total_symbols.toLocaleString(),
    highlight: false,
  };
}

export function MarketBreakdownStrip({
  markets,
  selectedMarket,
  onSelectMarket,
}: MarketBreakdownStripProps) {
  if (markets.length === 0) {
    return (
      <section className="mr-market-strip-row is-empty" aria-label="分市场行情汇总">
        <span className="mr-market-strip-empty-text">暂无市场数据</span>
      </section>
    );
  }

  return (
    <section className="mr-market-strip-row" aria-label="分市场行情汇总">
      <div className="mr-market-strip-grid">
        {markets.map((market) => {
          const isSelected = market.market.trim().toUpperCase() === selectedMarket.trim().toUpperCase();
          const attention = pickAttentionNumber(market);
          return (
            <button
              key={market.market}
              type="button"
              className={`mr-market-strip-badge${isSelected ? " is-active" : ""}`}
              onClick={() => onSelectMarket(market.market)}
              aria-pressed={isSelected}
              aria-label={`${marketCodeLabel(market.market)} 健康度 ${market.health_label}`}
            >
              <div className="mr-market-strip-badge-top">
                <strong>{marketCodeLabel(market.market)}</strong>
                <span className={`tag-pill ${healthClassName(market.health)}`.trim()}>{market.health_label}</span>
              </div>
              <div className={`mr-market-strip-badge-num${attention.highlight ? " is-attention" : ""}`}>
                <span>{attention.label}</span>
                <strong>{attention.value}</strong>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
