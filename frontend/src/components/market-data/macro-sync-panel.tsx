"use client";

/**
 * 宏观全量同步表单片段。
 *
 * 从 BatchSyncPanel 拆分出来，作为行情数据页「宏观全量同步」模式的内容区。
 */

import { Button } from "antd";

type MacroSyncPanelProps = {
  macroSubmitting: "fx" | "yield" | null;
  macroSummary?: {
    series_count?: number;
    latest_data_date?: string;
    missing_count?: number;
    stale_count?: number;
    status?: string;
    health_label?: string;
  };
  onMacroSync: (category: "fx" | "yield") => void;
};

export function MacroSyncPanel({ macroSubmitting, macroSummary, onMacroSync }: MacroSyncPanelProps) {
  const macroLatestLabel = macroSummary?.latest_data_date
    ? new Date(macroSummary.latest_data_date).toLocaleString("zh-CN")
    : "—";

  return (
    <div className="md-macro-form">
      <div className="bt-block-grid is-three">
        <div className="mr-mini-cell">
          <span>序列数</span>
          <strong>{(macroSummary?.series_count ?? 0).toLocaleString()}</strong>
        </div>
        <div className="mr-mini-cell">
          <span>最新数据</span>
          <strong>{macroLatestLabel}</strong>
        </div>
        <div className="mr-mini-cell">
          <span>缺失 / 陈旧</span>
          <strong>{`${macroSummary?.missing_count ?? 0} / ${macroSummary?.stale_count ?? 0}`}</strong>
        </div>
      </div>

      <div className="bt-block-grid is-two">
        <Button
          type="primary"
          size="middle"
          loading={macroSubmitting === "fx"}
          onClick={() => onMacroSync("fx")}
          block
        >
          汇率全量同步
        </Button>
        <Button
          size="middle"
          loading={macroSubmitting === "yield"}
          onClick={() => onMacroSync("yield")}
          block
        >
          国债收益率全量同步
        </Button>
      </div>

      <div className="md-form-hint">
        汇率与收益率按类别全量补齐；任一通道失败会保留已成功写入的序列。
      </div>
    </div>
  );
}
