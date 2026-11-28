/** URL 只提供挂载初值；迟到的读取不能覆盖已经发生的字段编辑。 */
export function createMarketDataInitialParameters({ setSymbol, setInterval }: {
  setSymbol: (value: string) => void;
  setInterval: (value: string) => void;
}) {
  let initialized = false;
  let symbolEdited = false;
  let intervalEdited = false;
  return {
    initialize(query: string) {
      if (initialized) return;
      initialized = true;
      const parameters = new URLSearchParams(query);
      if (!symbolEdited) setSymbol(parameters.get("symbol")?.trim().toUpperCase() ?? "");
      if (!intervalEdited) setInterval(parameters.get("interval")?.trim() || "1d");
    },
    setSymbol(value: string) { symbolEdited = true; setSymbol(value); },
    setInterval(value: string) { intervalEdited = true; setInterval(value); },
  };
}
