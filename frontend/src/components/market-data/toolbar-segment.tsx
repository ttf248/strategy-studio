"use client";


import { memo } from "react";


export function ToolbarSegmentImpl({
  label,
  hideLabel,
  options,
  value,
  onChange,
}: {
  label: string;
  hideLabel?: boolean;
  options: Array<{ key: string; label: string; disabled?: boolean }>;
  value: string;
  onChange: (next: string) => void;
}) {
  if (options.length === 0) {
    return (
      <div className="kline-toolbar-segment">
        {!hideLabel && label ? <span className="kline-toolbar-label">{label}</span> : null}
        <div className="kline-segment">
          <button type="button" className="kline-segment-item is-disabled" disabled>
            暂无
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="kline-toolbar-segment">
      {!hideLabel && label ? <span className="kline-toolbar-label">{label}</span> : null}
      <div className="kline-segment">
        {options.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`kline-segment-item${value === item.key ? " is-active" : ""}${item.disabled ? " is-disabled" : ""}`}
            disabled={item.disabled}
            onClick={() => onChange(item.key)}
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export const ToolbarSegment = memo(ToolbarSegmentImpl);
