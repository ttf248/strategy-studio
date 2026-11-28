"use client";

/**
 * 平台运行日志子组件。
 *
 * 从 platform-status-view 提取，包含：
 * - 日志面板（筛选工具栏 + 日志列表 + 自动滚动）
 * - 全屏日志弹窗
 */

import {
  DownloadOutlined,
  ExpandOutlined,
  PauseOutlined,
  PlayCircleOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import { Button, Input, Modal, Select } from "antd";
import { useEffect, type RefObject } from "react";

// ── 日志条目类型 ──────────────────────────────────────────────────────

type LogEntry = {
  level: string;
  raw: string;
  service: string;
  component?: string;
  message: string;
  timestamp?: string;
};

// ── 工具函数 ──────────────────────────────────────────────────────────

function parseLogLevel(line: string): string {
  const upper = line.toUpperCase();
  if (upper.includes("ERROR")) return "ERROR";
  if (upper.includes("WARN")) return "WARN";
  if (upper.includes("INFO")) return "INFO";
  return "LOG";
}

function logLevelTone(level: string): string {
  if (level === "ERROR") return "is-error";
  if (level === "WARN") return "is-warning";
  if (level === "INFO") return "is-info";
  return "is-neutral";
}

function formatLogTime(value: string | undefined): string {
  if (!value) return "—";
  return value.replace("T", " ").slice(0, 23);
}

function logEntryMessage(entry: LogEntry): string {
  return entry.message || entry.raw;
}

const logLevelOptions = [
  { label: "全部级别", value: "all" },
  { label: "INFO", value: "info" },
  { label: "WARN", value: "warn" },
  { label: "ERROR", value: "error" },
];

// ── Props ─────────────────────────────────────────────────────────────

type LogViewerProps = {
  filteredLogEntries: LogEntry[];
  logWindowLimit: number;
  logReturnedCount: number;
  logSourceCount: number;
  logSourceSummary: string;
  logLevel: string;
  logKeyword: string;
  autoScrollLogs: boolean;
  logModalOpen: boolean;
  logViewportRef: RefObject<HTMLDivElement | null>;
  onLogLevelChange: (level: string) => void;
  onLogKeywordChange: (keyword: string) => void;
  onAutoScrollToggle: () => void;
  onLogModalOpenChange: (open: boolean) => void;
  onExportLogs: () => void;
};

// ── 组件 ──────────────────────────────────────────────────────────────

export function LogViewer({
  filteredLogEntries,
  logWindowLimit,
  logReturnedCount,
  logSourceCount,
  logSourceSummary,
  logLevel,
  logKeyword,
  autoScrollLogs,
  logModalOpen,
  logViewportRef,
  onLogLevelChange,
  onLogKeywordChange,
  onAutoScrollToggle,
  onLogModalOpenChange,
  onExportLogs,
}: LogViewerProps) {
  // 自动滚动到底部
  useEffect(() => {
    if (!autoScrollLogs) return;
    const viewport = logViewportRef.current;
    if (!viewport) return;
    viewport.scrollTop = viewport.scrollHeight;
  }, [autoScrollLogs, filteredLogEntries, logViewportRef]);

  return (
    <>
      {/* 日志面板 */}
      <article className="pf-panel-card pf-log-card" aria-label="运行日志面板">
        <header className="pf-panel-head pf-log-head">
          <div className="pf-panel-title-with-icon">
            <div>
              <span className="pf-panel-kicker">Runtime Logs</span>
              <h3 className="pf-panel-title">运行日志（最新 {logWindowLimit} 条）</h3>
              <div className="pf-log-source" title={logSourceSummary}>
                {`${logSourceCount} 个日志源 · ${logReturnedCount} 行`}
              </div>
            </div>
          </div>
          <div className="pf-log-toolbar">
            <Select value={logLevel} onChange={onLogLevelChange} options={logLevelOptions} className="pf-log-level-select" />
            <Input
              value={logKeyword}
              onChange={(event) => onLogKeywordChange(event.target.value)}
              placeholder="搜索日志内容..."
              prefix={<SearchOutlined className="pf-log-search-icon" />}
              allowClear
            />
            <Button icon={autoScrollLogs ? <PauseOutlined /> : <PlayCircleOutlined />} type={autoScrollLogs ? "primary" : "default"} onClick={onAutoScrollToggle}>
              {autoScrollLogs ? "自动滚动" : "暂停滚动"}
            </Button>
            <Button icon={<ExpandOutlined />} aria-label="展开日志" onClick={() => onLogModalOpenChange(true)}>
              展开
            </Button>
          </div>
        </header>

        <div ref={logViewportRef} className="pf-log-viewport">
          {filteredLogEntries.length > 0 ? (
            filteredLogEntries.map((entry, index) => {
              const level = entry.level || parseLogLevel(entry.raw);
              return (
                <div key={`${level}:${index}:${entry.raw}`} className="pf-log-line">
                  <span className="pf-log-time">{formatLogTime(entry.timestamp)}</span>
                  <span className={`pf-log-level ${logLevelTone(level)}`}>{level}</span>
                  <span className="pf-log-component">[{entry.component || entry.service}]</span>
                  <code>{logEntryMessage(entry)}</code>
                </div>
              );
            })
          ) : (
            <div className="platform-logs-empty">
              <span className="tag-pill">暂无匹配日志</span>
              <span className="pf-log-empty-hint">
                尝试切换服务或放宽关键字；若日志接口为空，说明当前平台仍主要依赖终端输出。
              </span>
            </div>
          )}
        </div>

        <div className="pf-panel-links">
          <button type="button" className="pf-panel-link pf-panel-link-button" onClick={() => onLogModalOpenChange(true)}>
            查看完整日志
          </button>
        </div>
      </article>

      {/* 全屏日志弹窗 */}
      <Modal
        title={`运行日志 · 最新 ${logWindowLimit} 条 · ${logReturnedCount} 行`}
        open={logModalOpen}
        onCancel={() => onLogModalOpenChange(false)}
        width="90vw"
        className="pf-log-modal-top"
        styles={{ body: { padding: 0, maxHeight: "calc(100vh - 200px)", overflow: "auto" } }}
        footer={[
          <Button key="export" icon={<DownloadOutlined />} onClick={onExportLogs}>
            导出当前视图
          </Button>,
          <Button key="close" onClick={() => onLogModalOpenChange(false)}>
            关闭
          </Button>,
        ]}
      >
        {filteredLogEntries.length > 0 ? (
          <pre className="pf-log-modal-body">
            {filteredLogEntries.map((entry, index) => {
              const level = entry.level || parseLogLevel(entry.raw);
              return (
                <div key={`modal:${level}:${index}:${entry.raw}`} className="pf-log-modal-line">
                  <span className="pf-log-modal-lineno">{(index + 1).toString().padStart(4, " ")}</span>
                  <span className="pf-log-time">{formatLogTime(entry.timestamp)}</span>
                  <span className={`pf-log-level ${logLevelTone(level)}`}>{level}</span>
                  <span className="pf-log-component">[{entry.component || entry.service}]</span>
                  <code>{logEntryMessage(entry)}</code>
                </div>
              );
            })}
          </pre>
        ) : (
          <div className="platform-logs-empty pf-logs-empty-padded">
            <span className="tag-pill">暂无匹配日志</span>
            <span className="pf-log-empty-hint">
              尝试切换服务或放宽关键字；若日志接口为空，说明当前平台仍主要依赖终端输出。
            </span>
          </div>
        )}
      </Modal>
    </>
  );
}
