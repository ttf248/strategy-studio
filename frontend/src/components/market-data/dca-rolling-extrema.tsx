"use client";

import { ROLLING_STRATEGIES, rollingDuration, type RollingRow, type RollingStrategy, type RollingWindow } from "@/lib/dca-rolling";
import { formatNumber, formatPercent, returnClass } from "./dca-format";

export type RollingWindowSelection = { window: RollingWindow; strategy: RollingStrategy; label: string };
const POINTS = [
  ["highest_return", "最高收益率", true], ["lowest_return", "最低收益率", true],
  ["highest_profit", "最高收益金额", false], ["lowest_profit", "最低收益金额", false],
] as const;

export function DcaRollingExtrema({ rows, months, strategy, currency, onSelect }: {
  rows: RollingRow[]; months: number; strategy: RollingStrategy; currency: string;
  onSelect: (selection: RollingWindowSelection) => void;
}) {
  const row = rows.find(item => item.strategy === strategy);
  const label = ROLLING_STRATEGIES.find(item => item.key === strategy)!.label;
  const extrema = row?.extrema;
  const choose = (window: RollingWindow, reason: string) => onSelect({ window, strategy, label: reason });
  return <section className="dca-rolling-section dca-rolling-extrema" aria-label="所选期限关键时刻">
    <div className="dca-performance-heading"><h3>持有{rollingDuration(months)} · 关键时刻</h3><span>{label} · {currency}</span></div>
    <p>各项极值可能来自不同起点，仅为历史统计。</p>
    {!row?.sample_count ? <p role="status">本期限没有有效窗口，无法统计极值。</p> : <>
      {(["terminal", "path"] as const).map(group => <section key={group} aria-label={group === "terminal" ? "持满后的结果极值" : "持有过程中的极值"}>
        <h4>{group === "terminal" ? "持满后的结果" : "持有过程中的极值"}</h4>
        <div className="dca-performance-grid">
          {POINTS.map(([key, title, rate]) => {
            const entry = extrema?.[group][key];
            if (!entry) return null;
            const reason = `${group === "terminal" ? "期末" : "途中"}${title}`;
            return <article key={key} aria-label={reason}>
              <header><h5>{title}</h5><strong className={returnClass(entry.value)}>{rate ? formatPercent(entry.value) : formatNumber(entry.value)}</strong></header>
              <time dateTime={entry.point.date}>{entry.point.date}</time>
              <dl><div><dt>{rate ? "同日收益" : "同日收益率"}</dt><dd className={returnClass(rate ? entry.point.profit : entry.point.return_pct)}>{rate ? `${formatNumber(entry.point.profit)} ${currency}` : formatPercent(entry.point.return_pct)}</dd></div>
                <div><dt>累计注资</dt><dd>{formatNumber(entry.point.invested_amount)} {currency}</dd></div></dl>
              <button type="button" className="dca-extreme-window" aria-label={`查看${reason}窗口明细`} onClick={() => choose(entry.window, reason)}>{entry.window.start_date} ～ {entry.window.end_date} ↗</button>
            </article>;
          })}
          {group === "path" && <>
            <article className="dca-performance-drawdown" aria-label="途中最大净值回撤">
              <header><h5>最大净值回撤</h5><strong>{extrema?.path.max_drawdown ? formatPercent(extrema.path.max_drawdown.value) : "未发生回撤"}</strong></header>
              {extrema?.path.max_drawdown && <><dl>
                <div><dt>峰值日</dt><dd>{extrema.path.max_drawdown.drawdown.peak_date}</dd></div>
                <div><dt>谷底日</dt><dd>{extrema.path.max_drawdown.drawdown.trough_date}</dd></div>
                <div><dt>首次修复</dt><dd>{extrema.path.max_drawdown.drawdown.recovery_date ?? "截至窗口到期尚未修复"}</dd></div></dl>
                <button type="button" className="dca-extreme-window" aria-label="查看最大净值回撤窗口明细" onClick={() => choose(extrema.path.max_drawdown!.window, "最大净值回撤")}>{extrema.path.max_drawdown.window.start_date} ～ {extrema.path.max_drawdown.window.end_date} ↗</button></>}
            </article>
            {extrema?.path.largest_return_retreat && <article className="dca-performance-drawdown" aria-label="期末最大回落">
              <header><h5>期末较途中最高收益率最大回落</h5><strong>{formatNumber(extrema.path.largest_return_retreat.value)} 个百分点</strong></header>
              <dl><div><dt>峰值日</dt><dd>{extrema.path.largest_return_retreat.peak.date}</dd></div>
                <div><dt>峰值收益率</dt><dd>{formatPercent(extrema.path.largest_return_retreat.peak.return_pct)}</dd></div>
                <div><dt>期末收益率</dt><dd>{formatPercent(extrema.path.largest_return_retreat.window.return_pct)}</dd></div></dl>
              <button type="button" className="dca-extreme-window" aria-label="查看期末最大回落窗口明细" onClick={() => choose(extrema.path.largest_return_retreat!.window, "期末最大回落")}>{extrema.path.largest_return_retreat.window.start_date} ～ {extrema.path.largest_return_retreat.window.end_date} ↗</button>
            </article>}
          </>}
        </div>
      </section>)}
    </>}
    <details><summary>四算法极值对照 · {rollingDuration(months)}</summary>
      <p>期末极值比较持满后的账户结果；过程极值比较首笔注资至到期的每日收盘累计收益，含现金、股息及已发生费用。</p>
      <p>金额均为 {currency}；不同算法和窗口的实际注资可能不同，金额极值与收益率极值独立统计。</p>
      <div className="dca-rolling-table-scroll"><table className="data-table"><thead><tr><th>算法</th><th>期末收益率最低～最高</th><th>期末金额最低～最高</th><th>途中收益率最低～最高</th><th>途中金额最低～最高</th><th>最大净值回撤</th><th>最大回落（百分点）</th></tr></thead>
        <tbody>{ROLLING_STRATEGIES.map(item => {
          const value = rows.find(r => r.strategy === item.key)?.extrema;
          return <tr key={item.key}><td>{item.label}</td><td>{formatPercent(value?.terminal.lowest_return?.value)} ～ {formatPercent(value?.terminal.highest_return?.value)}</td>
            <td>{formatNumber(value?.terminal.lowest_profit?.value)} ～ {formatNumber(value?.terminal.highest_profit?.value)}</td>
            <td>{formatPercent(value?.path.lowest_return?.value)} ～ {formatPercent(value?.path.highest_return?.value)}</td>
            <td>{formatNumber(value?.path.lowest_profit?.value)} ～ {formatNumber(value?.path.highest_profit?.value)}</td>
            <td>{value?.path.max_drawdown ? formatPercent(value.path.max_drawdown.value) : rows.find(r => r.strategy === item.key)?.sample_count ? "未发生回撤" : "—"}</td>
            <td>{formatNumber(value?.path.largest_return_retreat?.value)}</td></tr>;
        })}</tbody></table></div>
    </details>
  </section>;
}
