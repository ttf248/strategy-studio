import type { RecentSignalSegment } from "@/lib/api-types/signals";

export type IndexedSignalSegment = {
  item: RecentSignalSegment;
  startIndex: number;
  endIndex: number;
  startsBeforeData: boolean;
  endsAfterData: boolean;
};

/** 日 K 按交易日定位；跨越加载边界的区间仍保留，进行中段延伸至最新观察日。 */
export function indexSignalSegments(segments: readonly RecentSignalSegment[], bars: readonly { bar_time: string }[]): IndexedSignalSegment[] {
  if (!bars.length) return [];
  const dates = bars.map((bar) => bar.bar_time.slice(0, 10));
  const lowerBound = (date: string, inclusive: boolean) => {
    let left = 0;
    let right = dates.length;
    while (left < right) {
      const middle = (left + right) >>> 1;
      if (dates[middle] < date || (inclusive && dates[middle] === date)) left = middle + 1;
      else right = middle;
    }
    return left;
  };
  return segments.flatMap((item) => {
    const start = item.start_time?.slice(0, 10);
    const end = (item.signal_status === 1 ? item.latest_date || dates.at(-1)! : item.end_time)?.slice(0, 10);
    if (!start || !end || start > end || end < dates[0] || start > dates.at(-1)!) return [];
    const startIndex = lowerBound(start, false);
    const endIndex = lowerBound(end, true) - 1;
    if (startIndex > endIndex) return [];
    return [{ item, startIndex, endIndex, startsBeforeData: start < dates[0], endsAfterData: end > dates.at(-1)! }];
  });
}

export type SegmentCardSpan = { left: number; right: number };

/** 卡片对齐所属区间的中心，过窄区间用小标签；相互覆盖时另起一行。 */
export function layoutSegmentCards(spans: readonly SegmentCardSpan[], width: number) {
  const laneEnds: number[] = [];
  return spans.map((span, index) => ({ ...span, index })).sort((a, b) => a.left - b.left || a.right - b.right).map((span) => {
    const cardWidth = Math.min(width, 304, Math.max(48, span.right - span.left - 12));
    const left = Math.max(0, Math.min(width - cardWidth, (span.left + span.right - cardWidth) / 2));
    let lane = laneEnds.findIndex((end) => end + 6 <= left);
    if (lane < 0) lane = laneEnds.length;
    laneEnds[lane] = left + cardWidth;
    return { index: span.index, left, width: cardWidth, lane };
  });
}
