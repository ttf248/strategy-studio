import { memo, useMemo, useState } from "react";
import { Button, Empty, Skeleton } from "antd";
import {
  formatCell,
  tradeSideLabels,
  tradeTypeLabels,
} from "@/lib/report-detail-format";

type TradeRow = {
  trade_time: string;
  side: string;
  price: number;
  quantity: number;
  amount: number;
  fee: number;
  slippage_cost: number;
  trade_type: string;
  note: string;
  pnl: number | null;
  cumulative_pnl: number | null;
  cumulative_return_pct: number | null;
  [key: string]: unknown;
};

type TradesSectionProps = {
  trades: TradeRow[];
  detailsLoaded: boolean;
};

const COLLAPSE_THRESHOLD = 20;

function readTradeField(trade: Record<string, unknown>, ...keys: string[]): unknown {
  for (const key of keys) {
    if (trade[key] !== undefined) {
      return trade[key];
    }
  }
  return undefined;
}

function readTradeTime(trade: Record<string, unknown>): string {
  const candidate = readTradeField(trade, "trade_time", "TradeTime", "time", "filled_at", "FilledAt") ?? "";
  return formatCell(candidate);
}

function compareTradeTimeDesc(a: Record<string, unknown>, b: Record<string, unknown>): number {
  const aTime = String(readTradeField(a, "trade_time", "TradeTime", "time", "filled_at", "FilledAt") ?? "");
  const bTime = String(readTradeField(b, "trade_time", "TradeTime", "time", "filled_at", "FilledAt") ?? "");
  if (aTime < bTime) return 1;
  if (aTime > bTime) return -1;
  return 0;
}

/** 格式化盈亏数值：正数绿色带+号，负数红色，零灰色 */
function formatPnl(value: number | null | undefined): { text: string; className: string } {
  if (value === null || value === undefined) {
    return { text: "—", className: "" };
  }
  const sign = value > 0 ? "+" : "";
  const className = value > 0 ? "up-value" : value < 0 ? "down-value" : "";
  return { text: `${sign}${value.toFixed(2)}`, className };
}

/** 格式化累计收益率 */
function formatCumReturn(value: number | null | undefined): { text: string; className: string } {
  if (value === null || value === undefined) {
    return { text: "—", className: "" };
  }
  const sign = value > 0 ? "+" : "";
  const className = value > 0 ? "up-value" : value < 0 ? "down-value" : "";
  return { text: `${sign}${value.toFixed(2)}%`, className };
}

export function TradesSectionImpl({ trades, detailsLoaded }: TradesSectionProps) {
  // trades 引用稳定时 sorted 也是稳定引用，避免每 render 都 [...trades].sort()
  // 重建数组，下游 .map() / .filter() 也能复用。
  const sorted = useMemo(
    () => [...trades].sort(compareTradeTimeDesc),
    [trades],
  );
  const needsCollapse = sorted.length > COLLAPSE_THRESHOLD;
  const [expanded, setExpanded] = useState(false);
  const visible = needsCollapse && !expanded ? sorted.slice(0, COLLAPSE_THRESHOLD) : sorted;
  const hiddenCount = sorted.length - visible.length;

  // 统计汇总：trades 引用稳定时这些值也用 useMemo 缓存
  // (否则父级 detailsLoaded 变化导致本组件重渲染时还要重算一遍)
  const summary = useMemo(() => {
    let totalPnl = 0;
    let winCount = 0;
    let lossCount = 0;
    for (const t of trades) {
      const pnl = t.pnl ?? 0;
      totalPnl += pnl;
      if (pnl > 0) winCount += 1;
      else if (pnl < 0) lossCount += 1;
    }
    return { totalPnl, winCount, lossCount };
  }, [trades]);
  const { totalPnl, winCount, lossCount } = summary;

  return (
    <section className="section-card">
      <header className="rd-section-head">
        <h3 className="rd-section-title">成交明细</h3>
        <div className="rd-section-meta-group">
          <span className="rd-section-meta">共 {sorted.length} 笔</span>
          <span className="rd-section-meta">
            盈 <span className="up-value">{winCount}</span> / 亏 <span className="down-value">{lossCount}</span>
          </span>
          <span className="rd-section-meta">
            合计 <span className={totalPnl >= 0 ? "up-value" : "down-value"}>
              {totalPnl >= 0 ? "+" : ""}{totalPnl.toFixed(2)}
            </span>
          </span>
        </div>
      </header>
      <div className="rd-section-body">
        {!detailsLoaded ? (
          <Skeleton active paragraph={{ rows: 4 }} />
        ) : sorted.length === 0 ? (
          <Empty description="本次未形成逐笔成交记录" />
        ) : (
          <div className="rd-collapsible">
            <div className="rd-collapsible-table">
              <table className="table-clean rd-trades-table">
                <thead>
                  <tr>
                    <th className="rd-trades-col-side">方向</th>
                    <th>类型</th>
                    <th>时间</th>
                    <th className="rd-trades-col-num">价格</th>
                    <th className="rd-trades-col-num">数量</th>
                    <th className="rd-trades-col-num">金额</th>
                    <th className="rd-trades-col-num">盈亏</th>
                    <th className="rd-trades-col-cumpnl">累计盈亏</th>
                    <th className="rd-trades-col-num">累计收益率</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((trade, index) => {
                    const tradeType = readTradeField(trade, "trade_type", "TradeType");
                    const tradeSide = readTradeField(trade, "side", "Side");
                    const price = readTradeField(trade, "price", "Price");
                    const quantity = readTradeField(trade, "quantity", "Quantity", "units", "Units");
                    const amount = readTradeField(trade, "amount", "Amount", "cash_flow", "CashFlow");
                    const note = readTradeField(trade, "note", "Note");
                    const pnl = trade.pnl;
                    const cumPnl = trade.cumulative_pnl;
                    const cumReturn = trade.cumulative_return_pct;
                    const pnlFmt = formatPnl(pnl);
                    const cumPnlFmt = formatPnl(cumPnl);
                    const cumReturnFmt = formatCumReturn(cumReturn);
                    const key = `${readTradeTime(trade)}-${String(tradeType ?? "")}-${index}`;
                    return (
                      <tr key={key}>
                        <td>
                          <span
                            className={`tag-pill ${
                              String(tradeSide).toLowerCase() === "buy" ? "tone-success" : "tone-warning"
                            }`}
                          >
                            {tradeSideLabels[String(tradeSide).toLowerCase()] ?? formatCell(tradeSide)}
                          </span>
                        </td>
                        <td>
                          <div className="table-cell-stack">
                            <strong>
                              {tradeTypeLabels[String(tradeType)] ?? formatCell(tradeType)}
                            </strong>
                            {note ? <span className="table-cell-note">{formatCell(note)}</span> : null}
                          </div>
                        </td>
                        <td className="rd-trades-cell-time">{readTradeTime(trade)}</td>
                        <td className="table-cell-numeric">{formatCell(price)}</td>
                        <td className="table-cell-numeric">{formatCell(quantity)}</td>
                        <td className="table-cell-numeric">{formatCell(amount)}</td>
                        <td className={`table-cell-numeric ${pnlFmt.className}`}>{pnlFmt.text}</td>
                        <td className={`table-cell-numeric ${cumPnlFmt.className}`}>{cumPnlFmt.text}</td>
                        <td className={`table-cell-numeric ${cumReturnFmt.className}`}>{cumReturnFmt.text}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {needsCollapse ? (
              <div className="rd-collapsible-footer">
                {expanded ? (
                  <Button type="link" onClick={() => setExpanded(false)}>
                    收起 · 仅显示前 {COLLAPSE_THRESHOLD} 笔
                  </Button>
                ) : (
                  <Button type="link" onClick={() => setExpanded(true)}>
                    显示更多 · 还有 {hiddenCount} 笔
                  </Button>
                )}
              </div>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state (tab 切换、
// modal 打开/关闭、note saving、download 状态、收藏状态、activeWindowLabel 等)
// 任何 setState 都会让这里重渲染。trades / detailsLoaded 都是稳定引用
// (trades 来自 report，detailsLoaded 是 boolean)；prop 没变就跳过整个函数体。
export const TradesSection = memo(TradesSectionImpl);
