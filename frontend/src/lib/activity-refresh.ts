type ActivityRefreshHost = {
  isVisible: () => boolean;
  every: (callback: () => void, intervalMs: number) => () => void;
  onVisibilityChange: (callback: () => void) => () => void;
};

export type ActivityRefreshResource = { key: string; refresh: () => Promise<unknown>; refreshOnStop?: boolean };

/** 按资源合并在途读取及终态补刷，不让一个慢资源阻塞其他统计。 */
export function createActivityRefresh({ intervalMs, resources, host, onError = console.error }: {
  intervalMs: number;
  resources: () => ActivityRefreshResource[];
  host: ActivityRefreshHost;
  onError?: (error: unknown) => void;
}) {
  let active = false;
  let disposed = false;
  const inFlight = new Map<string, Promise<unknown>>();
  const finalPending = new Set<string>();
  let visible = host.isVisible();
  let stopTimer: (() => void) | null = null;

  const flushFinal = () => {
    if (disposed || finalPending.size === 0 || !host.isVisible()) return;
    const current = new Map(resources().map(resource => [resource.key, resource]));
    for (const key of finalPending) {
      const resource = current.get(key);
      if (!resource) finalPending.delete(key);
      else if (!inFlight.has(key)) {
        finalPending.delete(key);
        run(resource, true);
      }
    }
  };
  const run = (resource: ActivityRefreshResource, final = false) => {
    if (disposed || !host.isVisible() || inFlight.has(resource.key)) return;
    const pending = Promise.resolve().then(() => {
      if (!disposed && host.isVisible()) return resource.refresh();
      if (!disposed && final) finalPending.add(resource.key);
    }).catch(onError).finally(() => {
      if (inFlight.get(resource.key) === pending) inFlight.delete(resource.key);
      flushFinal();
    });
    inFlight.set(resource.key, pending);
  };
  const refreshActive = () => { for (const resource of resources()) run(resource); };
  const updateTimer = () => {
    if (disposed || !active || !host.isVisible()) {
      stopTimer?.();
      stopTimer = null;
    } else if (!stopTimer) {
      stopTimer = host.every(() => {
        if (active) refreshActive();
      }, intervalMs);
    }
  };
  const stopVisibility = host.onVisibilityChange(() => {
    const nextVisible = host.isVisible();
    if (nextVisible === visible) return;
    visible = nextVisible;
    updateTimer();
    if (visible) {
      if (active) refreshActive();
      else flushFinal();
    }
  });

  return {
    setActive(nextActive: boolean) {
      if (disposed || nextActive === active) return;
      active = nextActive;
      if (active) finalPending.clear();
      else for (const resource of resources()) if (resource.refreshOnStop !== false) finalPending.add(resource.key);
      updateTimer();
      flushFinal();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      finalPending.clear();
      stopTimer?.();
      stopTimer = null;
      stopVisibility();
    },
  };
}
