"use client";

import type { SummaryTag } from "@/lib/page-summary";

// 健康度状态到 tag 色调的映射，集中给分市场条 / 汇总卡状态 pill 复用。
export function healthTone(status: string): SummaryTag["tone"] {
  if (status === "ok") return "success";
  if (status === "attention") return "warning";
  return "default";
}

export function healthClassName(status: string): string {
  if (status === "ok") return "tone-success";
  if (status === "attention") return "tone-warning";
  return "";
}

// 把 [{ interval, freshness_floor_date, health_label }] 渲染为 SummaryTag 列表，
// 给分市场条内的"周期 pill"使用。
export function buildIntervalHealthTags(
  rows: Array<{
    interval: string;
    freshness_floor_date: string;
    health: string;
    health_label: string;
  }>,
): SummaryTag[] {
  return rows.map((row) => ({
    key: `interval-health-${row.interval}`,
    label: `${row.interval} ${row.freshness_floor_date || "无数据"} · ${row.health_label}`,
    tone: healthTone(row.health),
  }));
}