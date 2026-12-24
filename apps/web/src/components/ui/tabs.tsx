"use client";
import * as React from "react";
import { cn } from "@/lib/utils";

/** Segmented tabs (Fluent pivot style). Scrolls sideways on phones; on wider screens it wraps, so no tab is ever cut off. */
export function Tabs<T extends string>({
  value,
  onChange,
  items,
  label,
  compact,
}: {
  value: T;
  onChange: (v: T) => void;
  items: { value: T; label: string; icon?: React.ComponentType<{ className?: string }>; count?: number }[];
  label: string;
  /** Many tabs: the ones not selected show only their icon, with the name as a tooltip. */
  compact?: boolean;
}) {
  return (
    <div className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:overflow-visible sm:px-0">
      <div
        role="tablist"
        aria-label={label}
        onKeyDown={(e) => {
          // Arrow keys move between tabs (WAI-ARIA tabs pattern); Home/End jump to the ends. RTL aware.
          const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
          if (!keys.includes(e.key)) return;
          const rtl = getComputedStyle(e.currentTarget).direction === "rtl";
          const i = items.findIndex((x) => x.value === value);
          const step = (e.key === "ArrowRight") !== rtl ? 1 : -1;
          const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (i + step + items.length) % items.length;
          e.preventDefault();
          onChange(items[next].value);
          (e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=tab]")[next])?.focus();
        }}
        className="inline-flex min-w-max gap-0.5 rounded-[10px] bg-surface-muted p-[3px] ring-1 ring-inset ring-border sm:min-w-0 sm:max-w-full sm:flex-wrap"
      >
        {items.map(({ value: v, label: l, icon: Icon, count }) => {
          const iconOnly = compact && Icon && value !== v;
          return (
            <button
              key={v}
              role="tab"
              aria-selected={value === v}
              tabIndex={value === v ? 0 : -1}
              aria-label={iconOnly ? l : undefined}
              data-tip={iconOnly ? l : undefined}
              onClick={() => onChange(v)}
              className={cn(
                "flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 text-[13px] transition-[background-color,color,box-shadow]",
                value === v
                  ? "bg-surface-solid font-medium text-fg shadow-[0_1px_2px_rgb(16_24_40/0.08)] ring-1 ring-border"
                  : "text-muted hover:bg-surface-hover hover:text-fg",
              )}
            >
              {Icon && <Icon className={cn("size-4", value === v && "text-accent")} />}
              {!iconOnly && l}
              {count !== undefined && count > 0 && (
                <span className="rounded-full bg-surface-hover px-1.5 text-[11px] tabular text-muted">{count}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
