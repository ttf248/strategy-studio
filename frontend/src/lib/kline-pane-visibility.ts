export const KLINE_PANES_STORAGE_KEY = "strategy-studio.kline-panes.v1";
export const KLINE_PANE_KEYS = ["volume", "macd", "atr", "rsi", "stochastic", "volume_ma", "obv", "dca-profit"] as const;
export type KlinePaneKey = typeof KLINE_PANE_KEYS[number];
export type KlinePaneOption = { key: KlinePaneKey; label: string };

/** 只保存关闭的副图；新增加的指标默认可见，主图永远不参与关闭。 */
export function parseHiddenKlinePanes(value: string | null): KlinePaneKey[] {
  try {
    const parsed: unknown = JSON.parse(value ?? "[]");
    return Array.isArray(parsed) ? KLINE_PANE_KEYS.filter(key => parsed.includes(key)) : [];
  } catch { return []; }
}

export function changeHiddenKlinePanes(hidden: readonly KlinePaneKey[], keys: readonly KlinePaneKey[], visible: boolean): KlinePaneKey[] {
  const next = new Set(hidden);
  for (const key of keys) { if (visible) next.delete(key); else next.add(key); }
  return KLINE_PANE_KEYS.filter(key => next.has(key));
}

const EVENT = "studio:kline-panes-change";
let volatileSnapshot: string | null = null;
export const getServerPaneSnapshot = () => "[]";
export function getPaneSnapshot(): string {
  if (volatileSnapshot !== null) return volatileSnapshot;
  try { return window.localStorage.getItem(KLINE_PANES_STORAGE_KEY) ?? "[]"; } catch { return "[]"; }
}
export function setKlinePanesVisible(keys: readonly KlinePaneKey[], visible: boolean) {
  const value = JSON.stringify(changeHiddenKlinePanes(parseHiddenKlinePanes(getPaneSnapshot()), keys, visible));
  try { window.localStorage.setItem(KLINE_PANES_STORAGE_KEY, value); volatileSnapshot = null; }
  catch { volatileSnapshot = value; }
  window.dispatchEvent(new Event(EVENT));
}
export function subscribeKlinePanes(listener: () => void): () => void {
  const storage = (event: StorageEvent) => {
    if (event.key !== null && event.key !== KLINE_PANES_STORAGE_KEY) return;
    volatileSnapshot = null;
    listener();
  };
  window.addEventListener(EVENT, listener);
  window.addEventListener("storage", storage);
  return () => { window.removeEventListener(EVENT, listener); window.removeEventListener("storage", storage); };
}
