"use client";

import { Alert, Button, Card, Result, Tag } from "antd";
import type { ReactNode } from "react";

export function StatusTag({ value, label }: { value: string; label?: ReactNode }) {
  const color =
    value === "succeeded" || value === "ok" || value === "completed" || value === "active" || value === "ready"
      ? "green"
      : value === "failed" || value === "down"
        ? "red"
        : value === "partially_failed" || value === "warning"
          ? "gold"
        : value === "running"
          ? "blue"
          : value === "queued" || value === "cancel_requested"
            ? "gold"
            : value === "skipped"
              ? "default"
            : value === "cancelled"
              ? "default"
              : "default";
  return <Tag color={color}>{label ?? value ?? "-"}</Tag>;
}

export function FormatPercent({ value }: { value: unknown }) {
  const numeric = Number(value ?? 0);
  const toneClass = numeric > 0 ? "positive-value" : numeric < 0 ? "negative-value" : "";
  return <span className={toneClass}>{`${numeric.toFixed(2)}%`}</span>;
}

export function PageErrorState({
  title = "页面暂时不可用",
  description,
  actionLabel = "重新加载",
  onRetry,
}: {
  title?: string;
  description: ReactNode;
  actionLabel?: string;
  onRetry?: () => void;
}) {
  return (
    <Card size="small" className="section-card state-card">
      <Result
        status="error"
        title={title}
        subTitle={description}
        extra={
          onRetry ? (
            <Button type="primary" onClick={onRetry}>
              {actionLabel}
            </Button>
          ) : null
        }
      />
    </Card>
  );
}

export function InlineErrorBanner({
  message,
  onRetry,
  retryLabel = "重新读取",
}: {
  message: ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <Alert
      className="inline-error-banner"
      type="warning"
      showIcon
      title="部分数据暂时不可用"
      description={message}
      action={
        onRetry ? (
          <Button size="small" onClick={onRetry}>
            {retryLabel}
          </Button>
        ) : undefined
      }
    />
  );
}
