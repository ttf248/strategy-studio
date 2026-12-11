"use client";

import React from "react";
import { Button, Pagination } from "antd";
import type { SignalTradeRecord } from "@/lib/api-types/signals";
import { formatDate } from "./utils";

const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: "$", HKD: "HK$", CNY: "¥", EUR: "€", GBP: "£", JPY: "¥", KRW: "₩",
};

function formatAmount(da: number | undefined | null, currency?: string | null): string {
  if (da == null) return "—";
  const currencyCode = currency ?? "";
  const sym = CURRENCY_SYMBOLS[currencyCode] ?? (currencyCode ? `${currencyCode} ` : "");
  const sign = da >= 0 ? "+" : "";
  return `${sign}${sym}${da.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

type SignalTradeRecordsProps = {
  records: SignalTradeRecord[];
  loading?: boolean;
  error?: string | null;
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onRetry?: () => void | Promise<void>;
};

export const SignalTradeRecords = React.memo(function SignalTradeRecords({
  records,
  loading = false,
  error = null,
  page,
  pageSize,
  total,
  onPageChange,
  onRetry,
}: SignalTradeRecordsProps) {
  return (
    <section className="signal-card">
      <header className="signal-card-header">
        <strong>交易记录</strong>
        <small>已平仓信号段，按离场时间排序。</small>
      </header>
      <div className="signal-trade-records-wrap">
        {loading && records.length === 0 ? (
          <div className="signal-trade-records-status">正在加载交易记录…</div>
        ) : error && records.length === 0 ? (
          <div className="signal-trade-records-status">
            <div>{error}</div>
            {onRetry ? (
              <div className="signal-trade-records-actions">
                <Button size="small" onClick={() => { void onRetry(); }}>重试</Button>
              </div>
            ) : null}
          </div>
        ) : total === 0 ? (
          <div className="signal-trade-records-status">当前筛选条件下暂无已平仓交易记录。</div>
        ) : (
          <>
            <div className="signal-trade-records" role="table">
              <div className="signal-trade-records-row is-header" role="row">
                <span>合约</span>
                <span>方向</span>
                <span>入场</span>
                <span>离场</span>
                <span>盈亏</span>
              </div>
              {records.map((rec, idx) => (
                <div
                  key={`${rec.symbol}-${rec.exit_time}-${idx}`}
                  className="signal-trade-records-row"
                  role="row"
                >
                  <span>
                    <strong>{rec.name}</strong>
                    <small>{rec.symbol}</small>
                  </span>
                  <span>{rec.direction_label}</span>
                  <span>{formatDate(rec.entry_time)}</span>
                  <span>{formatDate(rec.exit_time)}</span>
                  <span className={(rec.delta_amount ?? 0) >= 0 ? "value-up" : "value-down"}>
                    {formatAmount(rec.delta_amount, rec.currency)}
                  </span>
                </div>
              ))}
            </div>
            {error ? (
              <div className="signal-trade-records-inline-error">{error}</div>
            ) : null}
          </>
        )}
        {total > pageSize && (
          <div className="signal-trade-records-pagination">
            <Pagination
              current={page}
              pageSize={pageSize}
              total={total}
              onChange={onPageChange}
              showSizeChanger={false}
              size="small"
            />
          </div>
        )}
      </div>
    </section>
  );
});
