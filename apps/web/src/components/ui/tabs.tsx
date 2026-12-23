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
      <div role="tablist" aria-label={label} className="material inline-flex min-w-max gap-1 rounded-2xl p-1 sm:min-w-0 sm:max-w-full sm:flex-wrap">
        {items.map(({ value: v, label: l, icon: Icon, count }) => {
          const iconOnly = compact && Icon && value !== v;
          return (
            <button
              key={v}
              role="tab"
              aria-selected={value === v}
              aria-label={iconOnly ? l : undefined}
              data-tip={iconOnly ? l : undefined}
              onClick={() => onChange(v)}
              className={cn(
                "flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-3.5 py-2 text-sm transition-all",
                value === v ? "bg-surface-solid font-medium text-fg shadow-sm" : "text-muted hover:text-fg",
              )}
            >
              {Icon && <Icon className="size-4" />}
              {!iconOnly && l}
              {count !== undefined && count > 0 && (
                <span className="rounded-full bg-surface-muted px-1.5 text-[11px] tabular text-muted">{count}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
