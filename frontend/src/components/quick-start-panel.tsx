"use client";

import { ExperimentOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { Alert, Button, Form, Input, InputNumber, Select, message } from "antd";
import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { MarketDataSignalDefinition } from "@/lib/api-types/market-data";
import { useApiResource } from "@/lib/api-resource";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";

// 信号目录默认事件过滤：复用 backtests-view 里的判定逻辑，
// 按事件名包含 buy/sell/golden/death 等关键词区分入场/出场事件。
function defaultSignalEventTypes(definition: MarketDataSignalDefinition | null | undefined, mode: "entry" | "exit"): string[] {
  if (!definition) return [];
  const keywords = mode === "entry"
    ? ["buy", "golden", "rebound", "breakout"]
    : ["sell", "death", "fall", "breakdown"];
  return definition.event_types.filter((item) => keywords.some((keyword) => item.includes(keyword)));
}

// 首页快速开始面板：默认信号回测的最小表单。
// 字段：标的、信号、周期、回看天数、初始资金。
// 提交时复用后端 /api/backtests 接口，模式固定为 signal_event。
const SIGNAL_CATALOG_KEY = "dashboard:signals:catalog";
// useApiResource 尚未返回数据时 signalResource.data 是 null；用模块级常量
// 作 fallback 避免每次 render 都新建一个 [] 引用，让下游依赖 signalDefinitions
// 的 useMemo 失效。
const EMPTY_SIGNAL_DEFINITIONS: MarketDataSignalDefinition[] = [];
// stats.backtest_by_interval 为空时回退到这些周期；提到模块级以保证引用稳定，
// 让依赖 supportedIntervals 的 intervalOptions useMemo 真正生效。
const FALLBACK_INTERVALS: string[] = ["1d", "15m", "1m"];

type QuickStartFormValues = {
  symbol: string;
  signal_key: string;
  interval: string;
  lookback_days?: number;
  initial_capital?: number;
};

type QuickStartPanelProps = {
  stats: {
    backtest_instrument_count: number;
    instrument_count: number;
    backtest_by_interval: Array<{ interval: string }>;
  };
  onClose: () => void;
  onSubmitted: () => void;
};

export function QuickStartPanel({ stats, onClose, onSubmitted }: QuickStartPanelProps) {
  const [form] = Form.useForm<QuickStartFormValues>();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [messageApi, contextHolder] = message.useMessage();
  const intervals = useMemo(
    () => stats.backtest_by_interval.map((item) => item.interval),
    [stats.backtest_by_interval],
  );
  const supportedIntervals = intervals.length > 0 ? intervals : FALLBACK_INTERVALS;

  // 拉取信号目录，复用 /api/market-data/signals/catalog。
  const signalResource = useApiResource<MarketDataSignalDefinition[]>(
    SIGNAL_CATALOG_KEY,
    "/api/market-data/signals/catalog",
  );
  const signalDefinitions = signalResource.data ?? EMPTY_SIGNAL_DEFINITIONS;
  const watchedSignalKey: string = Form.useWatch("signal_key", form) ?? "composite_daily_signal";
  const watchedInterval: string = Form.useWatch("interval", form) ?? "1d";
  const selectedSignal = useMemo(
    () => signalDefinitions.find((item) => item.key === watchedSignalKey) ?? signalDefinitions[0],
    [signalDefinitions, watchedSignalKey],
  );

  // 当信号切换时，按信号支持周期过滤 interval 下拉默认。
  useEffect(() => {
    if (!selectedSignal) return;
    const supported = selectedSignal.supported_intervals ?? [];
    const allowed = supported.filter((item) => supportedIntervals.includes(item));
    const next = allowed[0] ?? supported[0] ?? "1d";
    if (next !== watchedInterval) {
      form.setFieldValue("interval", next);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedSignal?.key]);

  const signalSelectOptions = useMemo(
    () => signalDefinitions.map((item) => ({
      value: item.key,
      label: item.display_name,
    })),
    [signalDefinitions],
  );
  const intervalOptions = useMemo(() => supportedIntervals.map((interval) => ({
    value: interval,
    label: interval,
    disabled: selectedSignal ? !(selectedSignal.supported_intervals ?? []).includes(interval) : false,
  })), [selectedSignal, supportedIntervals]);

  async function onFinish(values: QuickStartFormValues) {
    setSubmitError(null);
    setSubmitting(true);
    try {
      const signalKey = values.signal_key || selectedSignal?.key || "composite_daily_signal";
      const signal = signalDefinitions.find((item) => item.key === signalKey) ?? selectedSignal;
      const interval = values.interval || signal?.supported_intervals?.[0] || "1d";
      const entryEvents = defaultSignalEventTypes(signal, "entry");
      const exitEvents = defaultSignalEventTypes(signal, "exit");
      const lookbackDays = values.lookback_days ?? 365;
      const initialCapital = values.initial_capital ?? 100000;
      const submitted = await apiFetch<{ job_id: number }>("/api/backtests", {
        method: "POST",
        body: JSON.stringify({
          symbol: values.symbol.trim().toUpperCase(),
          interval,
          backtest_mode: "signal",
          strategy_kind: "signal_event",
          signal_key: signalKey,
          signal_parameters: signal?.default_parameters,
          entry_event_types: entryEvents,
          exit_event_types: exitEvents,
          market_data_provider: "yahoo",
          market_data_adjustment_kind: "raw",
          lookback_days: lookbackDays,
          initial_capital: initialCapital,
          jobs: 1,
          description: `首页快速开始 · ${signal?.display_name ?? signalKey}`,
        }),
      });
      messageApi.success(`信号回测已提交，编号 #${submitted.job_id}`);
      onSubmitted();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : "提交失败";
      setSubmitError(message);
      messageApi.error(message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="section-card bt-config-stage is-dense quick-start-panel" aria-label="快速开始">
      {contextHolder}
      <header className="bt-panel-head">
        <div>
          <span className="wb-kicker">快速开始</span>
          <h2 className="bt-panel-title">
            <ExperimentOutlined /> 信号回测快捷提交
          </h2>
        </div>
        <div className="bt-panel-actions">
          <a
            href={buildBacktestLaunchHref({ interval: watchedInterval })}
          >
            <Button>进入完整回测页</Button>
          </a>
          <Button onClick={onClose}>收起</Button>
        </div>
      </header>
      <div className="bt-panel-body">
        {submitError ? <Alert type="error" message={submitError} showIcon style={{ marginBottom: 12 }} /> : null}
        <Form<QuickStartFormValues>
          form={form}
          layout="vertical"
          initialValues={{
            signal_key: "composite_daily_signal",
            interval: "1d",
            lookback_days: 365,
            initial_capital: 100000,
          }}
          onFinish={onFinish}
        >
          <div className="form-grid-3">
            <Form.Item
              name="symbol"
              label="标的代码"
              rules={[{ required: true, message: "请输入标的代码" }]}
            >
              <Input placeholder="例如 SPY / 510300" />
            </Form.Item>
            <Form.Item
              name="signal_key"
              label="信号"
              rules={[{ required: true }]}
            >
              <Select
                showSearch
                optionFilterProp="label"
                options={signalSelectOptions}
              />
            </Form.Item>
            <Form.Item
              name="interval"
              label="周期"
              rules={[{ required: true }]}
            >
              <Select options={intervalOptions} />
            </Form.Item>
            <Form.Item name="lookback_days" label="回看天数">
              <InputNumber min={30} max={3650} style={{ width: "100%" }} />
            </Form.Item>
            <Form.Item name="initial_capital" label="初始资金">
              <InputNumber min={1000} step={1000} style={{ width: "100%" }} />
            </Form.Item>
            <Form.Item label=" ">
              <Button
                type="primary"
                htmlType="submit"
                icon={<ThunderboltOutlined />}
                loading={submitting}
                block
              >
                提交信号回测
              </Button>
            </Form.Item>
          </div>
          {selectedSignal ? (
            <p className="quick-start-hint">
              当前信号：<strong>{selectedSignal.display_name}</strong>
              。支持周期 {selectedSignal.supported_intervals.join(" / ")}，事件类型 {selectedSignal.event_types.join(" / ")}。
            </p>
          ) : null}
        </Form>
      </div>
    </section>
  );
}