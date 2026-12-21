import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium", {
  variants: {
    tone: {
      neutral: "bg-surface-muted text-muted",
      accent: "bg-accent-soft text-accent",
      success: "bg-success-soft text-success",
      warning: "bg-warning-soft text-warning",
      danger: "bg-danger-soft text-danger",
    },
  },
  defaultVariants: { tone: "neutral" },
});

/**
 * Small status pill. `icon` puts a lucide icon in front of the text; `compact` shows the icon alone and
 * keeps the text as its tooltip and accessible name (for tight rows and phone screens).
 */
export function Badge({
  className,
  tone,
  icon: Icon,
  compact,
  children,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> &
  VariantProps<typeof badge> & { icon?: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>; compact?: boolean }) {
  const text = typeof children === "string" ? children : undefined;
  if (compact && Icon && text)
    return (
      <span role="img" aria-label={text} data-tip={text} className={cn(badge({ tone }), "px-1.5", className)} {...props}>
        <Icon className="size-3.5 shrink-0" aria-hidden />
      </span>
    );
  return (
    <span className={cn(badge({ tone }), className)} {...props}>
      {Icon && <Icon className="size-3 shrink-0" aria-hidden />}
      {children}
    </span>
  );
}

export type Health = "green" | "yellow" | "red" | "unknown";

/** Traffic-light health indicator with an accessible label. */
export function StatusDot({ status, label }: { status: Health; label?: string }) {
  const color = {
    green: "bg-success",
    yellow: "bg-warning",
    red: "bg-danger",
    unknown: "bg-subtle",
  }[status];
  return (
    <span className="inline-flex items-center gap-2" title={label}>
      <span className="relative flex size-2.5">
        {status === "green" && (
          <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-40", color)} />
        )}
        <span className={cn("relative inline-flex size-2.5 rounded-full", color)} />
      </span>
      {label && <span className="text-sm text-muted">{label}</span>}
    </span>
  );
}
