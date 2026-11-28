import { Empty, Skeleton, Space, Tag } from "antd";
import { memo, useMemo } from "react";
import {
  eventTypeLabels,
  formatCell,
  formatScalar,
  payloadFieldLabels,
} from "@/lib/report-detail-format";

type EventsSectionProps = {
  events: Array<Record<string, unknown>>;
  detailsLoaded: boolean;
};

type EventGroup = {
  eventType: string;
  label: string;
  count: number;
  items: Array<Record<string, unknown>>;
};

function readEventField(event: Record<string, unknown>, ...keys: string[]): unknown {
  for (const key of keys) {
    if (event[key] !== undefined) {
      return event[key];
    }
  }
  return undefined;
}

function groupEvents(events: Array<Record<string, unknown>>): EventGroup[] {
  const groups = new Map<string, EventGroup>();
  for (const event of events) {
    const eventType = String(readEventField(event, "event_type", "EventType") ?? "unknown");
    let group = groups.get(eventType);
    if (!group) {
      group = {
        eventType,
        label: eventTypeLabels[eventType] ?? formatCell(eventType),
        count: 0,
        items: [],
      };
      groups.set(eventType, group);
    }
    group.count += 1;
    group.items.push(event);
  }
  // 出现次数多的排在前面；同类按时间顺序
  return Array.from(groups.values())
    .map((group) => ({
      ...group,
      items: [...group.items].sort((a, b) => {
        const aTime = String(readEventField(a, "event_time", "EventTime", "time", "Time") ?? "");
        const bTime = String(readEventField(b, "event_time", "EventTime", "time", "Time") ?? "");
        if (aTime < bTime) return -1;
        if (aTime > bTime) return 1;
        return 0;
      }),
    }))
    .sort((a, b) => b.count - a.count);
}

function formatEventDetails(payload: unknown) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return <span style={{ color: "var(--ink-3)" }}>无补充说明</span>;
  }
  const entries = Object.entries(payload as Record<string, unknown>)
    .filter(([key]) => key !== "Date")
    .filter(([, value]) => value !== null && value !== undefined && value !== "");
  if (entries.length === 0) {
    return <span style={{ color: "var(--ink-3)" }}>无补充说明</span>;
  }
  return (
    <Space size={[6, 6]} wrap>
      {entries.map(([key, value]) => (
        <Tag key={key} variant="filled">
          {payloadFieldLabels[key] ?? key}：{formatScalar(key, value)}
        </Tag>
      ))}
    </Space>
  );
}

export function EventsSectionImpl({ events, detailsLoaded }: EventsSectionProps) {
  // groupEvents(events) 内部用 sort + reduce，每 render 都跑一遍
  // 引用稳定时 cache 住结果。
  const groups = useMemo(() => groupEvents(events), [events]);

  return (
    <section className="section-card">
      <header className="rd-section-head">
        <h3 className="rd-section-title">事件背景</h3>
        <span className="rd-section-meta">共 {events.length} 条 / {groups.length} 类</span>
      </header>
      <div className="rd-section-body">
        {!detailsLoaded ? (
          <Skeleton active paragraph={{ rows: 4 }} />
        ) : events.length === 0 ? (
          <Empty description="本次没有额外事件记录" />
        ) : (
          <div className="rd-event-groups">
            {groups.map((group) => (
              <details key={group.eventType} className="rd-event-group" open={group.count <= 3}>
                <summary className="rd-event-group-summary">
                  <span className="tag-pill tone-info">{group.label}</span>
                  <span className="rd-event-group-count">{group.count} 笔</span>
                  <span className="rd-event-group-hint">点击展开</span>
                </summary>
                <div className="rd-event-group-body">
                  <table className="table-clean rd-event-table">
                    <thead>
                      <tr>
                        <th>时间</th>
                        <th style={{ width: 100 }}>价格</th>
                        <th>补充说明</th>
                      </tr>
                    </thead>
                    <tbody>
                      {group.items.map((event, index) => {
                        const eventTime = readEventField(event, "event_time", "EventTime", "time", "Time");
                        const eventPrice = readEventField(event, "price", "Price");
                        const payload = readEventField(event, "payload", "Payload");
                        return (
                          <tr key={`${String(eventTime ?? "")}-${index}`}>
                            <td style={{ color: "var(--ink-3)", fontSize: 12 }}>{formatCell(eventTime)}</td>
                            <td className="table-cell-numeric">{formatCell(eventPrice)}</td>
                            <td style={{ fontSize: 12, color: "var(--ink-3)" }}>
                              {formatEventDetails(payload)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </details>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染。EventsSection 内部对 events 跑 groupEvents
// (sort + reduce) + 多次 .map()。2 个 props 都是稳定引用 (events 来自
// report，detailsLoaded 是 boolean)；prop 没变就跳过整个函数体。
export const EventsSection = memo(EventsSectionImpl);
