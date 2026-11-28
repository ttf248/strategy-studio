"use client";

/**
 * 子任务 5："逐窗口对比表"（截图样表 1）。
 *
 * - 整行可点击（行级 data-window-id），点击触发 ``onSelectWindow``
 *   回调；父组件负责把当前选中窗口写入 URL ?window=<label> 并滚动到
 *   K 线区。
 * - A 股色（涨红跌绿），与原 ``tone-pos / tone-neg``（绿涨红跌）
 *   平行不互相覆盖，沿用池级 HTML 报告同套色板。
 */

import { Empty } from "antd";
import { memo } from "react";
import { formatPercent } from "@/lib/format-utils";
import type { CliReportWindow } from "@/lib/api-types/research";

type WindowTableProps = {
  windows: CliReportWindow[];
  selectedWindowLabel: string | null;
  onSelectWindow: (windowLabel: string) => void;
};

function tone(value: number | null | undefined): "win-up" | "win-down" | "" {
  if (value == null || Number.isNaN(value) || value === 0) return "";
  return value > 0 ? "win-up" : "win-down";
}

export function WindowTableImpl({ windows, selectedWindowLabel, onSelectWindow }: WindowTableProps) {
  if (windows.length === 0) {
    return <Empty description="该报告没有窗口对比数据。" />;
  }
  return (
    <section className="report-window-table-section section-card" data-testid="report-window-table">
      <header>
        <h3 className="report-window-table-title">逐窗口对比</h3>
        <p className="report-window-table-note">
          每行一个窗口。颜色按 A 股惯例（涨红跌绿）；点击行后下方 K 线区会跳到该窗口。
        </p>
      </header>
      <div className="table-wrap">
        <table className="report-window-table">
          <thead>
            <tr>
              <th>窗口</th>
              <th>市场环境</th>
              <th className="num">买入持有</th>
              <th className="num">策略收益</th>
              <th className="num">超额收益</th>
              <th className="num">年化</th>
              <th className="num">胜率</th>
            </tr>
          </thead>
          <tbody>
            {windows.map((row) => {
              const isSelected = row.window_label === selectedWindowLabel;
              return (
                <tr
                  key={row.window_label || row.report_id}
                  data-window-id={row.window_label}
                  data-report-id={row.report_id}
                  className={`window-row${isSelected ? " is-selected" : ""}`}
                  onClick={() => row.window_label && onSelectWindow(row.window_label)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && row.window_label) {
                      onSelectWindow(row.window_label);
                    }
                  }}
                  tabIndex={0}
                  role="button"
                  aria-pressed={isSelected}
                >
                  <td>{row.window_label || "—"}</td>
                  <td>{row.window_regime || "—"}</td>
                  <td className={`num ${tone(row.buy_hold_return_pct)}`}>
                    {formatPercent(row.buy_hold_return_pct)}
                  </td>
                  <td className={`num ${tone(row.net_return_pct)}`}>
                    {formatPercent(row.net_return_pct)}
                  </td>
                  <td className={`num ${tone(row.excess_return_pct)}`}>
                    {formatPercent(row.excess_return_pct)}
                  </td>
                  <td className={`num ${tone(row.annual_return_pct)}`}>
                    {formatPercent(row.annual_return_pct)}
                  </td>
                  <td className="num">{formatPercent(row.win_rate_pct)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state (tab 切换、
// modal 打开/关闭、note saving、download 状态、收藏状态等) 任何
// setState 都会让这里重渲染。父级已把 onSelectWindow 包成 useCallback
// (handleSelectWindow)，引用稳定；prop 没变就能跳过整个组件函数体。
export const WindowTable = memo(WindowTableImpl);
