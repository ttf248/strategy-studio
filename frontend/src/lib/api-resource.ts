"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, isApiAbortError, isApiError } from "@/lib/api";

type ApiResourceEntry<T> = {
  data: T | null;
  error: Error | null;
  promise: Promise<T | null> | null;
  revision: number;
  controller: AbortController | null;
  lastFetchedAt: number;
  failureCount: number;
  lastAccessedAt: number;
  cacheTimer: number | null;
  abortTimer: number | null;
  listeners: Set<() => void>;
};

type ApiResourceState<T> = {
  data: T | null;
  error: string | null;
  loading: boolean;
  validating: boolean;
  ready: boolean;
  refresh: () => Promise<T | null>;
};

type ApiResourceOptions<T> = {
  enabled?: boolean;
  staleTimeMs?: number;
  cacheTimeMs?: number;
  maxEntries?: number;
  requestInit?: RequestInit;
  loader?: (signal: AbortSignal) => Promise<T>;
};

const resourceStore = new Map<string, ApiResourceEntry<unknown>>();
const DEFAULT_STALE_TIME_MS = 10_000;
const DEFAULT_CACHE_TIME_MS = 5 * 60_000;
const DEFAULT_MAX_ENTRIES = 80;

function now(): number {
  return Date.now();
}

function getEntry<T>(key: string): ApiResourceEntry<T> {
  const existing = resourceStore.get(key) as ApiResourceEntry<T> | undefined;
  if (existing) return existing;
  const created: ApiResourceEntry<T> = {
    data: null,
    error: null,
    promise: null,
    revision: 0,
    controller: null,
    lastFetchedAt: 0,
    failureCount: 0,
    lastAccessedAt: now(),
    cacheTimer: null,
    abortTimer: null,
    listeners: new Set(),
  };
  resourceStore.set(key, created as ApiResourceEntry<unknown>);
  return created;
}

function notify<T>(entry: ApiResourceEntry<T>) {
  for (const listener of entry.listeners) listener();
}

async function fetchResource<T>(key: string, path: string, requestInit?: RequestInit, loader?: (signal: AbortSignal) => Promise<T>): Promise<T | null> {
  const entry = getEntry<T>(key);
  entry.lastAccessedAt = now();
  if (entry.promise) return entry.promise;
  const requestRevision = entry.revision;
  entry.controller = new AbortController();
  entry.promise = (loader ? loader(entry.controller.signal) : apiFetch<T>(path, { ...requestInit, signal: entry.controller.signal }))
    .then((data) => {
      if (entry.revision !== requestRevision) return entry.data;
      entry.data = data;
      entry.error = null;
      entry.failureCount = 0;
      entry.lastFetchedAt = now();
      return data;
    })
    .catch((error) => {
      if (entry.revision !== requestRevision) return entry.data;
      if (isApiAbortError(error)) {
        throw error;
      }
      entry.failureCount += 1;
      entry.error = error instanceof Error ? error : new Error("请求失败");
      throw entry.error;
    })
    .finally(() => {
      entry.promise = null;
      entry.controller = null;
      notify(entry);
    });
  notify(entry);
  return entry.promise;
}

export function invalidateApiResource(key: string): void {
  const entry = getEntry(key);
  // 保留可见数据；失效前发出的响应不能恢复旧目录或覆盖新的错误状态。
  // 在途请求结束时会通知订阅者，再按新版本读取，仍复用同一个在途请求。
  entry.revision += 1;
  entry.error = null;
  entry.failureCount = 0;
  entry.lastFetchedAt = 0;
  entry.lastAccessedAt = now();
  notify(entry);
}

export function clearAllApiResources(): void {
  for (const [key, entry] of resourceStore) {
    entry.revision += 1;
    entry.controller?.abort("capabilities changed");
    entry.controller = null;
    entry.promise = null;
    entry.data = null;
    entry.error = null;
    entry.lastFetchedAt = 0;
    entry.failureCount = 0;
    if (entry.listeners.size) notify(entry);
    else {
      if (entry.cacheTimer !== null) window.clearTimeout(entry.cacheTimer);
      if (entry.abortTimer !== null) window.clearTimeout(entry.abortTimer);
      resourceStore.delete(key);
    }
  }
}

function isFresh<T>(entry: ApiResourceEntry<T>, staleTimeMs: number | undefined): boolean {
  if (entry.data === null || !staleTimeMs || staleTimeMs <= 0) return false;
  return now() - entry.lastFetchedAt < staleTimeMs;
}

function evictLeastRecentlyUsed(maxEntries: number): void {
  if (resourceStore.size <= maxEntries) return;
  const removable = Array.from(resourceStore.entries())
    .filter(([, entry]) => entry.listeners.size === 0 && !entry.promise)
    .sort((left, right) => left[1].lastAccessedAt - right[1].lastAccessedAt);
  for (const [key, entry] of removable) {
    if (resourceStore.size <= maxEntries) break;
    if (entry.cacheTimer !== null) window.clearTimeout(entry.cacheTimer);
    resourceStore.delete(key);
  }
}

function scheduleCacheRemoval<T>(key: string, entry: ApiResourceEntry<T>, cacheTimeMs: number, maxEntries: number): void {
  if (entry.cacheTimer !== null) {
    window.clearTimeout(entry.cacheTimer);
    entry.cacheTimer = null;
  }
  if (entry.controller && entry.listeners.size === 0) {
    // StrictMode 的卸载/重订阅发生在同一轮；延后确认无人订阅才取消请求。
    entry.abortTimer = window.setTimeout(() => {
      entry.abortTimer = null;
      if (entry.listeners.size === 0) entry.controller?.abort("unmounted");
    }, 0);
  }
  entry.cacheTimer = window.setTimeout(() => {
    if (entry.listeners.size === 0) {
      resourceStore.delete(key);
    }
  }, Math.max(0, cacheTimeMs));
  evictLeastRecentlyUsed(maxEntries);
}

function subscribeResource<T>(
  key: string,
  listener: () => void,
  cacheTimeMs: number,
  maxEntries: number,
): () => void {
  const entry = getEntry<T>(key);
  entry.lastAccessedAt = now();
  if (entry.abortTimer !== null) {
    window.clearTimeout(entry.abortTimer);
    entry.abortTimer = null;
  }
  if (entry.cacheTimer !== null) {
    window.clearTimeout(entry.cacheTimer);
    entry.cacheTimer = null;
  }
  entry.listeners.add(listener);
  return () => {
    entry.listeners.delete(listener);
    scheduleCacheRemoval(key, entry, cacheTimeMs, maxEntries);
  };
}

export function useApiResource<T>(
  key: string,
  path: string,
  options: ApiResourceOptions<T> = {},
): ApiResourceState<T> {
  const {
    enabled = true,
    staleTimeMs = DEFAULT_STALE_TIME_MS,
    cacheTimeMs = DEFAULT_CACHE_TIME_MS,
    maxEntries = DEFAULT_MAX_ENTRIES,
    requestInit,
    loader,
  } = options;
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const listener = () => setVersion((value) => value + 1);
    return subscribeResource<T>(key, listener, cacheTimeMs, maxEntries);
  }, [cacheTimeMs, key, maxEntries]);

  const refresh = useCallback(async (force = true) => {
    const currentEntry = getEntry<T>(key);
    if (!enabled) return currentEntry.data;
    if (!force && !currentEntry.error && isFresh(currentEntry, staleTimeMs)) return currentEntry.data;
    if (force && !currentEntry.promise) currentEntry.failureCount = 0;
    try {
      return await fetchResource<T>(key, path, requestInit, loader);
    } catch (error) {
      if (isApiAbortError(error)) {
        return currentEntry.data;
      }
      return null;
    }
  }, [enabled, key, path, requestInit, staleTimeMs, loader]);

  useEffect(() => {
    if (!enabled) return;
    const currentEntry = getEntry<T>(key);
    if (currentEntry.promise) return;
    if (currentEntry.error) {
      const error = currentEntry.error;
      const transient = isApiError(error) && error.code !== "MODULE_DISABLED" && (
        error.code === "NETWORK_ERROR" || error.code === "TIMEOUT" ||
        error.status === 502 || error.status === 503 || error.status === 504
      );
      // 每次显式刷新最多补一次瞬时故障重试；参数错误和持续故障交给用户重试。
      if (!transient || currentEntry.failureCount > 1) return;
      const timer = window.setTimeout(() => { void refresh(false); }, 1000);
      return () => window.clearTimeout(timer);
    }
    if (currentEntry.data === null || !isFresh(currentEntry, staleTimeMs)) void refresh(false);
  }, [enabled, version, key, refresh, staleTimeMs]);

  const currentEntry = getEntry<T>(key);
  return {
    data: currentEntry.data,
    error: currentEntry.error?.message ?? null,
    loading: enabled && currentEntry.data === null && currentEntry.error === null,
    validating: Boolean(currentEntry.promise),
    ready: currentEntry.data !== null || currentEntry.error !== null,
    refresh,
  };
}
