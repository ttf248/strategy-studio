"use client";

/**
 * 子任务 5："指标解读表"（截图样表 2）。
 *
 * - 11 个核心指标，按 4 档解读：远超 / 跑赢 / 持平 / 跑输。
 * - 解读阈值固定（与池级 HTML 报告 ``_interpretation_table`` 同源），
 *   不让前端做策略回测解释权；仅做"展示层"。
 * - A 股色数值列（涨红跌绿）；解读列 tone-up / tone-down 标签。
 */

import { Empty } from "antd";
import { memo } from "react";
import { formatPercent } from "@/lib/format-utils";
import type { CliReportWindow } from "@/lib/api-types/research";

type InterpretationTableProps = {
  windows: CliReportWindow[];
};

const NUMBER_FORMAT = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });

type MetricRow = {
  label: string;
  value: string;
  tone: "win-up" | "win-down" | "";
  interpretation: "远超" | "跑赢" | "持平" | "跑输";
  detail: string;
};

function mean(values: Array<number | null | undefined>): number | null {
  const filtered = values.filter(
    (value): value is number => value != null && !Number.isNaN(value),
  );
  if (filtered.length === 0) return null;
  return filtered.reduce((sum, value) => sum + value, 0) / filtered.length;
}

function interpret(
  value: number | null,
  higherIsBetter: boolean,
  thresholds: [number, number] = [0, 0],
): { interpretation: MetricRow["interpretation"]; detail: string } {
  if (value == null) {
    return { interpretation: "持平", detail: "数据缺失，按持平处理。" };
  }
  const [upper, lower] = thresholds;
  if (higherIsBetter) {
    if (value >= upper) {
      return { interpretation: "远超", detail: `高于阈值 ${upper}，显著超过基准。` };
    }
    if (value > lower) {
      return { interpretation: "跑赢", detail: `在 ${lower} ~ ${upper} 之间，略有优势。` };
    }
    if (value === 0) return { interpretation: "持平", detail: "与基准持平。" };
    return { interpretation: "跑输", detail: `低于 ${lower}，相对基准落后。` };
  }
  if (value <= lower) {
    return { interpretation: "远超", detail: `低于阈值 ${lower}，风险控制显著好于基准。` };
  }
  if (value < upper) {
    return { interpretation: "跑赢", detail: `在 ${lower} ~ ${upper} 之间，风险略低。` };
  }
  if (value === 0) return { interpretation: "持平", detail: "与基准持平。" };
  return { interpretation: "跑输", detail: `高于 ${upper}，风险显著偏大。` };
}

function formatAmount(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return NUMBER_FORMAT.format(value);
}

function tone(value: number | null | undefined): "win-up" | "win-down" | "" {
  if (value == null || Number.isNaN(value) || value === 0) return "";
  return value > 0 ? "win-up" : "win-down";
}

export function InterpretationTableImpl({ windows }: InterpretationTableProps) {
  if (windows.length === 0) {
    return <Empty description="该报告没有解读数据。" />;
  }
  const avgBuyHold = mean(windows.map((w) => w.buy_hold_return_pct));
  const avgNet = mean(windows.map((w) => w.net_return_pct));
  const avgExcess = mean(windows.map((w) => w.excess_return_pct));
  const avgAnnual = mean(windows.map((w) => w.annual_return_pct));
  const avgWinRate = mean(windows.map((w) => w.win_rate_pct));
  const avgDrawdown = mean(windows.map((w) => w.max_drawdown_pct));
  const avgSharpe = mean(windows.map((w) => w.sharpe_ratio));
  const avgPeak = mean(windows.map((w) => w.peak_return_pct_in_window));
  const avgTrough = mean(windows.map((w) => w.trough_return_pct_in_window));
  const positiveRatio = (() => {
    const flags = windows
      .map((w) => w.net_return_pct)
      .filter((value): value is number => value != null);
    if (flags.length === 0) return null;
    return (flags.filter((value) => value > 0).length / flags.length) * 100;
  })();
  const avgFinalEquity = mean(windows.map((w) => w.trade_count));

  const rows: MetricRow[] = [
    {
      label: "平均买入持有收益",
      value: formatPercent(avgBuyHold),
      tone: tone(avgBuyHold),
      ...interpret(avgBuyHold, true, [20, 0]),
    },
    {
      label: "平均策略收益",
      value: formatPercent(avgNet),
      tone: tone(avgNet),
      ...interpret(avgNet, true, [20, 0]),
    },
    {
      label: "平均超额收益",
      value: formatPercent(avgExcess),
      tone: tone(avgExcess),
      ...interpret(avgExcess, true, [10, -10]),
    },
    {
      label: "平均年化",
      value: formatPercent(avgAnnual),
      tone: tone(avgAnnual),
      ...interpret(avgAnnual, true, [8, 0]),
    },
    {
      label: "平均胜率",
      value: formatPercent(avgWinRate),
      tone: tone(avgWinRate),
      ...interpret(avgWinRate, true, [50, 30]),
    },
    {
      label: "正收益样本占比",
      value: formatPercent(positiveRatio),
      tone: tone(positiveRatio),
      ...interpret(positiveRatio, true, [70, 50]),
    },
    {
      label: "平均成交笔数",
      value: formatAmount(avgFinalEquity),
      tone: "",
      ...interpret(avgFinalEquity, true, [250000, 200000]),
    },
    {
      label: "平均最大回撤",
      value: formatPercent(avgDrawdown),
      tone: tone(avgDrawdown),
      ...interpret(avgDrawdown, false, [-25, -40]),
    },
    {
      label: "平均夏普",
      value: avgSharpe == null ? "—" : avgSharpe.toFixed(2),
      tone: tone(avgSharpe),
      ...interpret(avgSharpe, true, [0.5, 0]),
    },
    {
      label: "窗口期最高浮盈",
      value: formatPercent(avgPeak),
      tone: tone(avgPeak),
      ...interpret(avgPeak, true, [20, 5]),
    },
    {
      label: "窗口期最深浮亏",
      value: formatPercent(avgTrough),
      tone: tone(avgTrough),
      ...interpret(avgTrough, false, [-10, -25]),
    },
  ];

  return (
    <section className="report-interpretation-section section-card" data-testid="report-interpretation">
      <header>
        <h3 className="report-interpretation-title">指标解读</h3>
        <p className="report-interpretation-note">
          基于「逐窗口对比」做 4 档解读：远超 / 跑赢 / 持平 / 跑输。阈值参考 realistic 执行档位与 5 年窗口的常见范围。
        </p>
      </header>
      <div className="table-wrap">
        <table className="report-interpretation-table">
          <thead>
            <tr>
              <th>指标</th>
              <th className="num">数值</th>
              <th>解读</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label}>
                <td>{row.label}</td>
                <td className={`num ${row.tone}`}>{row.value}</td>
                <td>
                  <span className={`interp-tag interp-${row.interpretation}`}>
                    {row.interpretation}
                  </span>
                  <span className="interp-detail">{row.detail}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state (tab 切换、
// modal 打开/关闭、run metrics 折叠等) 任何 setState 都会让这里重渲染。
// InterpretationTable 内部跑 12 次 windows.map()，windows 引用稳定时
// 直接跳过整个函数体。
export const InterpretationTable = memo(InterpretationTableImpl);
