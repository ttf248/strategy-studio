"use client";

import { IntentLink } from "@/components/intent-link";
import { ReloadOutlined } from "@ant-design/icons";
import { Button } from "antd";
import type { MarketDataManagementOverview } from "@/lib/api-types/market-data";
import { marketCodeLabel } from "@/lib/platform-meta";
import {
  buildIntervalHealthTags,
  healthClassName,
} from "@/components/market-data/overview-panels";

type MarketDataSummaryCardProps = {
  overview: MarketDataManagementOverview;
  latestCompletedAt: string;
  rebuildingCoverage: boolean;
  onRebuildCoverage: () => void;
};

// 行情研究页顶部汇总卡：替代原 PageHero 三列结构（main / scene / side），
// 把价格核心指标、分市场水平条、宏观摘要、操作按钮压在同一张卡里。
// 视觉骨架对齐"质量明细"面板（mr-right-card），让阅读路径变成纵向一遍扫完。
export function MarketDataSummaryCard({
  overview,
  latestCompletedAt,
  rebuildingCoverage,
  onRebuildCoverage,
}: MarketDataSummaryCardProps) {
  const price = overview.price_summary;
  const macro = overview.macro_summary;

  // 整体可回测判断：价格与宏观均 ok 时才标"可回测"；否则"待补齐"。
  const priceOk = price.health === "ok";
  const macroOk = macro.status === "ok";
  const overallTone = priceOk && macroOk ? "tone-success" : "tone-warning";
  const overallLabel = priceOk && macroOk ? "可回测" : "待补齐";

  // 健康度百分比：按"非陈旧周期 / 总周期"反推；没有 interval 数据时退化为 100%
  const totalIntervals = Math.max(price.interval_health.length, 1);
  const freshIntervals = Math.max(totalIntervals - price.stale_interval_count, 0);
  const healthPercentValue = Math.round((freshIntervals / totalIntervals) * 100);
  const healthPercent = `${healthPercentValue}%`;

  return (
    <article className="mr-summary-card" aria-label="行情数据汇总">
      <header className="mr-side-card-head">
        <div>
          <h3>数据汇总</h3>
          <span>
            覆盖 {price.market_breakdown.length} 市场 · 已有K线 {price.total_symbols.toLocaleString()} 合约 · 最近完成于 {latestCompletedAt}
          </span>
        </div>
        <span className={`tag-pill ${overallTone}`.trim()}>{overallLabel}</span>
      </header>

      <div className="mr-summary-grid is-single-row" aria-label="行情核心指标">
        <div>
          <span>总合约</span>
          <strong>{price.total_symbols.toLocaleString()}</strong>
        </div>
        <div>
          <span>无日K合约</span>
          <strong>{price.without_kline_symbol_count.toLocaleString()}</strong>
        </div>
        <div>
          <span>日 K 条数</span>
          <strong>{price.daily_bar_count.toLocaleString()}</strong>
        </div>
        <div>
          <span>宏观序列</span>
          <strong>{macro.series_count.toLocaleString()}</strong>
        </div>
        <div>
          <span>数据健康度</span>
          <strong>{price.health_label} · {healthPercent}</strong>
        </div>
      </div>

      <div className="mr-market-strip" aria-label="分市场行情汇总">
        {price.market_breakdown.map((item) => (
          <div key={item.market} className="mr-market-strip-cell">
            <header>
              <strong>{marketCodeLabel(item.market)}</strong>
              <span className={`tag-pill ${healthClassName(item.health)}`.trim()}>
                {item.health_label}
              </span>
            </header>
            <div className="mr-market-strip-metrics">
              <div>
                <span>有K线</span>
                <strong>{item.total_symbols.toLocaleString()}</strong>
              </div>
              <div>
                <span>无日K</span>
                <strong>{item.without_kline_symbol_count.toLocaleString()}</strong>
              </div>
              <div>
                <span>日 K</span>
                <strong>{item.daily_bar_count.toLocaleString()}</strong>
              </div>
            </div>
            <div className="mr-market-strip-pills">
              {buildIntervalHealthTags(item.interval_health).slice(0, 3).map((tag) => (
                <span
                  key={tag.key}
                  className={`tag-pill ${tag.tone ? `tone-${tag.tone}` : ""}`.trim()}
                >
                  {tag.label}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="mr-summary-foot">
        <div className="mr-progress-block">
          <div className="mr-progress-head">
            <span>整体健康度（价格 + 宏观）</span>
            <strong>{healthPercent}</strong>
          </div>
          <div className="mr-progress-bar">
            <span style={{ width: healthPercent }} />
          </div>
        </div>
        <div className="mr-summary-actions">
          <Button
            icon={<ReloadOutlined />}
            loading={rebuildingCoverage}
            onClick={onRebuildCoverage}
          >
            刷新汇总
          </Button>
        </div>
      </div>

      <IntentLink href="/market-data/kline?view=macro" className="mr-inline-link">
        查看宏观明细 →
      </IntentLink>
    </article>
  );
}
