// 周期排序权重：15m 优先于 1d 优先于 1m。1m 是细粒度研究用的，权重最低。
// beginner-presets (新手推荐标的的 availableIntervals 排序) 和
// templates-view (策略模板分组排序) 共享同一份排序口径：
// 加新周期时改这一处即可。
export const INTERVAL_RANK: Record<string, number> = {
  "15m": 0,
  "1d": 1,
  "1m": 2,
};

const FALLBACK_INTERVAL_RANK = 99;

/**
 * 按研究场景的优先级比较两个周期 key。
 * 适用于 Array.sort 的回调；未收录的 key 排到末尾。
 */
export function compareIntervalRank(a: string, b: string): number {
  return (INTERVAL_RANK[a] ?? FALLBACK_INTERVAL_RANK) - (INTERVAL_RANK[b] ?? FALLBACK_INTERVAL_RANK);
}
