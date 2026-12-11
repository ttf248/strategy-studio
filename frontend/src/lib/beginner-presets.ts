export type BacktestLaunchPreset = {
  symbol?: string;
  interval?: string;
  strategyKind?: string;
  templateId?: number;
};

export function buildBacktestLaunchHref(preset: BacktestLaunchPreset): string {
  const searchParams = new URLSearchParams();
  if (preset.symbol) {
    searchParams.set("symbol", preset.symbol);
  }
  if (preset.interval) {
    searchParams.set("interval", preset.interval);
  }
  if (preset.strategyKind) {
    searchParams.set("strategy_kind", preset.strategyKind);
  }
  if (preset.templateId !== undefined) {
    searchParams.set("template_id", String(preset.templateId));
  }
  return `/backtests?${searchParams.toString()}`;
}
