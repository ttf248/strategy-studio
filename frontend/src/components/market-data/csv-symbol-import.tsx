"use client";

import { Checkbox, Table, Tag, Upload } from "antd";
import type { UploadProps } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useMemo, useState } from "react";
import {
  buildCsvMembersPayload,
  mapYahooQuoteToMembers,
  parseYahooQuoteCsv,
  type CsvMemberDraft,
  type MappedMember,
  type YahooQuoteCsvParseResult,
  type YahooQuoteRow,
} from "@/lib/csv-yahoo-quote";

export type CsvSymbolImportPanelProps = {
  onChange: (members: CsvMemberDraft[]) => void;
};

type PanelState =
  | { kind: "empty" }
  | { kind: "error"; message: string }
  | { kind: "parsed"; fileName: string; rows: MappedMember[] };

function mapErrorMessage(result: YahooQuoteCsvParseResult, fallback: string): string {
  return result.error?.message ?? fallback;
}

export function CsvSymbolImportPanel({ onChange }: CsvSymbolImportPanelProps) {
  const [state, setState] = useState<PanelState>({ kind: "empty" });
  const [include, setInclude] = useState<boolean[]>([]);
  const [parsing, setParsing] = useState(false);

  const apply = useCallback(
    (next: PanelState, nextInclude: boolean[]) => {
      setState(next);
      setInclude(nextInclude);
      const payload = next.kind === "parsed"
        ? buildCsvMembersPayload(next.rows, nextInclude)
        : [];
      onChange(payload);
    },
    [onChange],
  );

  const handleParsed = useCallback(
    (fileName: string, rows: YahooQuoteRow[]) => {
      const mapped = mapYahooQuoteToMembers(rows);
      const nextInclude = mapped.map((row) => !(row.isIndex || !row.hasName || row.duplicateOf));
      apply({ kind: "parsed", fileName, rows: mapped }, nextInclude);
    },
    [apply],
  );

  const uploadProps: UploadProps = useMemo(() => ({
    accept: ".csv,text/csv",
    multiple: false,
    showUploadList: false,
    beforeUpload: (file) => {
      setParsing(true);
      const reader = new FileReader();
      reader.onerror = () => {
        apply({ kind: "error", message: "读取文件失败，请重试。" }, []);
        setParsing(false);
      };
      reader.onload = () => {
        setParsing(false);
        const text = typeof reader.result === "string"
          ? reader.result
          : new TextDecoder("utf-8").decode(reader.result as ArrayBuffer);
        const result = parseYahooQuoteCsv(text);
        if (result.error || result.rows.length === 0) {
          apply(
            { kind: "error", message: mapErrorMessage(result, "CSV 解析后没有有效数据行。") },
            [],
          );
          return;
        }
        handleParsed(file.name, result.rows);
      };
      reader.readAsText(file, "utf-8");
      return Upload.LIST_IGNORE;
    },
  }), [handleParsed, apply]);

  const includeAll = useCallback(() => {
    if (state.kind !== "parsed") return;
    apply(state, state.rows.map((row) => !row.duplicateOf));
  }, [state, apply]);

  const includeOnlyTradable = useCallback(() => {
    if (state.kind !== "parsed") return;
    apply(state, state.rows.map((row) => !row.isIndex && !row.duplicateOf));
  }, [state, apply]);

  const clearAll = useCallback(() => {
    if (state.kind !== "parsed") return;
    apply(state, state.rows.map(() => false));
  }, [state, apply]);

  const toggleRow = useCallback(
    (index: number, checked: boolean) => {
      if (state.kind !== "parsed") return;
      const next = [...include];
      next[index] = checked;
      apply(state, next);
    },
    [state, include, apply],
  );

  const selectedCount = include.filter(Boolean).length;

  const columns: ColumnsType<MappedMember> = [
    {
      title: "包含",
      key: "include",
      width: 64,
      render: (_, row, index) => (
        <Checkbox
          checked={include[index] ?? false}
          disabled={Boolean(row.duplicateOf)}
          onChange={(event) => toggleRow(index, event.target.checked)}
          aria-label={`包含 ${row.symbol}`}
        />
      ),
    },
    {
      title: "合约代码",
      dataIndex: "symbol",
      key: "symbol",
      render: (value: string, row) => (
        <div className="md-pool-csv-symbol">
          <strong>{value}</strong>
          {row.isIndex ? <Tag color="orange">指数</Tag> : null}
          {row.duplicateOf ? <Tag color="red">重复</Tag> : null}
        </div>
      ),
    },
    { title: "名称", dataIndex: "name", key: "name" },
    { title: "市场", dataIndex: "marketCode", key: "marketCode", width: 76 },
    { title: "交易所", dataIndex: "exchange", key: "exchange", width: 86 },
    { title: "排序", dataIndex: "rank", key: "rank", width: 64, align: "right" },
    { title: "来源行", dataIndex: "rowNumber", key: "rowNumber", width: 72, align: "right" },
  ];

  if (state.kind === "error") {
    return (
      <div className="md-pool-csv-panel">
        <Upload.Dragger {...uploadProps} disabled={parsing} className="md-pool-csv-dropzone">
          <p className="ant-upload-text">点击或拖拽 CSV 文件到这里</p>
          <p className="ant-upload-hint">支持 Yahoo Finance 富报价导出，仅在本地浏览器解析</p>
        </Upload.Dragger>
        <div className="md-pool-csv-status md-pool-csv-status-error" role="alert">
          {state.message}
        </div>
      </div>
    );
  }

  if (state.kind === "empty") {
    return (
      <div className="md-pool-csv-panel">
        <Upload.Dragger {...uploadProps} disabled={parsing} className="md-pool-csv-dropzone">
          <p className="ant-upload-text">点击或拖拽 CSV 文件到这里</p>
          <p className="ant-upload-hint">支持 Yahoo Finance 富报价导出，仅在本地浏览器解析</p>
        </Upload.Dragger>
        <p className="md-pool-csv-help">列名按「代码 / 名称 / 市场」匹配，与列顺序无关；指数行默认不勾选。</p>
      </div>
    );
  }

  return (
    <div className="md-pool-csv-panel">
      <Upload.Dragger {...uploadProps} disabled={parsing} className="md-pool-csv-dropzone md-pool-csv-dropzone-compact">
        <p className="ant-upload-text">{state.fileName}</p>
        <p className="ant-upload-hint">点击或拖拽新文件替换</p>
      </Upload.Dragger>
      <div className="md-pool-csv-summary" role="status">
        已解析 <strong>{state.rows.length}</strong> 行，将导入 <strong>{selectedCount}</strong> 个成员。
        {state.rows.some((row) => row.isIndex) ? (
          <span className="md-pool-csv-hint">指数行默认不勾选，可在下方手动勾选。</span>
        ) : null}
      </div>
      <div className="md-pool-csv-toolbar" aria-label="批量勾选">
        <button type="button" onClick={includeAll} className="md-pool-csv-toolbar-btn">全选</button>
        <button type="button" onClick={includeOnlyTradable} className="md-pool-csv-toolbar-btn">仅保留非指数</button>
        <button type="button" onClick={clearAll} className="md-pool-csv-toolbar-btn">全不选</button>
      </div>
      <Table<MappedMember>
        rowKey={(row) => `${row.symbol}-${row.rowNumber}`}
        size="small"
        columns={columns}
        dataSource={state.rows}
        pagination={{ pageSize: 10, showSizeChanger: false, showTotal: (total) => `共 ${total} 行` }}
        scroll={{ x: 720, y: 320 }}
      />
    </div>
  );
}
