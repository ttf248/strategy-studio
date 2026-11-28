"use client";

import { AreaChartOutlined, LeftOutlined, ReloadOutlined, RightOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { Button, Empty } from "antd";
import { IntentLink } from "@/components/intent-link";
import type { MarketDataTicker } from "@/lib/api-types/market-data";
import { formatDateTime } from "@/lib/page-summary";
import { marketCodeLabel } from "@/lib/platform-meta";

type MarketTickerBoardProps = {
  selectedMarket: string;
  tickers: MarketDataTicker[];
  totalCount: number;
  page: number;
  pageSize: number;
  loading: boolean;
  error: string | null;
  selectedSymbol: string;
  onPageChange: (page: number) => void;
  onSelectTicker: (ticker: MarketDataTicker) => void;
  onRefresh: () => void;
};

function compactTurnover(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}亿`;
  if (value >= 10_000_000) return `${(value / 10_000_000).toFixed(1)}千万`;
  if (value >= 10_000) return `${(value / 10_000).toFixed(1)}万`;
  return Math.round(value).toLocaleString();
}

function formatPrice(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "—";
  return value >= 100 ? value.toFixed(2) : value.toFixed(3);
}

function formatChange(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

export function MarketTickerBoard({
  selectedMarket,
  tickers,
  totalCount,
  page,
  pageSize,
  loading,
  error,
  selectedSymbol,
  onPageChange,
  onSelectTicker,
  onRefresh,
}: MarketTickerBoardProps) {
  const normalizedSelectedSymbol = selectedSymbol.trim().toUpperCase();
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));
  const pageStart = (page - 1) * pageSize;

  return (
    <article className="mr-ticker-board" aria-label="市场合约行情面板">
      <header className="mr-side-card-head mr-ticker-board-head">
        <div>
          <h3>市场合约行情</h3>
          <span>{marketCodeLabel(selectedMarket)} · 按最近 20 个交易日日均成交额排序，支持翻页查看当前市场全部已入库合约</span>
        </div>
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={onRefresh}>刷新</Button>
      </header>

      {error ? <div className="mr-board-warning">{error}</div> : null}

      {tickers.length > 0 ? (
        <div className="mr-ticker-table" role="table" aria-label="市场合约行情表">
          <div className="mr-ticker-row mr-ticker-row-head" role="row">
            <span>排名</span>
            <span>合约</span>
            <span>最新价</span>
            <span>涨跌幅</span>
            <span>20日均额</span>
            <span>周期覆盖</span>
            <span>操作</span>
          </div>
          {tickers.map((ticker, index) => {
            const isActive = ticker.symbol === normalizedSelectedSymbol;
            const changeClass = ticker.change_pct === null ? "" : ticker.change_pct >= 0 ? " is-up" : " is-down";
            return (
              <div
                key={`${ticker.symbol}:${ticker.interval}`}
                className={`mr-ticker-row mr-ticker-row-button${isActive ? " is-active" : ""}`}
                role="row"
              >
                <button
                  type="button"
                  className="mr-ticker-row-main action-button-reset"
                  onClick={() => onSelectTicker(ticker)}
                >
                  <span className="mr-ticker-rank">#{pageStart + index + 1}</span>
                  <span className="mr-ticker-symbol-cell">
                    <strong>{ticker.symbol}</strong>
                    <small>{ticker.name || ticker.symbol}</small>
                  </span>
                  <span className="mr-ticker-number">{formatPrice(ticker.close)}</span>
                  <span className={`mr-ticker-number${changeClass}`.trim()}>{formatChange(ticker.change_pct)}</span>
                  <span className="mr-ticker-number">{compactTurnover(ticker.avg_turnover_20d)}</span>
                  <span className="mr-ticker-intervals">
                    {(ticker.intervals ?? []).length === 0 ? (
                      <small className="warning-value">无数据</small>
                    ) : (
                      (ticker.intervals ?? []).map((iv) => (
                        <span key={iv} className="mr-ticker-interval-pill">{iv}</span>
                      ))
                    )}
                  </span>
                </button>
                <span className="mr-ticker-actions">
                  <IntentLink href={`/market-data/kline?symbol=${encodeURIComponent(ticker.symbol)}&interval=${encodeURIComponent(ticker.interval)}`}>
                    <Button size="small" type="text" icon={<AreaChartOutlined />} title="进入 K 线页" />
                  </IntentLink>
                  <Button size="small" type="text" icon={<ThunderboltOutlined />} title="选择该标的" onClick={() => onSelectTicker(ticker)} />
                </span>
              </div>
            );
          })}
        </div>
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={loading ? "正在读取市场榜单" : "当前市场暂无 1d 行情，先执行市场同步。"}
        />
      )}

      <footer className="mr-ticker-board-foot">
        <span className="mr-ticker-board-summary">
          当前第 {page} / {totalPages} 页，每页 {pageSize} 条；累计 {totalCount.toLocaleString()} 条。
        </span>
        <span>更新时间：{tickers[0]?.latest_bar_time ? formatDateTime(tickers[0].latest_bar_time) : "—"}</span>
        <span className="mr-ticker-pager" aria-label="市场合约分页">
          <Button
            size="small"
            icon={<LeftOutlined />}
            disabled={page <= 1}
            onClick={() => onPageChange(Math.max(1, page - 1))}
          >
            上一页
          </Button>
          <span className="mr-ticker-pager-status">{page} / {totalPages}</span>
          <Button
            size="small"
            icon={<RightOutlined />}
            disabled={page >= totalPages}
            onClick={() => onPageChange(Math.min(totalPages, page + 1))}
          >
            下一页
          </Button>
        </span>
      </footer>
    </article>
  );
}
