"use client";

import { InfoCircleOutlined } from "@ant-design/icons";
import { Tooltip } from "antd";
import type { PoolMetricHint } from "@/lib/dca-pool-metrics";

/** 指标说明的三段式正文：是什么、怎么看、注意。列表悬停提示和列头提示共用。 */
export function PoolMetricHintContent({ hint }: { hint: PoolMetricHint }) {
  return <div className="dca-pool-hint">
    <p>{hint.meaning}</p>
    <p><b>怎么看</b>{hint.reading}</p>
    {hint.note && <p><b>注意</b>{hint.note}</p>}
  </div>;
}

/** 排序下拉项：悬停显示指标的业务含义。选项文字保持独立节点，搜索过滤与点击选择不受影响。 */
export function DcaPoolSortOption({ label, hint }: { label: string; hint?: PoolMetricHint }) {
  if (!hint) return <span>{label}</span>;
  return <Tooltip title={<><strong>{label}</strong><PoolMetricHintContent hint={hint} /></>} placement="right" align={{ offset: [12, 0] }} styles={{ root: { maxWidth: 380 } }}>
    <span className="dca-pool-sort-option"><span>{label}</span><InfoCircleOutlined aria-hidden /></span>
  </Tooltip>;
}
