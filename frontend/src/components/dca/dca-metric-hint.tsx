"use client";
import { Tooltip } from "antd";
import { InfoCircleOutlined } from "@ant-design/icons";
import type { ReactNode } from "react";

export function DcaMetricHint({ children, title }: { children?: ReactNode; title: ReactNode }) {
  return <Tooltip title={title}><span tabIndex={0} className="dca-metric-hint">{children ?? <InfoCircleOutlined />}</span></Tooltip>;
}
