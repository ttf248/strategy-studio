"use client";
import { useEffect, useRef, useState } from "react";
import { apiFetch, apiStream, ApiError } from "@/lib/api";
import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import {
  resolveDisplayRollingResult,
  shouldAutoRunRolling,
  type RollingContext,
  type RollingEvent,
  type RollingProgress,
  type RollingResult,
  type RollingStartStep,
  type RollingStudyStatus,
} from "@/lib/dca-rolling";

type StudyState = {
  key: string;
  status: RollingStudyStatus;
  context: RollingContext | null;
  result: RollingResult | null;
  error: string | null;
  completed: number;
  total: number;
  elapsed_ms: number;
  progress_pct: number;
  remaining_ms: number | null;
  stage: RollingProgress["stage"];
};

function rollingError(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.status === 404) return "定投胜率接口尚未加载，请重启后端 API 后重试。";
  return error instanceof Error ? error.message : fallback;
}

export function useDcaRolling(
  symbol: string,
  parameters: DcaParameters,
  startStep: RollingStartStep,
  enabled: boolean,
  onComplete: (symbol: string) => void,
) {
  const body = JSON.stringify({ symbol, ...parameters, start_step: startStep });
  const [revisions, setRevisions] = useState<Record<string, number>>({});
  const key = `${body}:${revisions[symbol] ?? 0}`;
  const [states, setStates] = useState<Record<string, StudyState>>({});
  const [lastResults, setLastResults] = useState<Record<string, RollingResult>>({});
  const requested = useRef<string | null>(null);
  const pendingNextRun = useRef<boolean>(false);
  const run = useRef<() => void>(() => { requested.current = body; });
  const cancel = useRef<() => void>(() => {});
  const complete = useRef(onComplete);
  useEffect(() => { complete.current = onComplete; }, [onComplete]);
  useEffect(() => {
    if (!symbol || !enabled) return;
    let active = true;
    let context: RollingContext | null = null;
    let running = false;
    let execution: AbortController | null = null;
    const controller = new AbortController();
    const empty = (): StudyState => ({
      key,
      status: "loading",
      context,
      result: null,
      error: null,
      completed: 0,
      total: context?.eligible_starts ?? 0,
      elapsed_ms: 0,
      progress_pct: 0,
      remaining_ms: null,
      stage: "preparing",
    });
    const publish = (value: StudyState) => setStates((previous) => ({ ...previous, [symbol]: value }));
    const rememberResult = (data: RollingResult) => setLastResults((previous) => ({ ...previous, [symbol]: data }));
    const execute = async (automatic = false) => {
      if (!active || running || !context || context.status !== "ready") return;
      if (context.result) {
        rememberResult(context.result);
        publish({ ...empty(), status: "done", result: context.result });
        complete.current(symbol);
        return;
      }
      running = true;
      execution = new AbortController();
      const signal = execution.signal;
      publish({ ...empty(), status: "running" });
      let receivedResult = false;
      try {
        await apiStream<RollingEvent>(
          "/api/market-data/dca-rolling",
          {
            method: "POST",
            retries: 0,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...JSON.parse(body), fingerprint: context.fingerprint, automatic }),
            signal,
            timeoutMs: Math.min(2_000_000_000, Math.max(30 * 60_000, context.estimated_ms * 3)),
          },
          (event) => {
            if (!active || signal.aborted) return;
            if (event.type === "error") throw new Error(event.message);
            if (event.type === "result") {
              receivedResult = true;
              context = { ...context!, result: event.data };
              rememberResult(event.data);
              publish({ ...empty(), status: "done", result: event.data, elapsed_ms: event.data.elapsed_ms });
              complete.current(symbol);
            } else {
              publish({
                ...empty(),
                status: "running",
                completed: event.completed,
                total: event.total,
                elapsed_ms: event.elapsed_ms,
                progress_pct: event.progress_pct,
                remaining_ms: event.remaining_ms,
                stage: event.stage,
              });
            }
          },
        );
        if (active && !receivedResult && !signal.aborted) {
          throw new Error("研究连接已结束，但没有收到完整结果，请重新计算。");
        }
      } catch (error) {
        if (active) {
          publish({
            ...empty(),
            status: signal.aborted ? "cancelled" : "error",
            error: signal.aborted ? null : rollingError(error, "定投胜率计算失败"),
          });
        }
      } finally {
        running = false;
        execution = null;
      }
    };
    run.current = () => {
      requested.current = body;
      if (context) void execute(false);
    };
    cancel.current = () => {
      requested.current = null;
      pendingNextRun.current = false;
      execution?.abort();
    };
    const timer = window.setTimeout(() => {
      publish(empty());
      apiFetch<RollingContext>("/api/market-data/dca-rolling-context", {
        method: "POST",
        body,
        signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        retries: 0,
        timeoutMs: 60_000,
      })
        .then((plan) => {
          if (!active) return;
          context = plan;
          if (plan.result) {
            rememberResult(plan.result);
          }
          publish({
            ...empty(),
            status: plan.result ? "done" : plan.status === "insufficient" ? "insufficient" : "ready",
            result: plan.result,
          });
          if (plan.result) {
            pendingNextRun.current = false;
            complete.current(symbol);
            return;
          }
          const manualRequested = requested.current === body || pendingNextRun.current;
          pendingNextRun.current = false;
          const decision = shouldAutoRunRolling(plan, manualRequested);
          if (decision.run) {
            void execute(decision.automatic);
          }
        })
        .catch((error: unknown) => {
          pendingNextRun.current = false;
          if (active) publish({ ...empty(), status: "error", error: rollingError(error, "研究范围读取失败") });
        });
    }, 150);
    return () => {
      active = false;
      window.clearTimeout(timer);
      controller.abort();
      execution?.abort();
      if (running) {
        setStates((previous) =>
          previous[symbol]?.key === key && previous[symbol].status === "running"
            ? { ...previous, [symbol]: { ...previous[symbol], status: "cancelled" } }
            : previous,
        );
      }
    };
  }, [body, enabled, key, symbol]);
  const current = states[symbol]?.key === key ? states[symbol] : null;
  const status: RollingStudyStatus = current?.status ?? "loading";
  const resolved = resolveDisplayRollingResult(current?.result ?? null, lastResults[symbol] ?? null, status);
  return {
    status,
    context: current?.context ?? null,
    result: current?.result ?? null,
    displayResult: resolved.result,
    isStale: resolved.stale,
    error: current?.error ?? null,
    completed: current?.completed ?? 0,
    total: current?.total ?? 0,
    elapsed_ms: current?.elapsed_ms ?? 0,
    progress_pct: current?.progress_pct ?? 0,
    remaining_ms: current?.remaining_ms ?? null,
    stage: current?.stage ?? "preparing",
    begin: () => run.current(),
    requestNextRun: () => {
      pendingNextRun.current = true;
    },
    cancel: () => cancel.current(),
    retry: () => {
      requested.current = body;
      setRevisions((previous) => ({ ...previous, [symbol]: (previous[symbol] ?? 0) + 1 }));
    },
  };
}
